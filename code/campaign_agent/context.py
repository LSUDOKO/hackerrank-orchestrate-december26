"""The case file the model reads: every record that bears on one request, as plain text.

Records published after the cutoff are still listed (the model needs to know a later
signed review or limit exists) but are marked AFTER CUTOFF so they are never used.
IDs mentioned in the question (a reference delivery, a peer ad) are resolved too.
"""
from __future__ import annotations

import re

from .facts import CaseFacts, Request, applicable_limit
from .planner import Policy, block_reason, greedy_plan, primary_value, ties
from .store import DataStore

REPEAT_QUESTION = re.compile(r"where could we repeat it", re.I)
ID_PATTERN = re.compile(r"\b(?:delivery|ad|scope|ab-test|outcome-report|secondary-report|ad-limit|video-segment)_\d+\b")


def _when(date: str | None, as_of: str) -> str:
    return "" if date is None or date <= as_of else " [AFTER CUTOFF]"


def _outcomes(store: DataStore, delivery_id: str, as_of: str) -> list[str]:
    lines = []
    for o in sorted(store.outcomes_by_delivery.get(delivery_id, []), key=lambda r: (r["reported_on"], r["report_id"])):
        count = "PENDING" if o["count"] is None else o["count"]
        settle = f" settles_on={o['settles_on']}" if o.get("settles_on") else ""
        definition = f' — "{o["measurement_definition"]}"' if o.get("measurement_definition") else ""
        lines.append(f"      {o['report_id']} event={o['event']} stage={o.get('stage', '')} count={count} "
                     f"reported_on={o['reported_on']}{settle}{_when(o['reported_on'], as_of)}{definition}")
    return lines


def _secondaries(store: DataStore, delivery_id: str, as_of: str) -> list[str]:
    lines = []
    for s in sorted(store.secondaries_by_delivery.get(delivery_id, []), key=lambda r: (r["reported_on"], r["report_id"])):
        num = "PENDING" if s["numerator"] is None else s["numerator"]
        settle = f" settles_on={s['settles_on']}" if s.get("settles_on") else ""
        lines.append(f"      {s['report_id']} metric={s['metric']} {num}/{s['denominator']} window={s['window_days']}d "
                     f"reported_on={s['reported_on']}{settle}{_when(s['reported_on'], as_of)}")
    return lines


def _delivery_block(store: DataStore, delivery_id: str, as_of: str) -> list[str]:
    d = store.deliveries[delivery_id]
    lines = [f"    {delivery_id} ad={d['ad_id']} scope={d['scope_id']} date={d['delivery_date']}{_when(d['delivery_date'], as_of)} "
             f"spend=${d['spend_usd']} impressions={d['impressions']} clicks={d['clicks']} "
             f"interactions={d['interactions']} video_starts={d['video_starts']}"]
    lines += _outcomes(store, delivery_id, as_of)
    lines += _secondaries(store, delivery_id, as_of)
    for ab in store.ab_by_delivery.get(delivery_id, []):
        lines.append(f"      {ab['comparison_id']} {ab['arm_id']} reported_on={ab['reported_on']}{_when(ab['reported_on'], as_of)} "
                     f"assignment: {ab['assignment_method']} | changed: {ab['changed_element']} | held fixed: {ab['held_fixed']}")
    for seg in sorted(store.segments_by_delivery.get(delivery_id, []), key=lambda r: r["segment_start_ms"]):
        lines.append(f"      {seg['segment_report_id']} {seg['segment_start_ms'] / 1000:g}s–{seg['segment_end_ms'] / 1000:g}s "
                     f"playbacks {seg['playbacks_at_start']}→{seg['playbacks_at_end']} cta_clicks={seg['cta_clicks']} "
                     f"reported_on={seg['reported_on']}{_when(seg['reported_on'], as_of)}")
    return lines


def _ad_line(store: DataStore, ad_id: str) -> str:
    ad = store.ads.get(ad_id)
    if not ad:
        return f"  {ad_id}: (no ad record)"
    media = ad["media_path"] or "none (text only)"
    return (f"  {ad_id} [{ad['ad_source']}, {ad['brand']}] CTA={ad['cta']!r} media={media}\n"
            f"    copy: {ad['ad_copy']!r}")


SCOPE_KEYS = ("country", "region", "audience", "platform", "channel", "device", "os", "language", "age_band")


def _scope_line(scope: dict) -> str:
    return ", ".join(f"{k}={scope.get(k)}" for k in SCOPE_KEYS if scope.get(k))


