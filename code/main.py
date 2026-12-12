"""Run the campaign agent and write output.csv.

    python main.py                      # all 500 scored requests -> ../output.csv
    python main.py --sample             # the 37 sample requests -> runs/sample_output.csv
    python main.py --cases case_61 case_82 --out runs/try.csv
    python main.py --offline            # no model: default policy plan for every row

Finished cases are kept in traces/<run>/<case_id>.json, so a rerun resumes where it
stopped; pass --fresh to start over.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from campaign_agent import llm
from campaign_agent.agent import run_case, save_trace
from campaign_agent.answer import build_row, write_csv
from campaign_agent.evidence import SourceIndex
from campaign_agent.facts import build_case_facts
from campaign_agent.planner import Policy, greedy_plan
from campaign_agent.store import DataStore

HERE = Path(__file__).resolve().parent
DATASET = HERE.parent / "dataset"


def offline_row(store: DataStore, index: SourceIndex, row: dict) -> dict:
    facts = build_case_facts(store, row)
    plan = greedy_plan(facts, Policy())
    return build_row(store, index, facts, Policy(), plan)[0]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sample", action="store_true", help="run the sample requests instead of the scored ones")
    ap.add_argument("--cases", nargs="*", help="only these case IDs")
    ap.add_argument("--out", type=Path, help="output CSV path")
    ap.add_argument("--run", default=None, help="trace folder name under traces/ (default: scored or sample)")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--offline", action="store_true", help="no model calls; default policy only")
    ap.add_argument("--fresh", action="store_true", help="ignore saved traces")
    args = ap.parse_args(argv)

    store = DataStore.load(DATASET)
    index = SourceIndex(store)
    rows = store.requests(sample=args.sample)
    if args.cases:
        wanted = set(args.cases)
        rows = [r for r in rows if r["case_id"] in wanted]
    run = args.run or ("sample" if args.sample else "scored")
    trace_dir = HERE / "traces" / run
    out = args.out or (HERE / "runs" / "sample_output.csv" if args.sample else HERE.parent / "output.csv")

    usage_path = HERE / "runs" / f"usage_{run}.json"
    if args.fresh:
        usage_path.unlink(missing_ok=True)  # the usage report describes one run only

    results: dict[str, dict] = {}
    todo = []
    for r in rows:
        saved = trace_dir / f"{r['case_id']}.json"
        if saved.exists() and not args.fresh and not args.offline:
            results[r["case_id"]] = json.loads(saved.read_text(encoding="utf-8"))["row"]
        else:
            todo.append(r)
    print(f"{len(rows)} requests, {len(results)} resumed from traces, {len(todo)} to run", file=sys.stderr)

    started = time.time()
    if args.offline:
        for r in todo:
            results[r["case_id"]] = offline_row(store, index, r)
    else:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(run_case, store, index, r): r["case_id"] for r in todo}
            for n, fut in enumerate(as_completed(futures), 1):
                case_id = futures[fut]
                try:
                    res = fut.result()
                except Exception as exc:  # keep going; the case is retried on the next run
                    print(f"[{n}/{len(todo)}] {case_id} FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
                    continue
                save_trace(trace_dir, res)
                results[case_id] = res.row
                print(f"[{n}/{len(todo)}] {case_id} {res.source} {res.row['allocations_json']}", file=sys.stderr)

    ordered = [results[r["case_id"]] for r in rows if r["case_id"] in results]
    out.parent.mkdir(parents=True, exist_ok=True)
    write_csv(out, ordered)
    if not args.offline and todo:
        previous = json.loads(usage_path.read_text()) if usage_path.exists() else {"segments": []}
        previous["segments"].append({"requests": len(todo), "seconds": round(time.time() - started),
                                     "usage": llm.LEDGER.as_dict()})
        usage_path.parent.mkdir(parents=True, exist_ok=True)
        usage_path.write_text(json.dumps(previous, indent=1))
    missing = len(rows) - len(ordered)
    print(f"wrote {len(ordered)} rows to {out}" + (f" ({missing} missing: rerun to retry)" if missing else ""),
          file=sys.stderr)
    return 0 if not missing else 1


if __name__ == "__main__":
    sys.exit(main())
