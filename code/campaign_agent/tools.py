"""Tool schemas the model sees, and the code that answers them.

`view_creative`, `get_records` and `try_policy` only read the dataset. `submit_plan` ends
the case through the gate in agent.py. `try_policy` and `submit_plan` run the deterministic
planner on the model's policy; the model never writes an allocation.
"""
from __future__ import annotations

import json
import subprocess

from .facts import CaseFacts
from .media import creative_blocks
from .planner import GroupCap, Leg, Option, Policy, check_allocations, greedy_plan, ties
from .store import DataStore

MAX_RECORD_IDS = 40  # per get_records call; keeps one tool result small
MIN_QUOTE_CHARS = 8  # an exclusion quote must be a phrase, not a word

NUM_OR_NULL = {"type": ["number", "null"]}
STR_OR_NULL = {"type": ["string", "null"]}
STR_LIST = {"type": "array", "items": {"type": "string"}}


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


POLICY_SCHEMA = _obj({
    "excluded": {"type": "array", "description": "Ads or scopes the request's rules rule out. ad_id null = whole scope; scope_id null = the ad everywhere.",
                 "items": _obj({"ad_id": STR_OR_NULL, "scope_id": STR_OR_NULL, "reason": {"type": "string"},
                                "quote": {"type": "string", "description": "The exact words, copied from the request, "
                                          "brief, a limit row's reason or the ad's copy, that state the rule."}})},
    "unit_values": {"type": "array", "description": "net_value only: contribution per qualifying outcome before incentive. ad_id null = all ads.",
                    "items": _obj({"ad_id": STR_OR_NULL, "value_usd": {"type": "number"}})},
    "incentive_cost_usd": {**NUM_OR_NULL, "description": "Per-outcome incentive to subtract (null = the request's field)."},
    "cap_overrides": {"type": "array", "items": _obj({"ad_id": {"type": "string"}, "scope_id": {"type": "string"},
                                                       "cap_usd": {"type": "number"}, "reason": {"type": "string"}})},
    "shared_caps": {"type": "array", "description": "One cap covering several ads together. scope_ids empty = all case scopes.",
                    "items": _obj({"ad_ids": STR_LIST, "scope_ids": STR_LIST, "cap_usd": {"type": "number"},
                                   "reason": {"type": "string"}})},
    "min_confirmed_outcomes": {"type": ["integer", "null"]},
    "booking_options": {"type": "array", "description": "Whole bookings, bought entirely or not at all. Empty = normal greedy fill.",
                        "items": _obj({
                            "label": {"type": "string"},
                            "legs": {"type": "array", "items": _obj({"ad_id": {"type": "string"}, "scope_id": {"type": "string"},
                                                                     "usd": {"type": "number"},
                                                                     "stated_outcomes": {"type": ["integer", "null"]}})},
                            "stated_secondary_count": {"type": ["integer", "null"]},
                            "stated_secondary_base": {"type": ["integer", "null"]},
                            "conflicts_with": STR_LIST})},
    "max_options": {"type": ["integer", "null"], "description": "How many booking options may be bought (default 1)."},
    "judge_secondary_on_combined_purchase": {"type": "boolean"},
})

COMPARISON_SCHEMA = _obj({
    "status": {"type": "string", "enum": ["analyzed", "proposed"]},
    "comparison_id": STR_OR_NULL,
    "arms": STR_LIST, "varied": STR_LIST, "held_fixed": STR_LIST,
    "finding": STR_OR_NULL, "decision_rule": STR_OR_NULL,
    "price_per_arm_usd": NUM_OR_NULL, "one_time_fees_usd": NUM_OR_NULL,
    "result_needed_by": {**STR_OR_NULL, "description": "YYYY-MM-DD the client needs the result, if the request gives one."},
    "result_ready_by": {**STR_OR_NULL, "description": "YYYY-MM-DD the result would settle (delivery + reporting window)."},
})

CREATIVE_SCHEMA = _obj({
    "ad_variant_id": STR_OR_NULL, "element": {"type": "string"}, "reference": {"type": "string"},
    "proposed_change": {"type": "string"}, "reason": {"type": "string"}, "source_id": STR_OR_NULL,
})