def _rate(count: int, delivery: dict) -> str:
    return f"{count}/{delivery['impressions']} impressions = {100 * count / delivery['impressions']:.2f}%"


def _benchmark_fit(store: DataStore, facts: CaseFacts, delivery_id: str) -> str:
    """Whether a named reference delivery is comparable with the client's own, by the brief's rule:
    same audience and placement, and a funnel report with the same event, definition and window."""
    req = facts.request
    ext = store.deliveries[delivery_id]
    ext_scope = store.scopes.get(ext["scope_id"], {})
    same_market = [s for s in facts.scopes if s["eligible"] and all(s.get(k) == ext_scope.get(k) for k in SCOPE_KEYS)]

    def visible(delivery: str) -> list[dict]:
        return [o for o in store.outcomes_by_delivery.get(delivery, []) if o["reported_on"] <= req.as_of
                and o["count"] is not None]

    no_outcome = ("" if any(o["event"] == req.success_event for o in visible(delivery_id))
                  else f" It has no {req.success_event} report, so it is no benchmark for the qualifying outcome or for spend.")
    if not same_market:
        return f"      benchmark fit (code): not comparable: no eligible case scope has its audience and placement.{no_outcome}"
    for o in (o for o in visible(delivery_id) if o["stage"] == "funnel"):
        for scope in same_market:
            for d in store.deliveries_by_scope.get(scope["scope_id"], []):
                for c in visible(d["delivery_id"]):
                    if c["event"] == o["event"] and c["measurement_definition"] == o["measurement_definition"]:
                        return (f"      benchmark fit (code): comparable for engagement. Same audience and placement as "
                                f"{scope['scope_id']}; {o['report_id']} has the same event ({o['event']}), definition and "
                                f"reporting window as the client's {c['report_id']} on {d['delivery_id']}. By the brief's "
                                f"rule it can set an {o['event']} target for the creative test: {_rate(o['count'], ext)} "
                                f"against the client's {_rate(c['count'], d)}.{no_outcome}")
    return ("      benchmark fit (code): not comparable: no client report in the same market has the same event, "
            f"definition and reporting window.{no_outcome}")


def _request_section(store: DataStore, req: Request) -> list[str]:
    return [
        f"# Request {req.case_id} (campaign {req.campaign_id})",
        f"question: {req.question}",
        f"as_of (evidence cutoff): {req.as_of}   decision_deadline: {req.decision_deadline}",
        f"budget_usd: {req.budget:g}   objective: {req.objective}   success_event: {req.success_event}",
        f"outcome_value_usd: {req.outcome_value}   incentive_cost_usd: {req.incentive_cost}",
        f"secondary metric: {req.secondary_metric} {req.operator} {req.limit:g}%",
        "",
        "## Campaign brief",
        store.briefs.get(req.campaign_id, "(no brief found)").strip(),
    ]


def _limit_lines(store: DataStore, scope_id: str, as_of: str) -> list[str]:
    """Every ad-limit row of a scope, tagged with whether it is in force at the cutoff."""
    rows = store.limits_by_scope.get(scope_id, [])
    out = []
    for lim in sorted(rows, key=lambda r: (r["ad_id"], r["effective_on"])):
        in_force = applicable_limit([r for r in rows if r["ad_id"] == lim["ad_id"]], as_of)
        tag = "IN FORCE" if in_force and in_force["limit_id"] == lim["limit_id"] else (
            "not yet effective/published" if lim["effective_on"] > as_of or lim["reported_on"] > as_of else "superseded")
        out.append(f"    {lim['limit_id']} ad={lim['ad_id']} max_spend=${lim['max_spend_usd']} "
                   f"remaining_capacity={lim['remaining_capacity']} effective_on={lim['effective_on']} "
                   f"reported_on={lim['reported_on']} [{tag}] — \"{lim['reason']}\"")
    return out


def _scopes_section(store: DataStore, facts: CaseFacts, ad_ids: set[str], delivery_ids: set[str]) -> list[str]:
    out = ["## Case scopes"]
    for scope in facts.scopes:
        cap = scope["max_spend_usd"]
        out.append(f"- {scope['scope_id']} eligible={bool(scope['eligible'])} scope_cap="
                   f"{'none' if cap is None else f'${cap:g}'} | {_scope_line(scope)}")
        for d in sorted(store.deliveries_by_scope.get(scope["scope_id"], []), key=lambda r: r["delivery_id"]):
            out += _delivery_block(store, d["delivery_id"], facts.request.as_of)
            ad_ids.add(d["ad_id"])
            delivery_ids.add(d["delivery_id"])
        out += _limit_lines(store, scope["scope_id"], facts.request.as_of)
    return out


