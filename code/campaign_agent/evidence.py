"""Decision metrics and evidence references, built from the facts.

Both columns are deterministic: the model never types a metric value or invents a
source ID. It may add extra citations (A/B tests, video segments, ads, reference
deliveries) with its own wording; `evidence_refs` keeps only IDs that exist in the
dataset and were published by the cutoff.
"""
from __future__ import annotations

from datetime import date

from .facts import CONFIRMED, PENDING, UNAVAILABLE, CaseFacts, Pair
from .planner import Policy, efficiency, money, primary_value
from .store import DataStore

OBJECTIVE_PHRASE = {
    "cost_per_outcome": "Lower cost per",
    "net_value": "Maximize net value from",
    "max_confirmed_outcomes": "Maximize confirmed results for",
}


def short_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.strftime('%b')} {d.day}"


def usd(x: float) -> str:
    return f"${money(x):,}"


def place(scope: dict) -> str:
    return scope.get("region") or scope.get("country") or scope["scope_id"]


def humanize(name: str) -> str:
    text = name.replace("_", " ")
    return text[:1].upper() + text[1:]


# ---- decision metrics -----------------------------------------------------------------

def metric_entry(facts: CaseFacts, pair: Pair, policy: Policy) -> dict:
    req = facts.request
    value = primary_value(req, pair, policy)
    if pair.outcome_status != CONFIRMED:
        p_status = pair.outcome_status
    else:
        p_status = CONFIRMED if value is not None else UNAVAILABLE
    rate = pair.sec_rate
    return {
        "ad_variant_id": pair.ad_id,
        "scope": {"scope_id": pair.scope_id},
        "spend_usd": pair.spend,
        "qualifying_outcomes": pair.outcomes,
        "primary": {"name": req.objective, "unit": "USD" if req.objective != "max_confirmed_outcomes" else "count",
                    "value": value, "status": p_status},
        "secondary": {"name": req.secondary_metric, "unit": "percent", "value": rate, "status": pair.sec_status,
                      "limit": req.limit, "operator": req.operator,
                      "meets_limit": None if rate is None else req.passes(rate)},
    }


def decision_metrics(facts: CaseFacts, policy: Policy) -> list[dict]:
    """Every ad with delivery evidence in an eligible scope, best first within each scope."""
    req = facts.request
    out = []
    for scope in facts.scopes:
        if scope["eligible"] != 1:
            continue
        pairs = [p for p in facts.pairs if p.scope_id == scope["scope_id"]]
        pairs.sort(key=lambda p: (efficiency(req, p, policy) is None, -(efficiency(req, p, policy) or 0), p.ad_id))
        out += [metric_entry(facts, p, policy) for p in pairs]
    return out


# ---- evidence references --------------------------------------------------------------

def case_detail(facts: CaseFacts) -> str:
    req = facts.request
    phrase = OBJECTIVE_PHRASE.get(req.objective, "Improve")
    return (f"{phrase} {req.success_event.replace('_', ' ')}. The budget is {usd(req.budget)} "
            f"and the evidence cutoff is {short_date(req.as_of)}.")


def secondary_detail(store: DataStore, report_id: str) -> str:
    row = store.secondary_by_id[report_id]
    name = humanize(row["metric"])
    if row["numerator"] is None:
        when = f" Expected {short_date(row['settles_on'])}." if row.get("settles_on") else ""
        return f"{name} is pending.{when}"
    return f"{name} was {row['numerator']} of {row['denominator']} over {row['window_days']} days."


def delivery_detail(store: DataStore, delivery_id: str) -> str:
    d = store.deliveries[delivery_id]
    scope = store.scopes.get(d["scope_id"], {"scope_id": d["scope_id"]})
    parts = [f"{usd(d['spend_usd'])} spent"]
    if d.get("impressions") is not None:
        parts.append(f"{d['impressions']:,} impressions")
    if d.get("clicks") is not None:
        parts.append(f"{d['clicks']:,} clicks")
    return f"{d['ad_id']} ran in {place(scope)} on {short_date(d['delivery_date'])}. {', '.join(parts)}."


class SourceIndex:
    """Every citable record ID in the dataset with the date it became visible."""

    def __init__(self, store: DataStore):
        self.store = store
        self.published: dict[str, str | None] = {}
        for r in store.tables["outcome_reports"]:
            self.published[r["report_id"]] = r["reported_on"]
        for r in store.tables["secondary_reports"]:
            self.published[r["report_id"]] = r["reported_on"]
        for r in store.tables["ad_limits"]:
            self.published[r["limit_id"]] = r["reported_on"]
        for r in store.tables["ab_tests"]:
            prev = self.published.get(r["comparison_id"])
            self.published[r["comparison_id"]] = min(prev, r["reported_on"]) if prev else r["reported_on"]
        for r in store.tables["video_segment_metrics"]:
            self.published[r["segment_report_id"]] = r["reported_on"]
        for r in store.tables["delivery_report"]:
            self.published[r["delivery_id"]] = r["delivery_date"]
        for key in list(store.ads) + list(store.scopes):
            self.published[key] = None  # static records: always visible

    def visible(self, source_id: str, facts: CaseFacts) -> bool:
        if source_id == facts.request.case_id:
            return True
        if source_id not in self.published:
            return False
        when = self.published[source_id]
        return when is None or when <= facts.request.as_of


def core_refs(store: DataStore, facts: CaseFacts, allocations: list[dict]) -> list[dict]:
    """The refs every plan rests on: request, eligible scopes, their reports and limits, funded deliveries."""
    funded = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in allocations}
    refs = [{"source_id": facts.request.case_id, "detail": case_detail(facts)}]
    for scope in facts.scopes:
        if scope["eligible"] != 1:
            continue
        cap = scope["max_spend_usd"]
        cap_text = f" Spend cap {usd(cap)}." if cap is not None else ""
        refs.append({"source_id": scope["scope_id"], "detail": f"Eligible placement in {place(scope)}.{cap_text}"})
        for p in facts.pairs:
            if p.scope_id != scope["scope_id"]:
                continue
            for rid in p.outcome_report_ids:
                refs.append({"source_id": rid, "detail": f"{place(scope)} qualifying outcome report for {p.ad_id}"})
            for rid in p.sec_report_ids:
                refs.append({"source_id": rid, "detail": secondary_detail(store, rid)})
            if p.limit_row:
                refs.append({"source_id": p.limit_row["limit_id"], "detail": p.limit_row["reason"]})
            if (p.ad_id, p.scope_id) in funded:
                refs += [{"source_id": d, "detail": delivery_detail(store, d)} for d in p.delivery_ids]
    return refs


def evidence_refs(store: DataStore, index: SourceIndex, facts: CaseFacts, allocations: list[dict],
                  extras: list[dict] | None = None) -> tuple[list[dict], list[str]]:
    """Core refs plus the model's extra citations. Returns (refs, dropped IDs with reasons)."""
    refs = core_refs(store, facts, allocations)
    seen = {r["source_id"] for r in refs}
    dropped = []
    for extra in extras or []:
        sid, detail = str(extra.get("source_id", "")).strip(), str(extra.get("detail", "")).strip()
        if not sid or sid in seen:
            continue
        if not index.visible(sid, facts):
            dropped.append(f"{sid}: unknown or published after {facts.request.as_of}")
            continue
        if not detail and sid in store.deliveries:
            detail = delivery_detail(store, sid)
        refs.append({"source_id": sid, "detail": detail or "Cited record."})
        seen.add(sid)
    return refs, dropped
