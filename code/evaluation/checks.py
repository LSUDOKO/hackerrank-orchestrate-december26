"""Per-case checks that need no answer key: evidence, reasoning and decision.

Each check returns a list of findings. A finding is ("fail" | "warn", message).
The metric check recomputes spend and outcomes straight from the raw tables, by a
path separate from campaign_agent.facts, so a bug there shows up here.
"""
from __future__ import annotations

import json
import re

from campaign_agent.evidence import SourceIndex
from campaign_agent.facts import CaseFacts
from campaign_agent.planner import Policy, check_allocations, greedy_plan
from campaign_agent.store import DataStore

Finding = tuple[str, str]
TIMESTAMP = re.compile(r"(\d{1,2}):(\d{2}(?:\.\d+)?)")


def _cell(row: dict, col: str) -> list:
    return json.loads(row[col])


def evidence_checks(store: DataStore, index: SourceIndex, facts: CaseFacts, row: dict) -> list[Finding]:
    out: list[Finding] = []
    refs = _cell(row, "evidence_refs_json")
    ids = [r["source_id"] for r in refs]
    if facts.request.case_id not in ids:
        out.append(("fail", "the request itself is not cited"))
    for scope in facts.scopes:
        if scope["eligible"] and scope["scope_id"] not in ids:
            out.append(("warn", f"eligible scope {scope['scope_id']} not cited"))
    for rid in ids:
        if not index.visible(rid, facts):
            out.append(("fail", f"cites {rid}, unknown or published after the cutoff {facts.request.as_of}"))
    if len(ids) != len(set(ids)):
        out.append(("warn", "duplicate citations"))
    return out


def raw_pair_totals(store: DataStore, scope_id: str, ad_id: str, as_of: str) -> tuple[float, int | None]:
    """Spend and the latest confirmed outcome count by the cutoff, read straight from the tables."""
    rows = store.tables["delivery_report"]
    deliveries = [d for d in rows if d["scope_id"] == scope_id and d["ad_id"] == ad_id and d["delivery_date"] <= as_of]
    spend = round(sum(d["spend_usd"] for d in deliveries), 2)
    total = 0
    for d in deliveries:
        reports = [o for o in store.tables["outcome_reports"]
                   if o["delivery_id"] == d["delivery_id"] and o["stage"] == "outcome" and o["reported_on"] <= as_of]
        if not reports:
            return spend, None
        latest = max(reports, key=lambda o: (o["reported_on"], o["report_id"]))
        if latest["count"] is None:
            return spend, None
        total += latest["count"]
    return spend, total


def reasoning_checks(store: DataStore, facts: CaseFacts, row: dict, unallocated: float) -> list[Finding]:
    out: list[Finding] = []
    for m in _cell(row, "decision_metrics_json"):
        if "spend_usd" not in m:
            continue
        spend, outcomes = raw_pair_totals(store, m["scope"]["scope_id"], m["ad_variant_id"], facts.request.as_of)
        if abs(spend - m["spend_usd"]) > 0.01:
            out.append(("fail", f"{m['ad_variant_id']} spend {m['spend_usd']} but the delivery rows sum to {spend}"))
        if outcomes is not None and m.get("qualifying_outcomes") not in (None, outcomes):
            out.append(("warn", f"{m['ad_variant_id']} outcomes {m['qualifying_outcomes']} vs latest raw reports {outcomes}"))
    for cr in _cell(row, "creative_recommendations_json"):
        ad = store.ads.get(cr.get("ad_variant_id") or "")
        ref = cr.get("reference", "")
        stamps = TIMESTAMP.findall(ref)
        if ad and not stamps and ref and ref.strip("'\"“”") not in ad["ad_copy"] and "image" not in cr.get("element", "").lower():
            out.append(("warn", f"creative reference for {ad['ad_id']} is not a copy line, timestamp or image detail"))
        if not cr.get("source_id"):
            out.append(("warn", "creative recommendation has no source record"))
    for c in _cell(row, "comparisons_json"):
        if c["status"] == "analyzed" and not store.ab_by_comparison.get(c.get("comparison_id") or ""):
            out.append(("fail", f"analyzed comparison {c.get('comparison_id')} does not exist"))
        if c["status"] == "proposed":
            if len(c.get("varied", [])) != 1:
                out.append(("warn", "proposed test varies more than one element"))
            if not c.get("decision_rule"):
                out.append(("fail", "proposed test has no decision rule"))
            if "estimated_cost_usd" in c:
                if abs(c["available_for_test_usd"] - unallocated) > 0.01:
                    out.append(("fail", "available_for_test_usd differs from the unallocated budget"))
                if c["fits_budget"] != (c["estimated_cost_usd"] <= c["available_for_test_usd"] + 1e-6):
                    out.append(("fail", "fits_budget contradicts the cost and the money available"))
    question = facts.request.question.lower()
    priced = re.search(r"\$\d+[^.]*\b(per|each|an?)\s+arm|per-arm", question)
    if priced and not any("estimated_cost_usd" in c for c in _cell(row, "comparisons_json")):
        out.append(("warn", "the request prices a test arm but no proposed test carries cost fields"))
    return out


def decision_checks(facts: CaseFacts, row: dict, policy: Policy | None) -> list[Finding]:
    out: list[Finding] = []
    allocations = _cell(row, "allocations_json")
    policy = policy or Policy()
    for problem in check_allocations(facts, allocations, policy):
        out.append(("fail", problem))
    spent = sum(a["allocation_usd"] for a in allocations)
    if abs(spent + float(row["unallocated_budget_usd"]) - facts.request.budget) > 0.01:
        out.append(("fail", "allocations plus unallocated do not add up to the budget"))
    default = {(a["ad_variant_id"], a["scope"]["scope_id"], a["allocation_usd"]) for a in greedy_plan(facts, Policy()).allocations}
    ours = {(a["ad_variant_id"], a["scope"]["scope_id"], a["allocation_usd"]) for a in allocations}
    if ours != default and not (policy.excluded_ads or policy.excluded_scopes or policy.group_caps or policy.options
                                or policy.cap_overrides or policy.unit_value_by_ad or policy.unit_value is not None
                                or policy.min_outcomes > 1):
        out.append(("warn", "plan differs from the default rules with no policy reason recorded"))
    if not row["rationale"].strip():
        out.append(("fail", "empty rationale"))
    return out


def verdict(findings: list[Finding]) -> str:
    if any(level == "fail" for level, _ in findings):
        return "FAIL"
    return "WARN" if findings else "PASS"
