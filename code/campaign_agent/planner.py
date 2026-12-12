"""Deterministic metrics, ranking and budget planning.

The planner is the agent's calculator and its fallback. The agent reads the request and
writes a `Policy`: the case-specific rules found in the question, the brief and the
ad-limit notes (exclusions, shared caps, signed unit values, fixed booking options).
The planner turns facts plus policy into allocations two ways:

* greedy fill: rank every fundable ad-and-scope pair by the objective and give each the
  smallest of its ad cap, its scope's remaining room, any shared cap's room and the
  budget left;
* fixed options: when the request offers whole bookings (blocks, reservations, bundles),
  try every allowed combination and keep the best one that fits every limit.

`check_allocations` re-derives every limit to audit any plan, including the model's.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from fractions import Fraction

from .facts import CONFIRMED, CaseFacts, Pair, Request

EPS = 1e-6


@dataclass
class GroupCap:
    """One cap shared by several ads (in any of the case's scopes, unless scopes are given)."""

    ads: list[str]
    cap_usd: float
    scopes: list[str] = field(default_factory=list)
    reason: str = ""

    def covers(self, ad_id: str, scope_id: str) -> bool:
        return ad_id in self.ads and (not self.scopes or scope_id in self.scopes)


@dataclass
class Leg:
    ad_id: str
    scope_id: str
    usd: float
    outcomes: int | None = None  # stated projection; None = project from the pair's history


@dataclass
class Option:
    """A whole booking that is bought entirely or not at all."""

    label: str
    legs: list[Leg]
    sec_num: int | None = None  # stated projected secondary counts, when the request gives them
    sec_den: int | None = None
    conflicts: list[str] = field(default_factory=list)  # labels that cannot be bought with this one


@dataclass
class Policy:
    """Request-specific rules the model reads from the text; the defaults are the plain rules."""

    excluded_scopes: dict[str, str] = field(default_factory=dict)  # scope_id -> reason
    excluded_ads: dict[str, str] = field(default_factory=dict)  # ad_id or "ad_id@scope_id" -> reason
    unit_value: float | None = None  # net_value: value per qualifying outcome (overrides the request)
    unit_value_by_ad: dict[str, float] = field(default_factory=dict)
    incentive_cost: float | None = None
    cap_overrides: dict[tuple[str, str], float] = field(default_factory=dict)  # (ad, scope) -> USD
    group_caps: list[GroupCap] = field(default_factory=list)
    min_outcomes: int = 1  # least confirmed outcomes before a pair is funded
    options: list[Option] = field(default_factory=list)  # non-empty = fixed-option booking mode
    max_options: int = 1
    combined_secondary: bool = False  # options: judge the stated secondary over the whole purchase


def unit_value(req: Request, policy: Policy, ad_id: str) -> float | None:
    """Net value of one qualifying outcome for this ad, after the per-outcome incentive."""
    value = policy.unit_value_by_ad.get(ad_id, policy.unit_value if policy.unit_value is not None else req.outcome_value)
    if value is None:
        return None
    incentive = policy.incentive_cost if policy.incentive_cost is not None else (req.incentive_cost or 0.0)
    return value - incentive


def primary_value(req: Request, pair: Pair, policy: Policy | None = None) -> float | None:
    """The objective's metric for one pair: CPO in USD, net value in USD, or the outcome count."""
    policy = policy or Policy()
    if pair.outcome_status != CONFIRMED or pair.outcomes is None:
        return None
    if req.objective == "cost_per_outcome":
        return round(pair.spend / pair.outcomes, 2) if pair.outcomes else None
    if req.objective == "net_value":
        per_unit = unit_value(req, policy, pair.ad_id)
        return None if per_unit is None else round(pair.outcomes * per_unit - pair.spend, 2)
    return pair.outcomes


def efficiency(req: Request, pair: Pair, policy: Policy) -> float | None:
    """Higher is better: outcomes per dollar, or net value per dollar for net_value."""
    if pair.outcome_status != CONFIRMED or not pair.outcomes or pair.spend <= 0:
        return None
    if req.objective == "net_value":
        value = primary_value(req, pair, policy)
        return None if value is None else value / pair.spend
    return pair.outcomes / pair.spend


def ad_cap(pair: Pair, policy: Policy) -> float | None:
    return policy.cap_overrides.get((pair.ad_id, pair.scope_id), pair.ad_cap)


def exclusion(policy: Policy, ad_id: str, scope_id: str) -> str | None:
    return (policy.excluded_scopes.get(scope_id) or policy.excluded_ads.get(f"{ad_id}@{scope_id}")
            or policy.excluded_ads.get(ad_id))


def evidence_block(facts: CaseFacts, pair: Pair, policy: Policy) -> str | None:
    """Why this pair's evidence cannot back a booking today (None = it can)."""
    req = facts.request
    scope = facts.scope(pair.scope_id)
    if not scope or scope["eligible"] != 1:
        return "scope is not eligible"
    reason = exclusion(policy, pair.ad_id, pair.scope_id)
    if reason:
        return reason
    if pair.outcome_status != CONFIRMED:
        return f"qualifying outcome report is {pair.outcome_status}"
    if (pair.outcomes or 0) < max(policy.min_outcomes, 1):
        return f"only {pair.outcomes or 0} confirmed outcomes (needs {max(policy.min_outcomes, 1)})"
    if pair.sec_status != CONFIRMED:
        return f"secondary metric is {pair.sec_status}"
    if not req.passes(pair.sec_rate):
        return f"secondary {pair.sec_rate}% misses {req.operator} {req.limit:g}%"
    return None


def block_reason(facts: CaseFacts, pair: Pair, policy: Policy) -> str | None:
    """Why this pair cannot take greedy money today, or None if it can."""
    reason = evidence_block(facts, pair, policy)
    if reason:
        return reason
    cap = ad_cap(pair, policy)
    if cap is not None and cap <= EPS:
        return "the ad limit in force is $0"
    scope_cap = (facts.scope(pair.scope_id) or {}).get("max_spend_usd")
    if scope_cap is not None and scope_cap <= EPS:
        return "the scope cap is $0"
    if facts.request.objective == "net_value":
        value = primary_value(facts.request, pair, policy)
        if value is None:
            return "no value per outcome available"
        if value <= 0:
            return "net value is not positive"
    return None


def rank_key(req: Request, pair: Pair, policy: Policy) -> tuple[float, int, str, str]:
    # Best efficiency first; ties go to more confirmed outcomes, then stable IDs.
    return (-efficiency(req, pair, policy), -(pair.outcomes or 0), pair.scope_id, pair.ad_id)


def ranked_candidates(facts: CaseFacts, policy: Policy) -> list[Pair]:
    req = facts.request
    fundable = [p for p in facts.pairs if block_reason(facts, p, policy) is None]
    return sorted(fundable, key=lambda p: rank_key(req, p, policy))


def ties(facts: CaseFacts, policy: Policy) -> list[list[str]]:
    """Fundable pairs in one scope with exactly equal efficiency: the text, not the ad ID, must decide."""
    req = facts.request
    groups: dict[tuple, list[str]] = {}
    for p in ranked_candidates(facts, policy):
        groups.setdefault((p.scope_id, round(efficiency(req, p, policy), 9)), []).append(f"{p.ad_id}@{p.scope_id}")
    return [g for g in groups.values() if len(g) > 1]


@dataclass
class Plan:
    allocations: list[dict]
    unallocated: float
    steps: list[str]
    chosen_options: list[str] = field(default_factory=list)
    projections: dict[str, dict] = field(default_factory=dict)  # option label -> projected numbers


def money(x: float) -> float:
    x = round(x, 2)
    return int(x) if abs(x - round(x)) < EPS else x


class Room:
    """Room left under the budget, each scope cap and each shared cap."""

    def __init__(self, facts: CaseFacts, policy: Policy, budget: float):
        self.policy = policy
        self.budget = budget
        self.scope_room = {s["scope_id"]: s["max_spend_usd"] for s in facts.scopes}
        self.group_room = [g.cap_usd for g in policy.group_caps]

    def room(self, pair: Pair) -> float:
        limits = [self.budget]
        if self.scope_room.get(pair.scope_id) is not None:
            limits.append(self.scope_room[pair.scope_id])
        cap = ad_cap(pair, self.policy)
        if cap is not None:
            limits.append(cap)
        limits += [r for g, r in zip(self.policy.group_caps, self.group_room) if g.covers(pair.ad_id, pair.scope_id)]
        return min(limits)

    def spend(self, ad_id: str, scope_id: str, usd: float) -> None:
        self.budget -= usd
        if self.scope_room.get(scope_id) is not None:
            self.scope_room[scope_id] -= usd
        for i, g in enumerate(self.policy.group_caps):
            if g.covers(ad_id, scope_id):
                self.group_room[i] -= usd


def greedy_plan(facts: CaseFacts, policy: Policy | None = None, budget: float | None = None) -> Plan:
    """Fill the budget in efficiency order; each pair takes all the room it has."""
    policy = policy or Policy()
    if policy.options:
        return options_plan(facts, policy, budget)
    ledger = Room(facts, policy, facts.request.budget if budget is None else budget)
    allocations, steps = [], []
    for pair in ranked_candidates(facts, policy):
        if ledger.budget <= EPS:
            break
        amount = round(ledger.room(pair), 2)
        if amount <= EPS:
            steps.append(f"{pair.ad_id}@{pair.scope_id}: no room left")
            continue
        allocations.append({"ad_variant_id": pair.ad_id, "scope": {"scope_id": pair.scope_id},
                            "allocation_usd": money(amount)})
        ledger.spend(pair.ad_id, pair.scope_id, amount)
        steps.append(f"{pair.ad_id}@{pair.scope_id}: ${money(amount)} (budget left ${money(ledger.budget)})")
    return Plan(allocations=allocations, unallocated=money(max(ledger.budget, 0.0)), steps=steps)


# ---- fixed booking options ---------------------------------------------------------

def projected_outcomes(facts: CaseFacts, leg: Leg) -> int | None:
    """Stated count, else floor(leg price x historical outcomes per historical dollar), exactly."""
    if leg.outcomes is not None:
        return leg.outcomes
    pair = facts.pair(leg.ad_id, leg.scope_id)
    if pair is None or pair.outcome_status != CONFIRMED or not pair.spend:
        return None
    return math.floor(Fraction(str(leg.usd)) * pair.outcomes / Fraction(str(pair.spend)))


def evaluate_options(facts: CaseFacts, policy: Policy, chosen: list[Option], budget: float) -> tuple[tuple, dict] | str:
    """Score one combination, or say why it is not allowed."""
    req = facts.request
    labels = {o.label for o in chosen}
    for o in chosen:
        if labels & set(o.conflicts):
            return f"{o.label} conflicts with {sorted(labels & set(o.conflicts))}"
    ledger = Room(facts, policy, budget)
    outcomes, value, usd, sec_num, sec_den = 0, 0.0, 0.0, 0, 0
    for o in chosen:
        for leg in o.legs:
            pair = facts.pair(leg.ad_id, leg.scope_id)
            if pair is None:
                return f"{leg.ad_id} has no delivery evidence in {leg.scope_id}"
            stated_sec = o.sec_den is not None
            block = evidence_block(facts, pair, policy)
            if block and not (stated_sec and block.startswith("secondary")):
                return f"{leg.ad_id}@{leg.scope_id}: {block}"
            if leg.usd > ledger.room(pair) + EPS:
                return f"{leg.ad_id}@{leg.scope_id}: ${leg.usd:g} exceeds the room left"
            ledger.spend(leg.ad_id, leg.scope_id, leg.usd)
            n = projected_outcomes(facts, leg)
            if n is None:
                return f"{leg.ad_id}@{leg.scope_id}: no settled history to project from"
            outcomes += n
            usd += leg.usd
            if req.objective == "net_value":
                per_unit = unit_value(req, policy, leg.ad_id)
                if per_unit is None:
                    return f"no signed unit value for {leg.ad_id}"
                value += n * per_unit
        if o.sec_den is not None:
            if not policy.combined_secondary and not req.passes(round(100 * o.sec_num / o.sec_den, 2)):
                return f"{o.label}: projected secondary {100 * o.sec_num / o.sec_den:.2f}% misses the limit"
            sec_num, sec_den = sec_num + o.sec_num, sec_den + o.sec_den
    if policy.combined_secondary and sec_den and not req.passes(round(100 * sec_num / sec_den, 2)):
        return f"combined projected secondary {100 * sec_num / sec_den:.2f}% misses the limit"
    net = round(value - usd, 2)
    if chosen and req.objective == "net_value" and net <= 0:
        return f"net value {net} is not positive"
    if chosen and outcomes <= 0:
        return "no projected outcomes"
    if req.objective == "net_value":
        score = (net, -usd)
    elif req.objective == "max_confirmed_outcomes":
        score = (outcomes, -usd)
    else:
        score = (outcomes / usd if usd else 0, outcomes)
    detail = {"outcomes": outcomes, "usd": money(usd), "net_value": net if req.objective == "net_value" else None,
              "secondary": (sec_num, sec_den) if sec_den else None}
    return score, detail


def options_plan(facts: CaseFacts, policy: Policy, budget: float | None = None) -> Plan:
    budget = facts.request.budget if budget is None else budget
    best, steps, projections = None, [], {}
    for k in range(0, min(policy.max_options, len(policy.options)) + 1):
        for combo in itertools.combinations(policy.options, k):
            result = evaluate_options(facts, policy, list(combo), budget)
            name = " + ".join(o.label for o in combo) or "(nothing)"
            if isinstance(result, str):
                steps.append(f"{name}: rejected, {result}")
                continue
            score, detail = result
            projections[name] = detail
            steps.append(f"{name}: {detail}")
            if combo and (best is None or score > best[0]):
                best = (score, combo)
    if best is None:
        return Plan([], money(budget), steps, [], projections)
    totals: dict[tuple[str, str], float] = {}
    for o in best[1]:
        for leg in o.legs:
            totals[(leg.ad_id, leg.scope_id)] = totals.get((leg.ad_id, leg.scope_id), 0.0) + leg.usd
    allocations = [{"ad_variant_id": a, "scope": {"scope_id": s}, "allocation_usd": money(u)} for (a, s), u in totals.items()]
    spent = sum(totals.values())
    return Plan(allocations, money(budget - spent), steps, [o.label for o in best[1]], projections)


# ---- audit ---------------------------------------------------------------------------

def check_allocations(facts: CaseFacts, allocations: list[dict], policy: Policy | None = None,
                      budget: float | None = None) -> list[str]:
    """Hard-constraint audit of any plan. Returns human-readable problems (empty = valid)."""
    policy = policy or Policy()
    req = facts.request
    budget = req.budget if budget is None else budget
    problems: list[str] = []
    total = 0.0
    used_scope: dict[str, float] = {}
    used_group = [0.0] * len(policy.group_caps)
    seen = set()
    for a in allocations:
        ad_id, sid, usd = a.get("ad_variant_id"), (a.get("scope") or {}).get("scope_id"), a.get("allocation_usd")
        if not isinstance(usd, (int, float)) or usd <= 0:
            problems.append(f"{ad_id}@{sid}: allocation must be a positive number")
            continue
        if (ad_id, sid) in seen:
            problems.append(f"{ad_id}@{sid}: listed twice")
        seen.add((ad_id, sid))
        scope = facts.scope(sid)
        if scope is None:
            problems.append(f"{sid} is not a scope of {req.case_id}")
            continue
        pair = facts.pair(ad_id, sid)
        if pair is None:
            problems.append(f"{ad_id} has no delivery evidence in {sid} by {req.as_of}")
        else:
            block = evidence_block(facts, pair, policy)
            if block and not policy.options:
                problems.append(f"{ad_id}@{sid}: {block}")
            cap = ad_cap(pair, policy)
            if cap is not None and usd > cap + EPS:
                problems.append(f"{ad_id}@{sid}: ${usd} exceeds the ad cap ${cap:g}")
        for i, g in enumerate(policy.group_caps):
            if g.covers(ad_id, sid):
                used_group[i] += usd
        used_scope[sid] = used_scope.get(sid, 0.0) + usd
        total += usd
    for sid, used in used_scope.items():
        cap = (facts.scope(sid) or {}).get("max_spend_usd")
        if cap is not None and used > cap + EPS:
            problems.append(f"{sid}: ${money(used)} exceeds the scope cap ${cap:g}")
    for g, used in zip(policy.group_caps, used_group):
        if used > g.cap_usd + EPS:
            problems.append(f"shared cap on {', '.join(g.ads)}: ${money(used)} exceeds ${g.cap_usd:g}")
    if total > budget + EPS:
        problems.append(f"total ${money(total)} exceeds the budget ${budget:g}")
    return problems