TOOLS = [
    {"name": "view_creative", "strict": True,
     "description": "Look at an ad's image or video. For a video, pass the seconds to sample (null = one frame per second, at most 16).",
     "input_schema": _obj({"ad_id": {"type": "string"}, "seconds": {"type": ["array", "null"], "items": {"type": "number"}}})},
    {"name": "get_records", "strict": True,
     "description": "Raw dataset rows for any IDs (delivery_, outcome-report_, secondary-report_, ad-limit_, ab-test_, video-segment_, scope_, ad_). Rows after the cutoff are flagged.",
     "input_schema": _obj({"ids": STR_LIST})},
    # The two policy tools are not strict: their schemas have more nullable fields than strict mode
    # allows (16 per request). The gate and to_policy() validate their input instead.
    {"name": "try_policy",
     "description": "Run the planner on a policy and see the allocations, every step, and any audit problems. Does not submit.",
     "input_schema": _obj({"policy": POLICY_SCHEMA})},
    {"name": "submit_plan",
     "description": "Submit the final policy and the written parts. The gate may return problems to fix.",
     "input_schema": _obj({
         "policy": POLICY_SCHEMA,
         "creative_recommendations": {"type": "array", "items": CREATIVE_SCHEMA},
         "comparisons": {"type": "array", "items": COMPARISON_SCHEMA},
         "extra_evidence": {"type": "array", "items": _obj({"source_id": {"type": "string"}, "detail": {"type": "string"}})},
         "rationale": {"type": "string"},
     })},
]


def to_policy(raw: dict) -> Policy:
    policy = Policy()
    for e in raw.get("excluded") or []:
        ad, scope, reason = e.get("ad_id"), e.get("scope_id"), e.get("reason") or "excluded by the request"
        if ad and scope:
            policy.excluded_ads[f"{ad}@{scope}"] = reason
        elif ad:
            policy.excluded_ads[ad] = reason
        elif scope:
            policy.excluded_scopes[scope] = reason
    for u in raw.get("unit_values") or []:
        if u.get("ad_id"):
            policy.unit_value_by_ad[u["ad_id"]] = float(u["value_usd"])
        else:
            policy.unit_value = float(u["value_usd"])
    if raw.get("incentive_cost_usd") is not None:
        policy.incentive_cost = float(raw["incentive_cost_usd"])
    for c in raw.get("cap_overrides") or []:
        policy.cap_overrides[(c["ad_id"], c["scope_id"])] = float(c["cap_usd"])
    for g in raw.get("shared_caps") or []:
        policy.group_caps.append(GroupCap(ads=list(g["ad_ids"]), cap_usd=float(g["cap_usd"]),
                                          scopes=list(g.get("scope_ids") or []), reason=g.get("reason", "")))
    if raw.get("min_confirmed_outcomes"):
        policy.min_outcomes = int(raw["min_confirmed_outcomes"])
    for o in raw.get("booking_options") or []:
        policy.options.append(Option(
            label=o["label"],
            legs=[Leg(l["ad_id"], l["scope_id"], float(l["usd"]), l.get("stated_outcomes")) for l in o["legs"]],
            sec_num=o.get("stated_secondary_count"), sec_den=o.get("stated_secondary_base"),
            conflicts=list(o.get("conflicts_with") or [])))
    policy.max_options = int(raw.get("max_options") or 1)
    policy.combined_secondary = bool(raw.get("judge_secondary_on_combined_purchase"))
    return policy


def policy_problems(facts: CaseFacts, store: DataStore, raw: dict) -> list[str]:
    """IDs in the policy that do not belong to this case."""
    scopes = {s["scope_id"] for s in facts.scopes}
    ads = {p.ad_id for p in facts.pairs}
    problems = []

    def check(ad: str | None, scope: str | None, where: str) -> None:
        if ad and ad not in ads and ad not in store.ads:
            problems.append(f"{where}: unknown ad {ad}")
        if scope and scope not in scopes:
            problems.append(f"{where}: {scope} is not a scope of {facts.request.case_id}")

    for e in raw.get("excluded") or []:
        check(e.get("ad_id"), e.get("scope_id"), "excluded")
    for c in raw.get("cap_overrides") or []:
        check(c["ad_id"], c["scope_id"], "cap_overrides")
        pair = facts.pair(c["ad_id"], c["scope_id"])
        limit = pair.limit_row["max_spend_usd"] if pair and pair.limit_row else None
        if limit is not None and float(c["cap_usd"]) > limit + 1e-9:
            problems.append(f"cap_overrides: ${c['cap_usd']} for {c['ad_id']}@{c['scope_id']} is above the ad limit in "
                            f"force (${limit:g}); an override may only lower a cap.")
    for g in raw.get("shared_caps") or []:
        for a in g["ad_ids"]:
            check(a, None, "shared_caps")
        for s in g.get("scope_ids") or []:
            check(None, s, "shared_caps")
    for o in raw.get("booking_options") or []:
        for l in o["legs"]:
            check(l["ad_id"], l["scope_id"], f"booking option {o['label']}")
        count, base = o.get("stated_secondary_count"), o.get("stated_secondary_base")
        if (count is None) != (base is None) or (base is not None and base <= 0):
            problems.append(f"booking option {o['label']}: give both the stated secondary count and a base above 0, "
                            "or neither.")
    return problems


