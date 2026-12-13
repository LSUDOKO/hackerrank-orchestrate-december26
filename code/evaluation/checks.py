"""Per-case checks that need no answer key: evidence, reasoning, decision and the agent's trace.

Each check returns a list of findings. A finding is ("fail" | "warn", message).
The metric check recomputes spend and outcomes straight from the raw tables, by a
path separate from campaign_agent.facts, so a bug there shows up here. The trace
checks read what the agent did, not only what it wrote.
"""
from __future__ import annotations

import json
import re

from campaign_agent.agent import states_date
from campaign_agent.answer import metric_status_problems
from campaign_agent.context import REPEAT_QUESTION, case_file
from campaign_agent.evidence import SourceIndex
from campaign_agent.facts import CaseFacts
from campaign_agent.planner import Policy, check_allocations, greedy_plan
from campaign_agent.store import DataStore
from campaign_agent.tools import unquoted_exclusions

Finding = tuple[str, str]
TIMESTAMP = re.compile(r"(\d{1,2}):(\d{2}(?:\.\d+)?)")
PLAYBACK_QUESTION = re.compile(r"playback|\bplayed\b|served window|video segment|segment (metric|engagement)|portion", re.I)
TIME_BOUND = re.compile(r"\d+(\.\d+)?\s*(s|sec|seconds)\b|\d{1,2}:\d{2}")
DOLLARS = re.compile(r"\$\s?([\d,]+(?:\.\d+)?)")
PERCENT = re.compile(r"(\d+(?:\.\d+)?)%")


def _cell(row: dict, col: str) -> list[dict]:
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
    for cr in _cell(row, "creative_recommendations_json"):
        if cr.get("source_id") and cr["source_id"] not in ids:
            out.append(("fail", f"creative source {cr['source_id']} is not in evidence_refs_json"))
    return out


def raw_pair_totals(store: DataStore, scope_id: str, ad_id: str, as_of: str) -> tuple[float, int | None]:
    """Spend and the latest confirmed outcome count by the cutoff, read straight from the tables."""
    rows = store.tables["delivery_report"]
    deliveries = [d for d in rows if d["scope_id"] == scope_id and d["ad_id"] == ad_id and d["delivery_date"] <= as_of]
    spend = round(sum(d["spend_usd"] for d in deliveries), 2)
    total = 0
    for d in deliveries:
        reports = [o for o in store.tables["outcome_reports"]
                   if o["delivery_id"] == d["delivery_id"] and o["stage"] == "outcome" and o["reported_on"] <= as_of
                   and "operational" not in (o.get("measurement_definition") or "").lower()]
        if not reports:
            return spend, None
        latest = max(reports, key=lambda o: (o["reported_on"], o["report_id"]))
        if latest["count"] is None:
            return spend, None
        total += latest["count"]
    return spend, total


QUOTE_MARKS = re.compile(r"[\"“”‘’']")
VISUAL_WORDS = ("image", "overlay", "frame", "photo", "shot", "scene", "logo", "background", "visual", "artwork", "cover", "subhead")


def _is_visual(cr: dict) -> bool:
    text = ((cr.get("reference") or "") + " " + (cr.get("element") or "")).lower()
    return bool(TIMESTAMP.search(text)) or any(word in text for word in VISUAL_WORDS)


