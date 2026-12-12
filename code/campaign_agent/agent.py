"""The per-case agent loop: read, investigate, write a policy, pass the gate.

1. The model gets the case file and four read-only tools.
2. It looks at creatives, reads records and tries policies until it can submit.
3. `submit_plan` runs the gate: code builds the allocations from the policy and
   checks them, its IDs, the comparisons and the citations. Problems go back to the
   model, at most MAX_GATE_ROUNDS times.
4. If the model never submits a usable plan, the default policy's plan is written,
   so every case gets a valid row.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import llm
from .answer import build_row, validate_row
from .context import case_file
from .evidence import SourceIndex
from .facts import build_case_facts
from .planner import Plan, Policy, greedy_plan, money, ties
from .store import DataStore
from .tools import (TOOLS, as_text, get_records, policy_problems, run_policy, to_policy,
                    unquoted_exclusions, view_creative)

PROMPT = (Path(__file__).resolve().parent.parent / "prompts" / "system.md").read_text(encoding="utf-8")
MAX_TURNS = 24
MAX_GATE_ROUNDS = 2


@dataclass
class CaseResult:
    row: dict
    source: str  # "agent" or "fallback"
    trace: dict = field(default_factory=dict)


def finish_comparisons(raw: list[dict], unallocated: float) -> list[dict]:
    """Shape comparisons for output; compute test cost and fit from the stated prices and dates."""
    out = []
    for c in raw:
        if c["status"] == "analyzed":
            out.append({"status": "analyzed", "comparison_id": c["comparison_id"], "arms": c["arms"],
                        "varied": c["varied"], "held_fixed": c["held_fixed"], "finding": c.get("finding") or ""})
            continue
        item = {"status": "proposed", "comparison_id": None, "arms": c["arms"], "varied": c["varied"],
                "held_fixed": c["held_fixed"]}
        if c.get("price_per_arm_usd") is not None:
            cost = len(c["arms"]) * c["price_per_arm_usd"] + (c.get("one_time_fees_usd") or 0)
            item |= {"estimated_cost_usd": money(cost), "available_for_test_usd": money(unallocated),
                     "fits_budget": cost <= unallocated + 1e-6}
        if c.get("result_needed_by") and c.get("result_ready_by"):
            item |= {"result_ready_by": c["result_ready_by"], "result_needed_by": c["result_needed_by"],
                     "fits_deadline": c["result_ready_by"] <= c["result_needed_by"]}
        item["decision_rule"] = c.get("decision_rule") or ""
        out.append(item)
    return out


def gate(store: DataStore, index: SourceIndex, facts, sub: dict) -> tuple[list[str], Policy, Plan]:
    """Hard checks on a submission. Returns (problems, policy, plan)."""
    problems = policy_problems(facts, store, sub["policy"]) + unquoted_exclusions(store, facts, sub["policy"])
    policy = to_policy(sub["policy"])
    plan = greedy_plan(facts, policy)
    req = facts.request
    if req.objective == "net_value" and not plan.allocations:
        missing = [p.ad_id for p in facts.pairs if p.ad_id not in policy.unit_value_by_ad
                   and policy.unit_value is None and req.outcome_value is None]
        if missing:
            problems.append("net_value with no value per outcome for " + ", ".join(sorted(set(missing)))
                            + ": find the signed contribution terms or confirm none exist (then this is fine).")
    for c in sub.get("comparisons") or []:
        if c["status"] == "analyzed":
            rows = store.ab_by_comparison.get(c["comparison_id"] or "", [])
            if not rows:
                problems.append(f"analyzed comparison {c['comparison_id']} does not exist")
            elif min(r["reported_on"] for r in rows) > req.as_of:
                problems.append(f"{c['comparison_id']} was reported after the cutoff")
            elif set(c["arms"]) - {r["arm_id"] for r in rows}:
                problems.append(f"{c['comparison_id']} arms must be its recorded arm IDs: {sorted({r['arm_id'] for r in rows})}")
    for e in sub.get("extra_evidence") or []:
        if not index.visible(e["source_id"], facts):
            problems.append(f"evidence {e['source_id']} is unknown or published after {req.as_of}")
    for cr in sub.get("creative_recommendations") or []:
        sid = cr.get("source_id")
        if sid and not index.visible(sid, facts):
            problems.append(f"creative source {sid} is unknown or published after {req.as_of}")
    if not (sub.get("rationale") or "").strip():
        problems.append("rationale is empty")
    funded = {f"{a['ad_variant_id']}@{a['scope']['scope_id']}" for a in plan.allocations}
    for group in ties(facts, policy):
        if funded & set(group) and not policy.options:
            problems.append(f"{', '.join(group)} tie exactly; state in the rationale which request rule, limit reason "
                            "or creative detail decides, and exclude the other ad if a rule rules it out.")
    return problems, policy, plan


def _scrub(content):
    """Trace copy of message content without base64 image data."""
    if isinstance(content, list):
        return [_scrub(c) for c in content]
    if isinstance(content, dict):
        if content.get("type") == "image":
            return {"type": "image", "omitted": True}
        return {k: _scrub(v) for k, v in content.items()}
    return content


def run_case(store: DataStore, index: SourceIndex, row: dict) -> CaseResult:
    facts = build_case_facts(store, row)
    system = [{"type": "text", "text": PROMPT, "cache_control": {"type": "ephemeral"}}]
    messages: list[dict] = [{"role": "user", "content": [{"type": "text", "text": case_file(store, facts)}]}]
    trace = {"case_id": facts.request.case_id, "model": llm.MODEL, "started": time.time(), "turns": [], "gate": []}
    gate_rounds = 0
    accepted = None
    for _ in range(MAX_TURNS):
        messages[-1]["content"][-1]["cache_control"] = {"type": "ephemeral"}
        response = llm.call(system, messages, TOOLS)
        messages[-1]["content"][-1].pop("cache_control", None)
        content = [b.model_dump(exclude_none=True) for b in response.content]
        messages.append({"role": "assistant", "content": content})
        trace["turns"].append({"stop_reason": response.stop_reason,
                               "content": [c for c in _scrub(content) if c.get("type") != "thinking"]})
        if response.stop_reason in ("refusal", "max_tokens"):
            break
        calls = [b for b in response.content if b.type == "tool_use"]
        if not calls:
            messages.append({"role": "user", "content": [{"type": "text", "text": "Call submit_plan with your final answer."}]})
            continue
        results = []
        for call in calls:
            args = call.input
            try:
                if call.name == "view_creative":
                    out = view_creative(store, args["ad_id"], args.get("seconds"))
                elif call.name == "get_records":
                    out = as_text(get_records(store, facts, args["ids"]))
                elif call.name == "try_policy":
                    out = as_text(run_policy(facts, store, args["policy"]))
                elif call.name == "submit_plan":
                    problems, policy, plan = gate(store, index, facts, args)
                    trace["gate"].append({"problems": problems, "allocations": plan.allocations})
                    if problems and gate_rounds < MAX_GATE_ROUNDS:
                        gate_rounds += 1
                        out = as_text({"accepted": False, "problems": problems, "allocations": plan.allocations,
                                       "unallocated_usd": plan.unallocated})
                    else:
                        accepted = (args, policy, plan)
                        out = as_text({"accepted": True, "allocations": plan.allocations,
                                       "unallocated_usd": plan.unallocated})
                else:
                    out = f"Unknown tool {call.name}"
            except Exception as exc:  # a bad tool input must not kill the case
                out = f"Tool error: {type(exc).__name__}: {exc}"
                trace.setdefault("tool_errors", []).append(f"{call.name}: {out}")
            results.append({"type": "tool_result", "tool_use_id": call.id,
                            "content": out if isinstance(out, list) else [{"type": "text", "text": out}]})
        messages.append({"role": "user", "content": results})
        if accepted:
            break
        if sum(e.startswith("submit_plan") for e in trace.get("tool_errors", [])) >= 3:
            break  # the submission keeps failing in code: stop paying for turns and use the fallback
    trace["finished"] = time.time()
    if accepted:
        args, policy, plan = accepted
        written = {"creative_recommendations": args["creative_recommendations"],
                   "comparisons": finish_comparisons(args["comparisons"], plan.unallocated),
                   "extra_evidence": args["extra_evidence"], "rationale": args["rationale"]}
        trace["submission"] = args
        result_row, dropped = build_row(store, index, facts, policy, plan, written)
        trace["dropped_evidence"] = dropped
        trace["validation"] = validate_row(result_row, facts, policy)
        return CaseResult(result_row, "agent", trace)
    policy = Policy()
    plan = greedy_plan(facts, policy)
    result_row, _ = build_row(store, index, facts, policy, plan)
    trace["validation"] = validate_row(result_row, facts, policy)
    trace["fallback_reason"] = "no accepted submission"
    return CaseResult(result_row, "fallback", trace)


def save_trace(directory: Path, result: CaseResult) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    payload = {"source": result.source, "row": result.row, **result.trace}
    (directory / f"{result.row['case_id']}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1, default=str),
                                                           encoding="utf-8")