def _norm(text: str) -> str:
    return " ".join(text.lower().replace("’", "'").replace("“", '"').replace("”", '"').split())


def unquoted_exclusions(store: DataStore, facts: CaseFacts, raw: dict) -> list[str]:
    """Exclusions (of an ad or a whole scope) whose quote is not found in the case's own text."""
    req = facts.request
    sources = [req.question, store.briefs.get(req.campaign_id, "")]
    for scope in facts.scopes:
        sources += [lim["reason"] or "" for lim in store.limits_by_scope.get(scope["scope_id"], [])]
    sources += [store.ads[p.ad_id]["ad_copy"] for p in facts.pairs if p.ad_id in store.ads]
    haystack = _norm(" \n ".join(str(text or "") for text in sources))
    problems = []
    for e in raw.get("excluded") or []:
        quote = _norm(e.get("quote") or "")
        if len(quote) < MIN_QUOTE_CHARS or quote not in haystack:
            problems.append(f"exclusion of {e.get('ad_id') or e.get('scope_id')}: quote {e.get('quote')!r} is not found word for word in the "
                            "request, brief, limit reasons or ad copy. Quote the rule exactly, or drop the exclusion.")
    return problems


def run_policy(facts: CaseFacts, store: DataStore, raw: dict) -> dict:
    policy = to_policy(raw)
    plan = greedy_plan(facts, policy)
    return {
        "allocations": plan.allocations, "unallocated_usd": plan.unallocated, "steps": plan.steps,
        "chosen_options": plan.chosen_options, "option_projections": plan.projections,
        "problems": policy_problems(facts, store, raw) + check_allocations(facts, plan.allocations, policy),
        "equal_efficiency_ties": ties(facts, policy),
    }


def get_records(store: DataStore, facts: CaseFacts, ids: list[str]) -> list[dict]:
    tables = {"delivery_": ("delivery_report", "delivery_id", "delivery_date"),
              "outcome-report_": ("outcome_reports", "report_id", "reported_on"),
              "secondary-report_": ("secondary_reports", "report_id", "reported_on"),
              "ad-limit_": ("ad_limits", "limit_id", "reported_on"),
              "ab-test_": ("ab_tests", "comparison_id", "reported_on"),
              "video-segment_": ("video_segment_metrics", "segment_report_id", "reported_on"),
              "scope_": ("case_scopes", "scope_id", None), "ad_": ("ads", "ad_id", None)}
    out: list[dict] = []
    if len(ids) > MAX_RECORD_IDS:
        out.append({"note": f"only the first {MAX_RECORD_IDS} of {len(ids)} IDs are returned; ask again for the rest"})
    for rid in ids[:MAX_RECORD_IDS]:
        prefix = next((p for p in tables if rid.startswith(p)), None)
        if not prefix:
            out.append({"id": rid, "error": "unknown ID prefix"})
            continue
        table, key, date_col = tables[prefix]
        rows = [r for r in store.tables[table] if r[key] == rid]
        for r in rows:
            r = dict(r)
            if date_col and r.get(date_col) and r[date_col] > facts.request.as_of:
                r["_note"] = f"AFTER CUTOFF ({facts.request.as_of}): do not use"
            out.append(r)
        if not rows:
            out.append({"id": rid, "error": "not found"})
    return out


def view_creative(store: DataStore, ad_id: str, seconds: list[float] | None) -> list[dict]:
    ad = store.ads.get(ad_id)
    if not ad:
        return [{"type": "text", "text": f"No ad {ad_id}."}]
    paths = store.media_files(ad_id)
    header = {"type": "text", "text": f"{ad_id} ({ad['brand']}, {ad['ad_source']}) copy: {ad['ad_copy']!r} CTA: {ad['cta']!r}"}
    if not paths:
        return [header, {"type": "text", "text": "This ad has no media: it is text only."}]
    blocks = [header]
    for i, path in enumerate(paths, 1):
        label = f"Card {i} of {len(paths)}. " if len(paths) > 1 else ""
        if not path.exists():
            blocks.append({"type": "text", "text": f"{label}Media file {path.name} is missing: judge this part from the copy only."})
            continue
        try:
            media = creative_blocks(path, seconds)
        except (subprocess.SubprocessError, OSError, ValueError):  # ffmpeg/ffprobe failed or timed out
            blocks.append({"type": "text", "text": f"{label}Media file {path.name} could not be read: judge this part from the copy only."})
            continue
        blocks += ([{"type": "text", "text": label.strip()}] if label else []) + media
    return blocks


def as_text(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)
