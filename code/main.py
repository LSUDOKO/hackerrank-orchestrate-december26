"""Run the campaign agent and write output.csv.

    python main.py                      # all 500 scored requests -> ../output.csv
    python main.py --sample             # the 37 sample requests -> runs/sample_output.csv
    python main.py --cases case_61 case_82 --out runs/try.csv
    python main.py --offline            # no model: default policy plan for every row

Finished cases are kept in traces/<run>/<case_id>.json, so a rerun resumes where it
stopped; pass --fresh to start over. A resumed case is rebuilt from its saved accepted
submission with the current code, with no model call.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from campaign_agent import llm
from campaign_agent.agent import replay_case, run_case, save_trace
from campaign_agent.answer import build_row, write_csv
from campaign_agent.evidence import SourceIndex
from campaign_agent.facts import build_case_facts
from campaign_agent.planner import Policy, greedy_plan
from campaign_agent.store import DataStore

HERE = Path(__file__).resolve().parent
DATASET = HERE.parent / "dataset"
DEFAULT_WORKERS = 6


def offline_row(store: DataStore, index: SourceIndex, row: dict) -> dict:
    facts = build_case_facts(store, row)
    plan = greedy_plan(facts, Policy())
    return build_row(store, index, facts, Policy(), plan)[0]


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sample", action="store_true", help="run the sample requests instead of the scored ones")
    ap.add_argument("--cases", nargs="*", help="only these case IDs")
    ap.add_argument("--out", type=Path, help="output CSV path")
    ap.add_argument("--run", default=None, help="trace folder name under traces/ (default: scored or sample)")
    ap.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    ap.add_argument("--offline", action="store_true", help="no model calls; default policy only")
    ap.add_argument("--fresh", action="store_true", help="ignore saved traces and reset the usage ledger")
    return ap.parse_args(argv)


def resume(store: DataStore, index: SourceIndex, rows: list[dict], trace_dir: Path,
           args: argparse.Namespace) -> tuple[dict[str, dict], list[dict]]:
    """Rows of cases already saved in traces, rebuilt with the current code from each saved submission
    (kept unless --fresh or --offline), and the requests still to run."""
    done: dict[str, dict] = {}
    todo = []
    for r in rows:
        saved = trace_dir / f"{r['case_id']}.json"
        if saved.exists() and not args.fresh and not args.offline:
            done[r["case_id"]] = replay_case(store, index, r, json.loads(saved.read_text(encoding="utf-8"))).row
        else:
            todo.append(r)
    return done, todo


def run_agent(store: DataStore, index: SourceIndex, todo: list[dict], trace_dir: Path, workers: int) -> dict[str, dict]:
    """Run the agent on each request in parallel, saving each trace as soon as it finishes."""
    results: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(run_case, store, index, r): r for r in todo}
        for n, fut in enumerate(as_completed(futures), 1):
            case_id = futures[fut]["case_id"]
            try:
                res = fut.result()
            except Exception as exc:  # e.g. the API still failing after every retry
                # The CSV still gets the default plan's valid row. No trace is saved, so a rerun retries the case.
                results[case_id] = offline_row(store, index, futures[fut])
                print(f"[{n}/{len(todo)}] {case_id} FAILED, default row written: {type(exc).__name__}: {exc}",
                      file=sys.stderr)
                continue
            save_trace(trace_dir, res)
            results[case_id] = res.row
            print(f"[{n}/{len(todo)}] {case_id} {res.source} {res.row['allocations_json']}", file=sys.stderr)
    return results


def append_usage(usage_path: Path, requests: int, seconds: float) -> None:
    """Add this process's token usage to the run's ledger, which usage_report.md is built from."""
    ledger = json.loads(usage_path.read_text()) if usage_path.exists() else {"segments": []}
    ledger["segments"].append({"requests": requests, "seconds": round(seconds), "usage": llm.LEDGER.as_dict()})
    usage_path.parent.mkdir(parents=True, exist_ok=True)
    usage_path.write_text(json.dumps(ledger, indent=1))


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    store = DataStore.load(DATASET)
    index = SourceIndex(store)
    rows = store.requests(sample=args.sample)
    if args.cases:
        rows = [r for r in rows if r["case_id"] in set(args.cases)]
    run = args.run or ("sample" if args.sample else "scored")
    trace_dir = HERE / "traces" / run
    out = args.out or (HERE / "runs" / "sample_output.csv" if args.sample else HERE.parent / "output.csv")
    usage_path = HERE / "runs" / f"usage_{run}.json"
    if args.fresh:
        usage_path.unlink(missing_ok=True)  # the usage report describes one run only

    results, todo = resume(store, index, rows, trace_dir, args)
    print(f"{len(rows)} requests, {len(results)} resumed from traces, {len(todo)} to run", file=sys.stderr)
    started = time.time()
    if args.offline:
        results |= {r["case_id"]: offline_row(store, index, r) for r in todo}
    else:
        results |= run_agent(store, index, todo, trace_dir, args.workers)
        if todo:
            append_usage(usage_path, len(todo), time.time() - started)

    ordered = [results[r["case_id"]] for r in rows if r["case_id"] in results]
    out.parent.mkdir(parents=True, exist_ok=True)
    write_csv(out, ordered)
    missing = len(rows) - len(ordered)
    print(f"wrote {len(ordered)} rows to {out}" + (f" ({missing} missing: rerun to retry)" if missing else ""),
          file=sys.stderr)
    return 0 if not missing else 1


if __name__ == "__main__":
    sys.exit(main())
