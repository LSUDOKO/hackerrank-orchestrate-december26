# Decisions

Each entry: what was chosen over what, why, the measurement behind it, and who decided.

On 2026-12-12 the user delegated the three open design decisions to the agent ("go for your
own choice and choose the one which is the best ... just best solution"). Entries marked
**agent choice (delegated)** were made under that delegation.

## Cross-cutting principles (written 2026-12-13 at the user's request)

These two principles run through D1 to D19. The entries below keep their original wording, measurements and attribution; this section states the principles and shows where each decision applies them.

**P1. Numbers and the cutoff are computed in code, never by the model.** Spend, qualifying outcomes, primary and secondary rates, the secondary limit check and the `as_of` filter all live in `facts.py`, `evidence.py` and `planner.py`. The model reads prose and writes a policy (exclusions with quotes, caps, unit values, booking options); it never writes a rate, a total or a date comparison that reaches the output.
- *Rejected:* letting the model compute ratios and filter dates in context.
- *Failure mode it prevents:* arithmetic drift on long tables, rounding a rate across the limit, counting a report published after the cutoff, or reading a later "signed review" before it is visible. Each of these silently changes which ad passes the limit.
- *Cost of the choice:* a rule the code does not model (a new cutoff convention, an unusual unit) is applied wrong for every row until the code changes; the model cannot patch it in context. The gate (D13) and the evaluator (D14) are where such gaps surface.
- *Measured:* the cutoff rules reproduce 37/37 sample allocations and every sample decision-metric value (D4, D7); sample metrics score 1.000.

**P2. The secondary limit and eligibility are hard gates; money with no passing home stays unallocated.** A pair is a candidate only if its scope is eligible and its visible secondary rate passes the limit (`passes()`, with `RATE_EPS` so a rate exactly at the limit passes). The planner fills only those pairs; whatever budget is left is `unallocated_budget_usd`.
- *Rejected:* spending part of the budget on the least-bad or borderline ad.
- *Failure mode it prevents:* a plan that breaks the client's stated limit, which the statement scores as a decision failure ("respect eligibility, budget, and the secondary metric limit"), and funding on a projection the data does not support.
- *Cost of the choice:* when the limit is close and the evidence thin, the client gets an unspent budget rather than a small test spend. The rationale says what would change the plan, and a proposed test (not an allocation) carries the borderline idea.
- *Measured:* the samples expect unallocated money in 26 of 37 rows and no allocation in 2 (case_13, case_34); the submitted output has unallocated money in 149 of 500 rows and no allocation in 4.

**Where each decision stands**

| Decision | Relation to P1 / P2 |
|---|---|
| D1 | The architecture that enforces both: the model writes a policy, code computes and gates. |
| D2 | Model choice; neutral to P1/P2. The model is used for reading prose and media, not arithmetic. |
| D3 | P2 directly: no passing candidate means the budget stays unallocated. |
| D4 | P1 directly: the cutoff rules, in code. |
| D5 | P1: the fill order and every cap are computed, not judged. |
| D6 | P1 and P2: booking options are solved exactly with fractions, and each option must pass the limit. |
| D7 | P1: the decision metrics come from the facts layer. |
| D8 | P1: the core evidence refs are computed; model-cited extras are kept only if they exist and were visible by the cutoff. |
| D9 | Supports P1: because the schemas are not strict, code (`to_policy()` and the gate) validates every policy input. |
| D10 | P2: a hypothetical never moves money; only today's visible evidence does. |
| D11 | Limits model judgment: an exclusion counts only with a word-for-word quote. |
| D12 | Verification of P1/P2 on scored families with no answer key. |
| D13 | Enforcement: a plan that still fails the gate is replaced by the always-valid default plan. |
| D14 | Verification: the evaluator rechecks the gate's rules from the trace. |
| D15 | P1: an operational export is not counted as a confirmed outcome. |
| D16 | Process rule; no row is chosen by hand between stochastic runs. |
| D17 | P1: benchmark comparability and the target rate are computed in code. |
| D18 | Robustness of the code paths behind P1/P2; no row changed. |
| D19 | Text fields only; allocations and metrics unchanged (P1/P2 untouched). |
| D20 | P1: output-format rules enforced by the code that writes the row, and resumed rows rebuilt by that code. |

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
- **Not changed: the "where could we repeat it" family.** 30 scored requests (first counted as 32; superseded by D19), none in the sample. The closest sample, case_32, proposes a follow-up test only because its question says "specify a follow-up". The statement asks for one "when more evidence would change the decision". Both runs give the analyzed test alone on most of the 32. A prompt rule and a full rerun could make this uniform; it was left as a known instability rather than tuned without an answer key.
- **Not changed: evidence refs.** The worked plans cite deliveries for 17 of 211 unfunded ad-scope pairs. No property tested (rank, block reason, being named in the rationale, beating the funded ad) separates those 17, so `core_refs` still cites the deliveries of funded pairs only.
- **Packaging.** `code/.cache/` (570 decoded frames from an earlier layout) was deleted; the media cache lives at the repository root, and the zip command excludes `.cache/`.

## D17. A peer extract can set an engagement target when it measures the same thing (agent decision under the user's delegation)

Chose to compute, in code, whether a reference extract named in the question is comparable with the client's own delivery, and to show that fact in the case file, over leaving the judgment to the prompt. The statement says peer performance is a benchmark "only when the goal, audience, and measurement window are comparable". The prompt said a peer creative is "a source of ideas only" and that clicks are not qualifying outcomes. The model read that as "never a benchmark".

- **Found by** reading all 19 scored "Can we use <peer> to set an engagement target for the next creative test? Use delivery_X as the reference extract" requests against the raw tables. The data is built as a contrast. In 9 of them the extract's funnel report has the same event (`outbound_click`), the same definition text and the same reporting window as a report on the client's own delivery, and its scope has the same nine audience and placement attributes as an eligible case scope. In the other 10, the extract counts "all counted interactions, including clicks and reactions" over a different window, or its scope differs. `output.csv` said "do not use" in all 19.
- **Rule (`context.py: _benchmark_fit`).** For every delivery the question names that lies outside the request's own case scopes, the case file now says either "comparable for engagement", with both rates (count over impressions, e.g. 4.50% against the client's 2.95%), or "not comparable" with the reason. When the extract has no report of the request's success event, it also says the extract is no benchmark for the outcome or for spend.
- **Scope.** 57 scored requests name a delivery. In 17 it lies outside the case scopes, and the rule changes the case file of exactly those 17 (checked by diffing all 537 case files). The other 40 name a delivery in one of their own ineligible case scopes, which the case file already lists, so the rule does not run for them. They already answered no, and correctly: 38 "a past campaign report looks stronger" requests whose extract has no qualifying outcome (independent auditors confirmed case_46, case_57 and case_287), and the two engagement-target requests whose extract differs in channel (case_190) or reporting window (case_193). No sample request names a delivery.
- **Rerun.** Those 17 requests were rerun through the agent, after backing up `output.csv` and their traces outside `code/`. Allocations, unallocated budget and metrics are unchanged on all 17. The 9 comparable ones now answer "use it only for an outbound-click target" with the target rate, and 8 of them also give the client's current rate (case_106 gives the target alone); the 8 others still answer no, for the stated reason. The run is 500 PASS; the samples still score 1.000 on allocations, unallocated and metrics.

