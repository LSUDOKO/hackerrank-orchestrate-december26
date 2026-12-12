"""Column-by-column comparison of our rows with the 37 worked sample plans.

The hidden scorer is not published, so these checks mirror what the statement says
is scored: exact allocations, the unallocated amount, metric values and statuses,
which records are cited, and whether creative and comparison entries are present
where the worked plan has them.
"""
from __future__ import annotations

import json


def _alloc_set(cell: str) -> set:
    return {(a["ad_variant_id"], a["scope"]["scope_id"], round(float(a["allocation_usd"]), 2))
            for a in json.loads(cell)}


def _metric_map(cell: str) -> dict:
    out = {}
    for m in json.loads(cell):
        p, s = m["primary"], m["secondary"]
        out[(m["ad_variant_id"], m["scope"]["scope_id"])] = (
            p.get("value"), p.get("status"), s.get("value"), s.get("status"), s.get("meets_limit"))
    return out


def _ids(cell: str) -> set:
    return {e["source_id"] for e in json.loads(cell)}


def compare(ours: dict, gold: dict) -> dict:
    """Per-column scores in [0, 1] for one case."""
    scores = {}
    scores["allocations"] = float(_alloc_set(ours["allocations_json"]) == _alloc_set(gold["allocations_json"]))
    scores["unallocated"] = float(abs(float(ours["unallocated_budget_usd"]) - float(gold["unallocated_budget_usd"])) < 0.01)
    om, gm = _metric_map(ours["decision_metrics_json"]), _metric_map(gold["decision_metrics_json"])
    hits = sum(1 for k, v in gm.items() if om.get(k) == v)
    scores["metrics"] = hits / max(len(gm), len(om), 1)
    oi, gi = _ids(ours["evidence_refs_json"]), _ids(gold["evidence_refs_json"])
    scores["evidence_recall"] = len(oi & gi) / len(gi) if gi else 1.0
    scores["evidence_precision"] = len(oi & gi) / len(oi) if oi else float(not gi)
    for col, key in (("creative_recommendations_json", "creative_present"), ("comparisons_json", "comparisons_present")):
        scores[key] = float(bool(json.loads(ours[col])) == bool(json.loads(gold[col])))
    oc = {(c.get("status"), c.get("comparison_id")) for c in json.loads(ours["comparisons_json"])}
    gc = {(c.get("status"), c.get("comparison_id")) for c in json.loads(gold["comparisons_json"])}
    scores["comparison_kinds"] = float(oc == gc)
    return scores


def summarize(per_case: dict[str, dict]) -> dict:
    keys = sorted({k for s in per_case.values() for k in s})
    return {k: sum(s[k] for s in per_case.values()) / len(per_case) for k in keys}
