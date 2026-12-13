"""Evaluate an agent run and write the reports.

    python -m evaluation.main                 # scored run: ../output.csv + traces/scored
    python -m evaluation.main --sample        # sample run, also scored against the worked plans
    python -m evaluation.main --cases         # hand-checked scored cases in cases.md (traces/heldout)

Writes evaluation/evaluation.md (one verdict per case) and, from runs/usage_<run>.json,
evaluation/usage_report.md. The sample run writes evaluation/sample_evaluation.md instead,
so the scored report is never overwritten by a development run.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from campaign_agent.evidence import SourceIndex
from campaign_agent.facts import build_case_facts
from campaign_agent.llm import PRICES, ModelUsage
from campaign_agent.planner import Policy
from campaign_agent.store import DataStore
from campaign_agent.tools import to_policy

from .checks import decision_checks, evidence_checks, reasoning_checks, tool_calls, trace_checks, verdict
from .scoring import compare, summarize

HERE = Path(__file__).resolve().parent
CODE = HERE.parent


def load_trace(trace_dir: Path, case_id: str) -> dict:
    path = trace_dir / f"{case_id}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"source": "no trace"}


def policy_of(trace: dict) -> Policy | None:
    sub = trace.get("submission")
    return to_policy(sub["policy"]) if sub else None


def evaluate(store: DataStore, rows: list[dict], trace_dir: Path) -> list[dict]:
    index = SourceIndex(store)
    requests = {r["case_id"]: r for r in store.requests()} | {r["case_id"]: r for r in store.requests(sample=True)}
    results = []
    for row in rows:
        facts = build_case_facts(store, requests[row["case_id"]])
        trace = load_trace(trace_dir, row["case_id"])
        groups = {
            "evidence": evidence_checks(store, index, facts, row),
            "reasoning": reasoning_checks(store, facts, row, float(row["unallocated_budget_usd"])),
            "decision": decision_checks(facts, row, policy_of(trace)),
            "trace": trace_checks(store, facts, row, trace),
        }
        results.append({"case_id": row["case_id"], "source": trace.get("source", "?"), "groups": groups,
                        "behaviour": behaviour(trace), "verdict": verdict([f for g in groups.values() for f in g])})
    return results


def behaviour(trace: dict) -> dict:
    """How the agent reached its answer: model turns, tool calls by name, gate rounds that found problems."""
    names = Counter(c["name"] for c in tool_calls(trace))
    return {"turns": len(trace.get("turns", [])), "tools": names,
            "rejected": sum(bool(g["problems"]) for g in trace.get("gate", [])),
            "tool_errors": len(trace.get("tool_errors", []))}


def behaviour_markdown(results: list[dict]) -> list[str]:
    n = len(results)
    seen = [r["behaviour"] for r in results]
    tools = ("view_creative", "get_records", "try_policy", "submit_plan")
    lines = ["## How the agent worked", "",
             "Read from the saved traces. A gate rejection is a `submit_plan` the code sent back with problems.", "",
             "| Measure | Value |", "|---|---|",
             f"| Model turns per case (mean) | {sum(b['turns'] for b in seen) / n:.2f} |"]
    for t in tools:
        used = sum(b["tools"][t] > 0 for b in seen)
        lines.append(f"| Cases that called `{t}` | {used} ({used / n:.0%}), {sum(b['tools'][t] for b in seen)} calls |")
    rejected = sum(b["rejected"] > 0 for b in seen)
    lines += [f"| Cases with at least one gate rejection, then fixed | {rejected} |",
              f"| Tool errors returned to the model | {sum(b['tool_errors'] for b in seen)} |", ""]
    return lines


def evaluation_markdown(results: list[dict], gold_scores: dict | None) -> str:
    counts = Counter(r["verdict"] for r in results)
    sources = Counter(r["source"] for r in results)
    lines = [
        "# Evaluation",
        "",
        f"{len(results)} cases: {counts['PASS']} PASS, {counts['WARN']} WARN, {counts['FAIL']} FAIL. "
        f"Rows written by the agent: {sources.get('agent', 0)}; by the deterministic fallback: {sources.get('fallback', 0)}.",
        "",
        "Each case is checked in four groups. **Evidence**: the request and every eligible scope are cited, and no "
        "citation is unknown or published after the cutoff. **Reasoning**: each metric's spend and outcomes are "
        "recomputed from the raw tables; creative references are a copy line, a timestamp or an image detail with a "
        "source record; analyzed tests exist; proposed tests vary one element, have a decision rule, and their cost "
        "and fit fields agree with the unallocated budget. **Decision**: the allocations pass the planner's audit "
        "(eligibility, confirmed outcomes, secondary limit, ad, scope and shared caps, budget), add up with the "
        "unallocated amount, and differ from the default rules only when the policy records why. **Trace**: every "
        "creative described by a visual detail or timestamp was opened with `view_creative`, every exclusion still "
        "quotes its rule from the request, brief, limit reasons or ad copy, and every test price per arm (or the "
        "arms' total) is stated as a dollar amount in the case's evidence.",
        "",
        "PASS means no finding, WARN means only warnings, FAIL means at least one hard error.",
        "",
    ]
    lines += behaviour_markdown(results)
    if gold_scores:
        lines += ["## Against the worked sample plans", "", "| Column check | Score |", "|---|---|"]
        lines += [f"| {k} | {v:.3f} |" for k, v in summarize(gold_scores).items()]
        lines += [""]
    groups = ("evidence", "reasoning", "decision", "trace")
    lines += ["## Verdicts", "", "One overall verdict per case, then the verdict of each check group.", "",
              "| case_id | Verdict | Evidence | Reasoning | Decision | Trace | Findings |",
              "|---|---|---|---|---|---|---|"]
    for r in results:
        findings = [f"{group}: {msg}" for group, items in r["groups"].items() for _, msg in items]
        extra = ""
        if gold_scores and r["case_id"] in gold_scores:
            s = gold_scores[r["case_id"]]
            extra = f"allocations {'match' if s['allocations'] == 1 else 'DIFFER'} from the worked plan. "
        per_group = " | ".join(verdict(r["groups"][g]) for g in groups)
        lines.append(f"| {r['case_id']} | {r['verdict']} | {per_group} | {extra}{'; '.join(findings) or 'none'} |")
    return "\n".join(lines) + "\n"


def usage_markdown(usage_path: Path, requests: int) -> str:
    data = json.loads(usage_path.read_text())
    totals: dict[str, ModelUsage] = {}
    refusals = fallbacks = seconds = 0
    for seg in data["segments"]:
        seconds += seg["seconds"]
        for model, u in seg["usage"].items():
            if model.startswith("_"):
                refusals += u if model == "_refusals" else 0
                fallbacks += u if model == "_fallbacks" else 0
                continue
            t = totals.setdefault(model, ModelUsage())
            for k in ("calls", "input", "output", "cache_write", "cache_read"):
                setattr(t, k, getattr(t, k) + u[k])
    lines = [
        "# Token usage and cost",
        "",
        f"Run that produced the submitted `output.csv`: {requests} requests, {seconds / 60:.0f} minutes of wall time "
        "(summed over segments if the run was resumed). Provider: Anthropic (Claude API, Python SDK). Prices are list prices in USD per "
        "million tokens: input, output, cache write (5-minute), cache read.",
        "",
        "Input tokens below count all prompt tokens: uncached input, cache writes and cache reads.",
        "",
        "| Provider | Model | Calls | Input tokens | of which cache write | of which cache read | Output tokens | Total tokens | Est. cost (USD) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    grand = ModelUsage()
    cost = 0.0
    for model, u in totals.items():
        prompt = u.input + u.cache_write + u.cache_read
        c = u.cost(model)
        cost += c
        for k in ("calls", "input", "output", "cache_write", "cache_read"):
            setattr(grand, k, getattr(grand, k) + getattr(u, k))
        lines.append(f"| Anthropic | {model} | {u.calls} | {prompt:,} | {u.cache_write:,} | {u.cache_read:,} | "
                     f"{u.output:,} | {prompt + u.output:,} | {c:,.2f} |")
    prompt = grand.input + grand.cache_write + grand.cache_read
    total = prompt + grand.output
    lines += [
        f"| **All** | | {grand.calls} | {prompt:,} | {grand.cache_write:,} | {grand.cache_read:,} | {grand.output:,} | "
        f"{total:,} | {cost:,.2f} |",
        "",
        "| Per request (over all requests in the run) | Value |",
        "|---|---|",
        f"| Model calls | {grand.calls / requests:.2f} |",
        f"| Input tokens | {prompt / requests:,.0f} |",
        f"| Output tokens | {grand.output / requests:,.0f} |",
        f"| Total tokens | {total / requests:,.0f} |",
        f"| Estimated cost (USD) | {cost / requests:.4f} |",
        "",
        "Prices used: " + "; ".join(f"{m} ${p[0]}/${p[1]}/${p[2]}/${p[3]}" for m, p in PRICES.items() if m in totals) + ".",
        f"Refusals that ended a call: {refusals}. Calls rescued by the server-side refusal fallback: {fallbacks}.",
        "",
    ]
    return "\n".join(lines)


def check_cases(store: DataStore, run: str) -> int:
    """Compare saved rows with the hand-checked expectations in cases.md; returns the number of misses."""
    misses = 0
    for line in (HERE / "cases.md").read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 3 or not cells[0].removeprefix("case_").isdigit():
            continue
        case_id, expected, unallocated = cells[:3]
        want = set() if expected == "none" else {
            (pair.split("@")[0], pair.split("@")[1].split("=")[0], float(pair.split("=")[1]))
            for pair in expected.split("; ")}
        trace = CODE / "traces" / run / f"{case_id}.json"
        if not trace.exists():
            print(f"{case_id}: no saved row in traces/{run}")
            misses += 1
            continue
        row = json.loads(trace.read_text(encoding="utf-8"))["row"]
        got = {(a["ad_variant_id"], a["scope"]["scope_id"], float(a["allocation_usd"]))
               for a in json.loads(row["allocations_json"])}
        ok = got == want and abs(float(row["unallocated_budget_usd"]) - float(unallocated)) < 0.01
        misses += not ok
        print(f"{case_id}: {'match' if ok else 'MISS'}" + ("" if ok else f" got {sorted(got)}"))
    return misses


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sample", action="store_true")
    ap.add_argument("--csv", type=Path)
    ap.add_argument("--run")
    ap.add_argument("--cases", action="store_true", help="check the hand-checked cases in cases.md only")
    args = ap.parse_args(argv)
    if args.cases:
        return check_cases(DataStore.load(CODE.parent / "dataset"), args.run or "heldout")
    run = args.run or ("sample" if args.sample else "scored")
    csv_path = args.csv or (CODE / "runs" / "sample_output.csv" if args.sample else CODE.parent / "output.csv")
    store = DataStore.load(CODE.parent / "dataset")
    with open(csv_path, encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    results = evaluate(store, rows, CODE / "traces" / run)
    gold_scores = None
    if args.sample:
        gold = store.sample_answers()
        gold_scores = {r["case_id"]: compare(r, gold[r["case_id"]]) for r in rows if r["case_id"] in gold}
        for k, v in summarize(gold_scores).items():
            print(f"{k:22s} {v:.3f}")
    name = "sample_evaluation.md" if args.sample else "evaluation.md"
    (HERE / name).write_text(evaluation_markdown(results, gold_scores), encoding="utf-8")
    print(Counter(r["verdict"] for r in results))
    usage = CODE / "runs" / f"usage_{run}.json"
    if usage.exists() and not args.sample:
        (HERE / "usage_report.md").write_text(usage_markdown(usage, len(rows)), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
