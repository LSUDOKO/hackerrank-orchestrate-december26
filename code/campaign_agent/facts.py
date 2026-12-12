"""Evidence available for one request at its `as_of` cutoff.

`build_case_facts` joins the request's scopes to their deliveries, the outcome and
secondary snapshots published by the cutoff, and the ad limits in force on that day.
The result is plain data: the planner ranks it, the agent reads it, the gate checks
the agent against it.

Cutoff rules (see docs/DECISIONS.md):
* a delivery counts only if it ran on or before `as_of`;
* a report counts only if `reported_on <= as_of`; the latest such snapshot wins;
* a report with `settles_on` set and no count is pending until that date;
* an ad limit applies only if both `reported_on` and `effective_on` are on or before
  `as_of`; among those the latest `effective_on` (then `reported_on`) wins.
"""
from __future__ import annotations

from dataclasses import dataclass

from .store import DataStore

CONFIRMED, PENDING, UNAVAILABLE = "confirmed", "pending", "unavailable"
RATE_EPS = 1e-9  # a rate exactly at the limit passes; guards float noise in the percentage
OPERATIONAL_EXPORT = "Operational dashboard export"  # requests say it "can help explain demand"; it is not a confirmed count


def _num(value: str | None) -> float | None:
    value = (value or "").strip()
    return float(value) if value else None


def _confirms_outcomes(report: dict) -> bool:
    """False for an operational dashboard export: it counts raw submissions, not fulfilled outcomes."""
    return not (report.get("measurement_definition") or "").startswith(OPERATIONAL_EXPORT)


def _latest(rows: list[dict], as_of: str) -> dict | None:
    visible = [r for r in rows if r["reported_on"] <= as_of]
    return max(visible, key=lambda r: r["reported_on"]) if visible else None


def applicable_limit(rows: list[dict], as_of: str) -> dict | None:
    """The ad-limit row in force on `as_of`, or None when no row has taken effect."""
    live = [r for r in rows if r["reported_on"] <= as_of and r["effective_on"] <= as_of]
    return max(live, key=lambda r: (r["effective_on"], r["reported_on"], r["limit_id"])) if live else None


@dataclass
class Request:
    case_id: str
    campaign_id: str
    question: str
    as_of: str
    decision_deadline: str
    budget: float
    objective: str
    success_event: str
    outcome_value: float | None
    incentive_cost: float | None
    secondary_metric: str
    operator: str
    limit: float

    @classmethod
    def from_row(cls, row: dict) -> "Request":
        return cls(
            case_id=row["case_id"],
            campaign_id=row["campaign_id"],
            question=row["question"],
            as_of=row["as_of"],
            decision_deadline=row["decision_deadline"],
            budget=float(row["budget_usd"]),
            objective=row["objective"],
            success_event=row["success_event"],
            outcome_value=_num(row["outcome_value_usd"]),
            incentive_cost=_num(row["incentive_cost_usd"]),
            secondary_metric=row["secondary_metric"],
            operator=row["secondary_operator"],
            limit=float(row["secondary_limit_pct"]),
        )

    def passes(self, rate: float) -> bool:
        return rate <= self.limit + RATE_EPS if self.operator == "<=" else rate >= self.limit - RATE_EPS


@dataclass
class Pair:
    """One ad's evidence in one case scope (deliveries pooled when an ad ran twice)."""

    ad_id: str
    scope_id: str
    delivery_ids: list[str]
    spend: float
    outcomes: int | None
    outcome_status: str
    outcome_report_ids: list[str]
    sec_num: int | None
    sec_den: int | None
    sec_status: str
    sec_report_ids: list[str]
    sec_settles_on: str | None
    limit_row: dict | None

    @property
    def sec_rate(self) -> float | None:
        if self.sec_status != CONFIRMED or not self.sec_den:
            return None
        return round(100.0 * self.sec_num / self.sec_den, 2)

    @property
    def ad_cap(self) -> float | None:
        return None if self.limit_row is None else self.limit_row["max_spend_usd"]


@dataclass
class CaseFacts:
    request: Request
    scopes: list[dict]
    pairs: list[Pair]

    def scope(self, scope_id: str) -> dict | None:
        return next((s for s in self.scopes if s["scope_id"] == scope_id), None)

    def pair(self, ad_id: str, scope_id: str) -> Pair | None:
        return next((p for p in self.pairs if p.ad_id == ad_id and p.scope_id == scope_id), None)


def _pool_outcomes(reports: list[dict | None]) -> tuple[int | None, str, list[str]]:
    if not reports or any(r is None for r in reports):
        return None, UNAVAILABLE, [r["report_id"] for r in reports if r]
    ids = [r["report_id"] for r in reports]
    if any(r["count"] is None for r in reports):
        return None, PENDING, ids
    return sum(r["count"] for r in reports), CONFIRMED, ids


def _pool_secondary(reports: list[dict | None]) -> tuple[int | None, int | None, str, list[str], str | None]:
    if not reports or any(r is None for r in reports):
        return None, None, UNAVAILABLE, [r["report_id"] for r in reports if r], None
    ids = [r["report_id"] for r in reports]
    pending = [r for r in reports if r["numerator"] is None]
    if pending:
        return None, None, PENDING, ids, max((r["settles_on"] or "") for r in pending) or None
    num = sum(r["numerator"] for r in reports)
    den = sum(r["denominator"] for r in reports)
    status = CONFIRMED if den else UNAVAILABLE
    return num, den, status, ids, None


def build_case_facts(store: DataStore, row: dict) -> CaseFacts:
    req = Request.from_row(row)
    scopes = sorted(store.scopes_by_case.get(req.case_id, []), key=lambda s: s["scope_id"])
    pairs: list[Pair] = []
    for scope in scopes:
        sid = scope["scope_id"]
        limits = store.limits_by_scope.get(sid, [])
        by_ad: dict[str, list[dict]] = {}
        for d in store.deliveries_by_scope.get(sid, []):
            if d["delivery_date"] <= req.as_of:
                by_ad.setdefault(d["ad_id"], []).append(d)
        for ad_id, dels in sorted(by_ad.items()):
            dels.sort(key=lambda d: d["delivery_id"])
            outs = [
                _latest([o for o in store.outcomes_by_delivery.get(d["delivery_id"], [])
                         if o["event"] == req.success_event and _confirms_outcomes(o)], req.as_of)
                for d in dels
            ]
            secs = [
                _latest([s for s in store.secondaries_by_delivery.get(d["delivery_id"], [])
                         if s["metric"] == req.secondary_metric], req.as_of)
                for d in dels
            ]
            outcomes, o_status, o_ids = _pool_outcomes(outs)
            num, den, s_status, s_ids, s_settle = _pool_secondary(secs)
            ad_limits = [r for r in limits if r["ad_id"] == ad_id]
            pairs.append(Pair(
                ad_id=ad_id, scope_id=sid, delivery_ids=[d["delivery_id"] for d in dels],
                spend=round(sum(d["spend_usd"] for d in dels), 2),
                outcomes=outcomes, outcome_status=o_status, outcome_report_ids=o_ids,
                sec_num=num, sec_den=den, sec_status=s_status,
                sec_report_ids=s_ids, sec_settles_on=s_settle,
                limit_row=applicable_limit(ad_limits, req.as_of),
            ))
    return CaseFacts(request=req, scopes=scopes, pairs=pairs)