def _grounded_reference(store: DataStore, cr: dict) -> bool:
    """A reference counts as grounded when it holds a video timestamp, names a visual detail, or quotes
    a line that appears word for word in the copy of the ad or of its cited source ad."""
    ref = cr.get("reference") or ""
    if not ref or _is_visual(cr):
        return True
    copies = [store.ads[a]["ad_copy"] or "" for a in (cr.get("ad_variant_id"), cr.get("source_id")) if a in store.ads]
    fragments = [f.strip(" .,:;") for f in QUOTE_MARKS.split(ref) if len(f.strip(" .,:;")) >= 12]
    return any(f in copy for f in fragments for copy in copies)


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
    out += [("fail", p) for p in metric_status_problems(_cell(row, "decision_metrics_json"))]
    for cr in _cell(row, "creative_recommendations_json"):
        if cr.get("ad_variant_id") and cr["ad_variant_id"] not in store.ads:
            out.append(("fail", f"creative ad {cr['ad_variant_id']} does not exist (a new idea takes a null ad ID)"))
        ad = store.ads.get(cr.get("ad_variant_id") or "")
        if ad and not _grounded_reference(store, cr):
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
            if "fits_deadline" in c and not states_date(facts.request.question, c["result_needed_by"]):
                out.append(("fail", "fits_deadline given but the request names no result date"))
    question = facts.request.question.lower()
    priced = re.search(r"\$\d+[^.]*\b(per|each|an?)\s+arm|per-arm", question)
    if priced and not any("estimated_cost_usd" in c for c in _cell(row, "comparisons_json")):
        out.append(("warn", "the request prices a test arm but no proposed test carries cost fields"))
    proposed = [c for c in _cell(row, "comparisons_json") if c["status"] == "proposed"]
    if proposed and len(_cell(row, "creative_recommendations_json")) != 1:
        out.append(("warn", "a proposed test should come with exactly one creative recommendation"))
    if REPEAT_QUESTION.search(question) and not proposed:
        out.append(("warn", "the request asks where to repeat the edit but no follow-up test is proposed (D19)"))
    written = row["creative_recommendations_json"] + row["comparisons_json"] + row["rationale"]
    if PLAYBACK_QUESTION.search(question) and not TIME_BOUND.search(written):
        out.append(("warn", "the request depends on which portion played but no window bounds are given"))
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


def tool_calls(trace: dict) -> list[dict]:
    return [c for turn in trace.get("turns", []) for c in turn["content"] if c.get("type") == "tool_use"]


def trace_checks(store: DataStore, facts: CaseFacts, row: dict, trace: dict) -> list[Finding]:
    """What the agent did: it opened every creative it describes visually, every exclusion still quotes
    its rule, every test price it used is stated in the case's evidence, and a comparable peer extract's
    engagement target rate reaches the rationale (D17)."""
    out: list[Finding] = []
    text = case_file(store, facts)
    for line in (x for x in text.splitlines() if "comparable for engagement" in x):
        target = round(float(PERCENT.findall(line)[0]), 1)  # the extract's own rate comes first
        if target not in {round(float(x), 1) for x in PERCENT.findall(row["rationale"])}:
            out.append(("warn", f"a comparable peer extract's {target}% engagement target is missing from the rationale"))
    viewed = {c["input"].get("ad_id") for c in tool_calls(trace) if c["name"] == "view_creative"}
    for cr in _cell(row, "creative_recommendations_json"):
        ad = cr.get("ad_variant_id")
        if _is_visual(cr) and ad in store.ads and store.ads[ad]["media_path"] and ad not in viewed:
            out.append(("warn", f"visual detail of {ad} cited but the creative was never opened"))
    sub = trace.get("submission")
    if not sub:
        return out
    out += [("fail", f"exclusion: {p}") for p in unquoted_exclusions(store, facts, sub["policy"])]
    stated = {float(x.replace(",", "")) for x in DOLLARS.findall(text)}
    for c in sub.get("comparisons") or []:
        price = c.get("price_per_arm_usd")
        if price is None:
            continue
        fees = c.get("one_time_fees_usd") or 0
        arms_cost = len(c["arms"]) * price
        if not {price, arms_cost, arms_cost + fees} & stated:
            out.append(("warn", f"test price ${price:g} per arm is not stated in the case evidence"))
    return out


def verdict(findings: list[Finding]) -> str:
    if any(level == "fail" for level, _ in findings):
        return "FAIL"
    return "WARN" if findings else "PASS"
