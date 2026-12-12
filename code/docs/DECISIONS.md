# Decisions

Each entry: what was chosen over what, why, the measurement behind it, and who decided.

On 2026-12-12 the user delegated the three open design decisions to the agent ("go for your
own choice and choose the one which is the best ... just best solution"). Entries marked
**agent choice (delegated)** were made under that delegation.

## D1. Architecture: model-written policy + deterministic planner + gate

Chose a Claude agent with read-only data tools that writes a structured per-case *policy*.
The planner computes allocations and metrics from that policy, and a gate audits the result.
Rejected alternatives: rules only, and a model that writes the whole answer.

- **Why.** The scored questions carry case-specific rules only in prose: shared caps,
  signed unit values, fixed booking blocks, creative requirements in placement approvals.
  Several cases are exact cost-per-outcome ties that only the text can settle. Rules alone
  cannot read these. A model alone gets the arithmetic wrong.
- **Measured.** The plain planner gets 37/37 sample allocations right. On scored cases with
  text rules it is wrong without a policy: case_82 breaks a $110 shared cap, case_54 splits a
  block that must stay whole, case_59 funds nothing, and case_61 and case_236 are ties
  settled by ad ID.
- **Who.** Agent choice (delegated).

## D2. Provider and model: Anthropic `claude-opus-5-5`

- **What.** Adaptive thinking with explicit `effort`, strict tool schemas, and server-side
  refusal fallback (`fallbacks="default"`).
- **Why.** It is the strongest generally available model that can read the media (images,
  video frames). The user said cost and time do not matter.
- **Auth.** Uses the existing Anthropic Console sign-in (`ant auth login`), so no API key
  is stored.
- **Who.** Agent choice (delegated).

## D3. Thin evidence: abstain

When no candidate clears the rules, the budget stays unallocated and the rationale says
why. Rejected the alternative of funding the least-bad option.

- **Why.** The problem statement tells us to respect the secondary limit and use only
  evidence available at the cutoff. Sample case_13 (nothing funded) and case_34 ($0 scope)
  show unallocated plans are expected answers.
- **Who.** Agent choice (delegated).

## D4. Evidence cutoff rules (from the statement and the samples)

- A delivery counts only if `delivery_date <= as_of`.
- An outcome or secondary report counts only if `reported_on <= as_of`, and the latest such
  snapshot wins. A later "signed review replacing the cumulative snapshot" therefore
  replaces the earlier count only once it is visible.
- A report with `settles_on` set and a null count is *pending*.
- An ad-limit row applies only if both `reported_on <= as_of` and `effective_on <= as_of`.
  Among those, the latest `effective_on` wins.
  - **Why.** Rows such as "Next release ... effective 10-11, reported 10-07" are published
    before they take effect.
  - **Measured.** These rules reproduce every sample allocation (37/37) and every sample
    decision-metric value.
- **Who.** Agent default, derived from the data.

## D5. Greedy fill order

Pairs are ranked by outcomes per observed dollar (net value per dollar for `net_value`).
Each pair takes min(ad cap, scope room left, shared-cap room left, budget left). A scope can
take a second ad after the first ad's cap binds.

- **Measured.** Fixes sample case_16, case_26 and case_35, which a one-ad-per-scope
  baseline missed. Score went from 34/37 to 37/37.

## D6. Fixed booking options are solved exactly

Blocks, full-budget reservations and bundles are bought whole or not at all. The planner
tries every allowed combination: it respects conflicts, `max_options`, every cap, and the
secondary limit (per option, or combined when the request says so). It keeps the best by the
objective.

- Projections use exact fractions before rounding down, because floating point puts 28.998
  on the wrong side of a whole number.
- **Measured.** On hand-written policies:
  - case_54: ad_41 block $150 (11 projected against 7);
  - case_59: ad_101 $135 (net 46.65 against 26.00);
  - case_293: both standalone options, 20 orders at a combined uninstall rate of 4/40 = 10%,
    against 17 for the bundle.

## D7. Decision metrics list every pair in an eligible scope

**Measured.** The samples list exactly these pairs, with the same spend, qualifying-outcome,
primary and secondary values the facts layer computes (37/37 cases).

## D8. Evidence refs: deterministic core plus model-cited extras

- **Core.** The case, the eligible scopes, each eligible pair's outcome and secondary
  reports, the ad limits in force, and the deliveries behind funded pairs.
- **Extras.** The model adds the A/B tests, segments, ads and reference deliveries it relied
  on. The gate drops any id that does not exist or was not visible by the cutoff.
- **Measured.** The core alone recovers 600 of 645 gold refs on the samples. The rest are
  extras of those kinds.

## D9. The two policy tools are not strict (agent default, user agreed on 2026-12-12)

Chose non-strict schemas for `try_policy` and `submit_plan` over strict schemas, because strict tools allow at most 16 nullable or union-typed parameters per request, and the policy schema has 28. `view_creative` and `get_records` stay strict.

- `to_policy()` and the gate validate the policy input instead.
- A submission that raises in code three times ends the loop, and that case gets the fallback plan.
- **Measured.** The API rejected the strict version with a 400 (28 > 16). Since the change, 47 sample and held-out cases have run, with no malformed policy reaching the planner.

## D10. Hypotheticals never move money (agent default, user agreed on 2026-12-12)

Chose to fund on today's evidence and to report what-ifs in the rationale, over letting a stress test exclude an ad. What-ifs include "one more failure", "if the pending result cleared" and "if one order were reversed".

- **Measured.** case_28: the model had excluded every ad because a second substitution would break the limit, which left $177 unallocated against a worked plan of $154. With this rule the result matches. The samples stayed at 36/37 allocations: case_28 was fixed, and case_04 became the one wrong case. D11 fixed case_04.

## D11. Exclusions must quote their rule (agent default, user agreed on 2026-12-12)

Chose to make each ad exclusion carry a `quote` that appears word for word in one of these, over trusting the model's paraphrase:

- the request;
- the brief;
- a limit row's reason;
- the ad copy.

The gate rejects an unquoted exclusion, and the prompt says that words naming the booking ("the pickup ad") are not a rule.

- **Measured.** case_04: the model had excluded the cheapest ad as "not a pickup creative", which the gold plan funds. With the gate the samples are 37/37, with no fallback rows.
- The held-out family cases 61 and 236, which need creative-based exclusions, still pass. Their quotes come from the request text.

## D12. Hand-checked cases for the scored families

Scored requests have no answer key, so the expected plans for one case per hard family live in `evaluation/cases.md`. These were worked out from the data and the request.

- **Measured.** 10/10 match. One table entry was wrong (case_59's unallocated amount) and was fixed against the budget, not the agent.

## D13. A submission that still fails the gate is rejected (agent decision under the user's delegation)

The user asked for the best solution and left the design choices to the agent. Chose to reject a submission that still has gate problems after `MAX_GATE_ROUNDS` rounds, and to write the default plan for it, over accepting it with its problems recorded. A row that fails `validate_row` also gets the default plan. The default plan is always valid.

- **Measured.** In the final scored run, no case ended with gate problems and no row failed validation (0 of 500 traces), so the change does not alter `output.csv`.
- A code audit against earlier winning entries flagged the old behaviour as a robustness gap.

## D14. The evaluator reads the trace (agent decision under the user's delegation)

Chose to add a fourth group of checks that reads what the agent did, over checking the written row alone. The checks are these:

- a creative described by a visual detail or a timestamp was opened with `view_creative`;
- every exclusion still quotes its rule, re-checked independently of the gate;
- every test price per arm, or the arms' total, appears as a dollar amount in the case's evidence.

The report also tabulates tool use across cases.

- **Measured.** On the scored run, all 500 cases pass. 20 of 20 priced test proposals are grounded: case_433 takes $14 per arm from a quoted "$28 total" for two arms.

## D15. An operational dashboard export is not a confirmed count (agent decision under the user's delegation)

Chose to ignore outcome snapshots whose measurement definition begins "Operational dashboard export", over taking the latest snapshot by date. The requests say such an export "can help explain demand". It counts raw submissions, including repeat households and pending checks, and only fulfillment-confirmed outcomes count.

- **Found by** a review of twin requests. case_164 and case_323 share their question text. Their metrics showed ad_01 at 27 outcomes and $4.14, from the export, while the rationale used the signed counts: 23 for case_164, and 13 for case_323, from a signed review.
- **Why the checks missed it.** The evaluator's independent recomputation made the same "latest snapshot" assumption. It now also skips operational exports, and before the rerun it flagged both rows as WARN.
- **Scope.** Two of the 2,282 outcome snapshots are operational exports. The change alters the case file of exactly these two requests (checked over all 537). Both were rerun through the agent. Allocations did not change; the ad_01 metrics are now 23 and $4.86, and 13 and $8.60. The run is now 500 PASS, and the samples still score 1.000 on allocations and metrics.

## D16. A second full run measures stability; no row is swapped in from it (agent decision under the user's delegation)

Chose to keep `output.csv` exactly as the submitted run wrote it, over rerunning or swapping in the rows where a second run answered differently. Picking among stochastic answers row by row would be patching the file by another route.

- **Measured.** An independent `--fresh` run of all 500 scored requests agrees with `output.csv` on allocations, unallocated budget and metrics for 500 of 500 rows. Comparisons or creative recommendations differ on 6 rows (README, Nondeterminism).
- **Not changed: the "where could we repeat it" family.** 32 scored requests, none in the sample. The closest sample, case_32, proposes a follow-up test only because its question says "specify a follow-up". The statement asks for one "when more evidence would change the decision". Both runs give the analyzed test alone on most of the 32. A prompt rule and a full rerun could make this uniform; it was left as a known instability rather than tuned without an answer key.
- **Not changed: evidence refs.** The worked plans cite deliveries for 17 of 211 unfunded ad-scope pairs. No property tested (rank, block reason, being named in the rationale, beating the funded ad) separates those 17, so `core_refs` still cites the deliveries of funded pairs only.
- **Packaging.** `code/.cache/` (570 decoded frames from an earlier layout) was deleted; the media cache lives at the repository root, and the zip command excludes `.cache/`.