## D18. Robustness fixes found by a code review (agent decision under the user's delegation)

A rubric review of the code found gaps that no submitted row had hit. Each was checked against all 537 traces before and after the fix; the offline output and every other case file are byte-identical.

- A request whose model call still fails after every retry now gets the default plan's row instead of no row (`main.py`). No trace is saved, so a resumed run retries it.
- An accepted plan that cannot be built into a row (a malformed written part) falls back to the default plan instead of raising (`agent.py: run_case`).
- An analyzed test is visible only when all its arms are reported by the cutoff (`max`, not `min`, in the gate and in `evidence.py`).
- The gate now also checks scope exclusions against the case text, refuses a cap override above the ad limit in force, and refuses a booking option with only half of a stated secondary rate. The one scope exclusion in any trace (sample case_04) still passes.
- `get_records` says when it returns only the first 40 IDs. A pair with no recorded spend is blocked instead of dividing by zero.
- Unused `budget` parameters were removed, `EXTRA_ATTEMPTS` was renamed `MAX_ATTEMPTS`, and the SDK types replaced `object` in `llm.py`.

## D19. "Where could we repeat it" gets a follow-up test (agent recommendation, accepted by the user)

The agent recommended giving all 30 "What can we claim and where could we repeat it?" requests a proposed follow-up test, over keeping the completed test alone; the user accepted that recommendation. This replaces the "not changed" note in D16 for this family only.

