"""Assemble, validate and write `output.csv` rows.

A row is built from three things: the case facts, the planner's result for the final
policy, and the model's written parts (creative recommendations, comparisons, extra
citations, rationale). Allocations, unallocated budget, metrics and core evidence
always come from code.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from .evidence import SourceIndex, decision_metrics, evidence_refs
from .facts import CaseFacts
from .planner import Plan, Policy, check_allocations, money
from .store import DataStore

COLUMNS = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
           "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]


def dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def build_row(store: DataStore, index: SourceIndex, facts: CaseFacts, policy: Policy, plan: Plan,
              written: dict | None = None) -> tuple[dict, list[str]]:
    """Return the CSV row and the notes the gate should see (dropped citations etc.)."""
    written = written or {}
    # A creative recommendation's source record is cited too, so its reference is backed in evidence_refs_json.
    cited = [{"source_id": cr["source_id"], "detail": cr.get("reference") or cr.get("proposed_change") or ""}
             for cr in written.get("creative_recommendations", []) if cr.get("source_id")]
    refs, dropped = evidence_refs(store, index, facts, plan.allocations, (written.get("extra_evidence") or []) + cited)
    row = {
        "case_id": facts.request.case_id,
        "allocations_json": dumps(plan.allocations),
        "unallocated_budget_usd": money(plan.unallocated),
        "decision_metrics_json": dumps(decision_metrics(facts, policy)),
        "creative_recommendations_json": dumps(written.get("creative_recommendations", [])),
        "comparisons_json": dumps(written.get("comparisons", [])),
        "evidence_refs_json": dumps(refs),
        "rationale": (written.get("rationale") or fallback_rationale(facts, plan)).strip(),
    }
    return row, dropped


def fallback_rationale(facts: CaseFacts, plan: Plan) -> str:
    req = facts.request
    if not plan.allocations:
        return (f"No ad and placement has confirmed results that meet the {req.secondary_metric.replace('_', ' ')} "
                f"limit by {req.as_of}, so the ${money(req.budget)} stays unallocated.")
    funded = ", ".join(f"{a['ad_variant_id']} in {a['scope']['scope_id']} (${a['allocation_usd']})"
                       for a in plan.allocations)
    return (f"Funds {funded}, ranked by {req.objective.replace('_', ' ')} among options whose "
            f"{req.secondary_metric.replace('_', ' ')} meets {req.operator} {req.limit:g}%, within each cap.")


def validate_row(row: dict, facts: CaseFacts, policy: Policy) -> list[str]:
    problems = []
    for col in COLUMNS:
        if col not in row:
            problems.append(f"missing column {col}")
    for col in [c for c in COLUMNS if c.endswith("_json")]:
        try:
            if not isinstance(json.loads(row[col]), list):
                problems.append(f"{col} is not a JSON array")
        except (TypeError, ValueError):
            problems.append(f"{col} is not valid JSON")
    problems += metric_status_problems(json.loads(row["decision_metrics_json"]))
    allocations = json.loads(row["allocations_json"])
    problems += check_allocations(facts, allocations, policy)
    spent = sum(a["allocation_usd"] for a in allocations)
    if abs(spent + row["unallocated_budget_usd"] - facts.request.budget) > 0.01:
        problems.append("allocations plus unallocated budget do not equal the budget")
    if not row["rationale"]:
        problems.append("empty rationale")
    return problems


STATUSES = {"confirmed", "pending", "unavailable", "partial_window", "projected"}


def metric_status_problems(metrics: list[dict]) -> list[str]:
    """A pending or unavailable value is null, never 0; a confirmed value is a number (0 only when measured)."""
    problems = []
    for m in metrics:
        for side in ("primary", "secondary"):
            v, status = m[side]["value"], m[side]["status"]
            if status not in STATUSES:
                problems.append(f"{m['ad_variant_id']} {side} status {status!r} is not allowed")
            elif status in ("pending", "unavailable") and v is not None:
                problems.append(f"{m['ad_variant_id']} {side} is {status} but has value {v}")
            elif status == "confirmed" and v is None:
                problems.append(f"{m['ad_variant_id']} {side} is confirmed with no value")
        if (m["secondary"]["value"] is None) != (m["secondary"]["meets_limit"] is None):
            problems.append(f"{m['ad_variant_id']} meets_limit must be null exactly when the secondary value is")
    return problems


def write_csv(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
