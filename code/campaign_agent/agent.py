"""The per-case agent loop: read, investigate, write a policy, pass the gate.

1. The model gets the case file, three read-only tools and `submit_plan`.
2. It looks at creatives, reads records and tries policies until it can submit.
3. `submit_plan` runs the gate: code builds the allocations from the policy and
   checks them, its IDs, the comparisons and the citations. Problems go back to the
   model, at most MAX_GATE_ROUNDS times; a submission still failing after that is rejected.
4. A rejected submission, a row that fails validation, or no submission at all gives
   the default policy's plan, so every case gets a valid row.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date
from dataclasses import dataclass, field
from pathlib import Path

from . import llm
from .answer import build_row, validate_row
from .context import case_file
from .evidence import SourceIndex
from .facts import CaseFacts, build_case_facts
from .planner import EPS, Plan, Policy, greedy_plan, money, ties
from .store import DataStore
from .tools import (TOOLS, as_text, get_records, policy_problems, run_policy, to_policy,
                    unquoted_exclusions, view_creative)

PROMPT = (Path(__file__).resolve().parent.parent / "prompts" / "system.md").read_text(encoding="utf-8")
MAX_TURNS = 24
MAX_GATE_ROUNDS = 2
MAX_SUBMIT_ERRORS = 3  # submit_plan raising in code this often means retrying will not help
NUDGE = "Call submit_plan with your final answer."


@dataclass
class CaseResult:
    row: dict
    source: str  # "agent" or "fallback"
    trace: dict = field(default_factory=dict)


def states_date(text: str, iso: str) -> bool:
    """Whether the request names this date ("2026-01-31", "January 31" or "Jan 31")."""
    d = date.fromisoformat(iso)
    return iso in text or re.search(rf"\b({d:%B}|{d:%b})\.? {d.day}\b", text) is not None


def finish_comparisons(raw: list[dict], unallocated: float, question: str) -> list[dict]:
    """Shape comparisons for output; compute test cost and fit from the stated prices and dates.
    `fits_deadline` appears only when the request itself names the date the result is needed by."""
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
                     "fits_budget": cost <= unallocated + EPS}
        if c.get("result_needed_by") and c.get("result_ready_by") and states_date(question, c["result_needed_by"]):
            item |= {"result_ready_by": c["result_ready_by"], "result_needed_by": c["result_needed_by"],
                     "fits_deadline": c["result_ready_by"] <= c["result_needed_by"]}
        item["decision_rule"] = c.get("decision_rule") or ""
        out.append(item)
    return out


def gate(store: DataStore, index: SourceIndex, facts: CaseFacts, sub: dict) -> tuple[list[str], Policy, Plan]:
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
            elif max(r["reported_on"] for r in rows) > req.as_of:  # every arm must be visible
                problems.append(f"{c['comparison_id']} was reported after the cutoff")
            elif set(c["arms"]) - {r["arm_id"] for r in rows}:
                problems.append(f"{c['comparison_id']} arms must be its recorded arm IDs: {sorted({r['arm_id'] for r in rows})}")
    for e in sub.get("extra_evidence") or []:
        if not index.visible(e["source_id"], facts):
            problems.append(f"evidence {e['source_id']} is unknown or published after {req.as_of}")
    for cr in sub.get("creative_recommendations") or []:
        aid, sid = cr.get("ad_variant_id"), cr.get("source_id")
        if aid and aid not in store.ads:
            problems.append(f"creative ad {aid} does not exist; use null for a new idea with no base ad")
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


def _scrub(content: object) -> object:
    """Trace copy of message content without base64 image data."""
    if isinstance(content, list):
        return [_scrub(c) for c in content]
    if isinstance(content, dict):
        if content.get("type") == "image":
            return {"type": "image", "omitted": True}
        return {k: _scrub(v) for k, v in content.items()}
    return content


@dataclass
class Session:
    """State of one case's conversation with the model."""
    store: DataStore
    index: SourceIndex
    facts: CaseFacts
    trace: dict
    gate_rounds: int = 0
    accepted: tuple[dict, Policy, Plan] | None = None
    rejected: bool = False  # still failing the gate after MAX_GATE_ROUNDS

    def submit_errors(self) -> int:
        return sum(e.startswith("submit_plan") for e in self.trace.get("tool_errors", []))


def _submit(session: Session, args: dict) -> str:
    """Gate a submission: send problems back while rounds remain; after that, reject for the fallback."""
    problems, policy, plan = gate(session.store, session.index, session.facts, args)
    session.trace["gate"].append({"problems": problems, "allocations": plan.allocations})
    if not problems:
        session.accepted = (args, policy, plan)
        return as_text({"accepted": True, "allocations": plan.allocations, "unallocated_usd": plan.unallocated})
    if session.gate_rounds < MAX_GATE_ROUNDS:
        session.gate_rounds += 1
        return as_text({"accepted": False, "problems": problems, "allocations": plan.allocations,
                        "unallocated_usd": plan.unallocated})
    session.rejected = True
    return as_text({"accepted": False, "problems": problems, "final": "the default plan will be used"})