- **Evidence offered before the choice.** No sample request has this wording, so no answer key covers it. In the samples, a creative recommendation appears exactly when a test is proposed (37 of 37 rows), and both samples with a completed test also propose one, but both were asked to explicitly (case_01 "propose a single opening-shot test", case_32 "specify a follow-up"). Before the fix, 28 of the 30 rows gave the analyzed test alone, and an independent run differed on 4 of them.
- **Rule (`context.py: _follow_up_section`).** When the question asks where the edit could be repeated and a completed test is visible by the cutoff, the case file asks for one proposed comparison and one creative recommendation. If the completed test changed one element, the follow-up repeats that edit on the comparable ad in the case scope where it is untested. If it changed several, the follow-up changes only one of them, so the credit can be isolated. A proposed test moves no money.
- **Scope.** The rule changes the case file of exactly these 30 of 537 requests, and no sample. Their traces and `output.csv` were backed up outside `code/` and the 30 rerun. Seven hit API errors on the first pass and got the default plan's row (D18); a resumed run completed them.
- **Result.** All 30 rows carry the analyzed test, one proposed test and one creative recommendation, with allocations, unallocated budget and metrics unchanged. For example, case_41 repeats the added opening line on ad_23 in the West Midlands, and case_80, whose test changed the opening line and the CTA together, tests the opening line alone. The evaluator now warns when such a row has no proposed test, and when any proposed test lacks exactly one creative recommendation. Results: 500 PASS; samples unchanged at 1.000.
- **Checked after the rerun.** In 15 of the 30 rows the follow-up targets an ad in a scope that is not eligible; every one of those decision rules makes the test conditional ("run only once scope_141 is made eligible"). The other 15 test the funded ad inside its eligible scope. None of the 30 requests gives test prices or a deadline, so no cost or deadline fields are required.
- **Stability, measured.** A second, independent run of the 30 (in a clean-room copy, outside the submitted traces; 62 calls, $2.32, not in the usage report) gave the same result on all 30: the shape (analyzed test, one proposed test, one creative recommendation), the decision fields, the ad the creative recommendation targets, and the element the follow-up changes all agree. Before D19, two runs differed on 4 of these rows. Wording still differs from run to run.
- **case_303 left as it is.** Its rationale already names the cards to keep ("keep the whole gallery: open on the card showing several case colors"). It proposes no test, and in the samples a creative recommendation appears only with a proposed test. Two scored rows break that pattern (case_103 and case_513 give a creative recommendation with no proposed test); they are known exceptions and were not rerun. Rerunning that single row would mean picking among stochastic answers (D16).

## D20. Output-format rules enforced where the row is built (agent decision under the user's delegation, at the user's request)

On 2026-12-13 the user asked for an audit of the CSV writer and the tools against `problem_statement.md` and `dataset/output_json.md`, with the rules enforced in code and never by editing `output.csv`.