def _related_section(store: DataStore, facts: CaseFacts, ad_ids: set[str], delivery_ids: set[str]) -> list[str]:
    """Records outside the case scopes: IDs the question names, and the campaign's peer ads."""
    req = facts.request
    extra = []
    for sid in sorted(set(ID_PATTERN.findall(req.question))):
        if sid.startswith("delivery_") and sid in store.deliveries and sid not in delivery_ids:
            d = store.deliveries[sid]
            scope = store.scopes.get(d["scope_id"], {})
            extra.append(f"- referenced {sid} in {d['scope_id']} ({_scope_line(scope)}), case={scope.get('case_id')}")
            extra += _delivery_block(store, sid, req.as_of)
            extra.append(_benchmark_fit(store, facts, sid))
            ad_ids.add(d["ad_id"])
            delivery_ids.add(sid)
        elif sid.startswith("ad_"):
            ad_ids.add(sid)
    for peer in (a for a in store.peer_ads if a["campaign_id"] == req.campaign_id):
        ad_ids.add(peer["ad_id"])
        for d in store.deliveries_by_ad.get(peer["ad_id"], []):
            if d["delivery_id"] not in delivery_ids:
                scope = store.scopes.get(d["scope_id"], {})
                extra.append(f"- peer delivery {d['delivery_id']} in {d['scope_id']} ({_scope_line(scope)})")
                extra += _delivery_block(store, d["delivery_id"], req.as_of)
                delivery_ids.add(d["delivery_id"])
    return ["## Referenced and peer records"] + extra if extra else []


def _follow_up_section(store: DataStore, facts: CaseFacts) -> list[str]:
    """A request asking where a credited edit could be repeated gets a follow-up test as well (D19)."""
    req = facts.request
    tests = sorted({ab["comparison_id"] for s in facts.scopes for d in store.deliveries_by_scope.get(s["scope_id"], [])
                    for ab in store.ab_by_delivery.get(d["delivery_id"], []) if ab["reported_on"] <= req.as_of})
    if not REPEAT_QUESTION.search(req.question) or not tests:
        return []
    return ["## Follow-up test (code)",
            f"The question asks where the credited edit could be repeated, and {', '.join(tests)} is the completed test. "
            "Besides the analyzed comparison, give one proposed comparison and one creative recommendation for the ad it "
            "would change. If the completed test changed one element, propose repeating that edit as a test on the "
            "comparable ad in the case scope where it is untested. If it changed several, propose a test that changes "
            "only one of them, so the credit can be isolated. A proposed test is a plan for later: it moves no money today."]


def _defaults_section(facts: CaseFacts) -> list[str]:
    """What code's default rules make of each pair, so the model sees what its policy changes."""
    req = facts.request
    policy = Policy()
    out = ["## Code's per-pair facts at the cutoff (default rules)"]
    for p in facts.pairs:
        value = primary_value(req, p, policy)
        out.append(f"- {p.ad_id}@{p.scope_id}: spend=${p.spend:g} outcomes={p.outcomes} ({p.outcome_status}) "
                   f"{req.objective}={value} secondary={p.sec_num}/{p.sec_den}={p.sec_rate} ({p.sec_status}"
                   f"{', expected ' + p.sec_settles_on if p.sec_settles_on else ''}) "
                   f"ad_cap_in_force={p.ad_cap} | {block_reason(facts, p, policy) or 'fundable'}")
    plan = greedy_plan(facts, policy)
    out.append(f"Default plan: {plan.allocations} unallocated={plan.unallocated}")
    for group in ties(facts, policy):
        out.append(f"TIE: {', '.join(group)} have exactly equal efficiency; the request text must decide.")
    return out


def case_file(store: DataStore, facts: CaseFacts) -> str:
    """The first message of a case: request, brief, scopes with their records, related records, ads, defaults."""
    ad_ids: set[str] = set()
    delivery_ids: set[str] = set()
    sections = [
        _request_section(store, facts.request),
        _scopes_section(store, facts, ad_ids, delivery_ids),
        _related_section(store, facts, ad_ids, delivery_ids),
        ["## Ads (open media with view_creative)"] + [_ad_line(store, a) for a in sorted(ad_ids)],
        _defaults_section(facts),
        _follow_up_section(store, facts),
    ]
    return "\n\n".join("\n".join(s) for s in sections if s)