def _run_tool(session: Session, name: str, args: dict) -> str | list:
    """Execute one tool call; every tool but submit_plan only reads."""
    store, facts = session.store, session.facts
    if name == "view_creative":
        return view_creative(store, args["ad_id"], args.get("seconds"))
    if name == "get_records":
        return as_text(get_records(store, facts, args["ids"]))
    if name == "try_policy":
        return as_text(run_policy(facts, store, args["policy"]))
    if name == "submit_plan":
        return _submit(session, args)
    return f"Unknown tool {name}"


def _tool_results(session: Session, calls: list) -> list[dict]:
    results = []
    for call in calls:
        try:
            out = _run_tool(session, call.name, call.input)
        except Exception as exc:  # a bad tool input must not kill the case: report it to the model
            out = f"Tool error: {type(exc).__name__}: {exc}"
            session.trace.setdefault("tool_errors", []).append(f"{call.name}: {out}")
        results.append({"type": "tool_result", "tool_use_id": call.id,
                        "content": out if isinstance(out, list) else [{"type": "text", "text": out}]})
    return results


def _converse(session: Session) -> None:
    """The tool loop: at most MAX_TURNS model turns, ending on an accepted or rejected submission."""
    system = [{"type": "text", "text": PROMPT, "cache_control": {"type": "ephemeral"}}]
    messages: list[dict] = [{"role": "user", "content": [
        {"type": "text", "text": case_file(session.store, session.facts)}]}]
    for _ in range(MAX_TURNS):
        messages[-1]["content"][-1]["cache_control"] = {"type": "ephemeral"}
        response = llm.call(system, messages, TOOLS)
        messages[-1]["content"][-1].pop("cache_control", None)
        content = [b.model_dump(exclude_none=True) for b in response.content]
        messages.append({"role": "assistant", "content": content})
        session.trace["turns"].append({"stop_reason": response.stop_reason,
                                       "content": [c for c in _scrub(content) if c.get("type") != "thinking"]})
        if response.stop_reason in ("refusal", "max_tokens"):
            return
        calls = [b for b in response.content if b.type == "tool_use"]
        if not calls:
            messages.append({"role": "user", "content": [{"type": "text", "text": NUDGE}]})
            continue
        messages.append({"role": "user", "content": _tool_results(session, calls)})
        if session.accepted or session.rejected or session.submit_errors() >= MAX_SUBMIT_ERRORS:
            return


def _agent_row(session: Session) -> CaseResult | None:
    """The row built from an accepted submission, or None when it fails validation."""
    args, policy, plan = session.accepted
    written = {"creative_recommendations": args["creative_recommendations"],
               "comparisons": finish_comparisons(args["comparisons"], plan.unallocated, session.facts.request.question),
               "extra_evidence": args["extra_evidence"], "rationale": args["rationale"]}
    session.trace["submission"] = args
    row, dropped = build_row(session.store, session.index, session.facts, policy, plan, written)
    session.trace["dropped_evidence"] = dropped
    session.trace["validation"] = validate_row(row, session.facts, policy)
    return None if session.trace["validation"] else CaseResult(row, "agent", session.trace)


def _fallback_row(session: Session, reason: str) -> CaseResult:
    """The default rules' plan: valid for every case, with no written recommendations."""
    policy = Policy()
    plan = greedy_plan(session.facts, policy)
    row, _ = build_row(session.store, session.index, session.facts, policy, plan)
    session.trace["fallback_validation"] = validate_row(row, session.facts, policy)
    session.trace["fallback_reason"] = reason
    return CaseResult(row, "fallback", session.trace)


def run_case(store: DataStore, index: SourceIndex, row: dict) -> CaseResult:
    facts = build_case_facts(store, row)
    trace = {"case_id": facts.request.case_id, "model": llm.MODEL, "started": time.time(), "turns": [], "gate": []}
    session = Session(store, index, facts, trace)
    _converse(session)
    trace["finished"] = time.time()
    return _result(session)


def replay_case(store: DataStore, index: SourceIndex, row: dict, trace: dict) -> CaseResult:
    """Rebuild a finished case's row with the current code from its saved accepted submission. No model call,
    no new gate round: the submission the gate accepted then is rebuilt now, and a fallback case stays one."""
    facts = build_case_facts(store, row)
    session = Session(store, index, facts, dict(trace))
    sub = trace.get("submission")
    if trace.get("source") == "agent" and sub:
        policy = to_policy(sub["policy"])
        session.accepted = (sub, policy, greedy_plan(facts, policy))
    return _result(session)


def _result(session: Session) -> CaseResult:
    if session.accepted:
        try:
            result = _agent_row(session)
        except (KeyError, TypeError, ValueError) as exc:  # submit_plan is non-strict: a malformed written part
            session.trace["row_error"] = f"{type(exc).__name__}: {exc}"
            result = None
        return result or _fallback_row(session, "accepted plan failed row building or validation")
    return _fallback_row(session, "submission rejected by the gate" if session.rejected else "no accepted submission")


def save_trace(directory: Path, result: CaseResult) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    payload = {"source": result.source, "row": result.row, **result.trace}
    (directory / f"{result.row['case_id']}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1, default=str),
                                                           encoding="utf-8")