- **Already enforced, unchanged.** Column order (`answer.py: COLUMNS`), UTF-8, LF line endings (`write_csv`, `lineterminator="\n"`) and compact one-line JSON arrays (`dumps`, separators `,` and `:`): measured 0 CR bytes, 0 non-compact cells and 0 cells with a line break. Pending and unavailable metrics already carried `null`, a zero denominator already gave `unavailable` (`facts.py: _pool_secondary`), and analyzed comparisons were already gated to recorded comparison and arm IDs.
- **Gap 1: `fits_deadline` without a stated deadline.** The statement says to include it "only when the request gives a deadline for the test result". In case_121, 153, 414 and 490 the question asks about "any stated review date" and names none; the model used the request's `decision_deadline`. Every sample request has a `decision_deadline` and no sample row carries `fits_deadline`. `finish_comparisons` now keeps the result dates and `fits_deadline` only when the question names the date (`agent.py: states_date`). The 6 rows whose question names the date (case_50, 88, 138, 426, 433, 459) keep it, and no question naming a result date lacks it.
- **Gap 2: a creative recommendation's source not cited.** In case_127, 268, 376, 536 and 612 the recommendation's `source_id` was visible but missing from `evidence_refs_json`, because the model left it out of its extra citations. `build_row` now cites every recommendation's source record, with its `reference` as the detail. On the samples this adds `ad_85` to case_33, a gold citation.
- **Guards with no current violation.** `validate_row` now checks the metric statuses (allowed value; `null` when pending or unavailable; a number when confirmed; `meets_limit` null exactly when the value is), and the gate rejects a creative recommendation whose ad does not exist, so a new idea takes a `null` ad ID. Neither changes a row today.
- **Resumed rows are rebuilt.** A resumed case used to copy the row saved in its trace, so a fix to the row builder never reached `output.csv`. `main.py: resume` now rebuilds each row from the saved accepted submission with the current code (`agent.py: replay_case`), with no model call and no new gate round; a fallback case stays one.
- **Measured.** All 500 scored and 37 sample rows were rebuilt and compared cell by cell with the files before the change: only the 4 `comparisons_json` and 5 `evidence_refs_json` cells above changed (and case_33 on the samples). Allocations, unallocated budget and metrics are identical on every row, so the rows saved before D18 carried no drift from the current code. Evaluator: 500 PASS; samples 37 PASS with allocations, unallocated and metrics 1.000, evidence precision 0.966 and recall 0.965 (0.965 and 0.961 before); hand-checked cases 10 match. The evaluator now fails a `fits_deadline` with no stated date, an uncited creative source, an unknown creative ad and a metric status violation.
- **Tried and reverted: citing video segments under a timestamp range.** 28 scored recommendations give a timestamp range with no `video-segment` record cited; all 28 cite their source ad. A code rule citing the case-scope segments of that ad that overlap the range changed only one scored row (case_614), because the other ads have no segment rows in their case scopes. On the samples it added `video-segment_471` to case_01, which the worked answer does not cite: the model's range there (00:03–00:05) is wider than the segment the answer uses (00:03–00:04). Precision would drop, so the rule was not kept.
- **Replay limits.** `replay_case` reruns the planner, the row builder and `validate_row`, not the gate. A replayed row that failed `validate_row` would become the default plan's row, so the cell-by-cell diff is rerun after any change to the row builder; today it is 0 such rows.
- **Not done.** No `partial_window` or `projected` status is generated: no report in the dataset has a count before its `settles_on`, and no sample uses either. Both are accepted by the checks.

## D21. Safety and edge-case check before submission (agent decision under the user's delegation, at the user's request)

On 2026-12-13 the user asked for a final check of zero-denominator metrics, missing or unreadable media, `as_of` cutoff isolation, the reports and the packaging.

- **Zero denominators, measured.** No secondary report in the dataset has a zero denominator, so the case was tested directly: `facts._pool_secondary` gives `unavailable` for a zero denominator (alone or pooled), `confirmed` 0 for a real zero over a non-zero denominator, and `pending` for an unsettled report.
- **Cutoff isolation, measured.** All 5,273 cited IDs in `output.csv` were published on or before their request's `as_of` (500 of them are the request's own `case_id`). Then 10,515 copies of every dated record (deliveries, outcome and secondary reports, limits, tests, segments) were added with a 2099 date and inflated counts, and all 500 rows were rebuilt from the saved submissions: 0 rows changed. Positive controls show the clones do join: clones dated one day after their original change 470 rows (outcome reports) and 500 rows (secondary reports); same-date limit clones change 248 rows; clones of deliveries dated 2000 change all 500. A/B tests and video segments never enter the decision fields; they reach a row only as citations, which the gate and `build_row` drop when published after the cutoff. The model can still see a post-cutoff row through `get_records`, tagged "AFTER CUTOFF: do not use"; what it cannot do is get one into a row.
- **Bug found and fixed: carousel media.** Six ads (ad_33, 36, 103, 104, 106 and 153) list several image files, one per line, in `media_path`. `store.media_file` joined the whole field as one path, which never exists, so `view_creative` told the model "This ad has no media: it is text only." `store.media_files` now splits the field, and `view_creative` shows every card labelled "Card i of n". A missing file, or one ffmpeg cannot read, is now reported as such instead of raising or being called text only. A path that leaves the dataset folder is still dropped. Tested on ad_36 (8 cards) and on a temporary dataset with a missing image, a corrupt video and a `../` path.
- **Effect on the submitted rows.** Four scored cases opened a carousel ad and got the wrong "text only" answer: case_188, 303, 374 and 598. Every card or image detail in their rows was traced to text the model did receive, by rebuilding each case file with `context.case_file`: case_303's "open on the card showing several case colors and keep the dark-red in-hand card later" quotes the swipe-placement limit note (ad-limit_668); the "8-card gallery" count comes from the eight file names the case file lists for ad_33; case_188's one-image rule, dark-red case and camera cutout quote its limit note; case_374 and case_598 cite ad_33's copy line. So no row states a detail the model could only have seen. The evaluator's trace check could not have caught this (it checks that `view_creative` was called, not what it returned). Resolved by the user's decision: the four were rerun. Rationale, as the user gave it: no stale rows from a broken tool response may stay in the file; `output.csv` must stay strictly reproducible with `code/`, matching the D17 and D19 invariant (every case whose model input changed is rerun); and scored cases should not miss visual evidence across the 8 carousel cards.
- **Evaluator report.** `evaluation.md` already gave one verdict per scored case; it now also gives one per check group (Evidence, Reasoning, Decision, Trace). 500 PASS in every group; samples 37 PASS.
- **Packaging.** No `.env`, virtualenv, dataset file or key-shaped string is tracked under `code/`, in `log.txt` or in `code.zip`; `.env.example` holds names only.
- **Rerun result.** Traces and `output.csv` were backed up outside `code/`, the four traces removed and `main.py` resumed: 4 agent rows, 12 calls, $0.59 (now in the usage report: 1,194 calls, $32.25). Each run opened ad_33 and saw all eight cards. No other row changed. Allocations, unallocated budget and metrics are unchanged on all four. The written fields now use the cards: case_374 and case_598 previously described ad_33 as "text-only" and tested its copy; both now test card 1 ("Stack Leatherette / A Finer Way To Stack" over a fan of colour cases) against a compatibility-first opening card. case_303 names the cards to keep (card 1, the colour fan, as the opener; card 3, the dark-red in-hand shot, later). case_188 describes ad_34's single image (square camera cutout, three lenses) and tests its crop instead of its background; case_598 adds ad_34 to its evidence. Checks: 500 rows, 0 schema or reconciliation failures; evaluator 500 PASS in every group, samples 37 PASS; the clean-room run from `code.zip` reproduces `output.csv` byte for byte.
