# Problem statement to code

Each requirement in `problem_statement.md`, where it is implemented, and how it is checked.

| Requirement | Implemented in | Checked by |
|---|---|---|
| Retrieve the client's brief | `context.py: _request_section` (brief by `campaign_id`) | `checks.py: evidence_checks` (request and scopes cited) |
| Query performance from the correct scope | `facts.py: build_case_facts` (case scopes, then deliveries by `scope_id`, joined to ads by `ad_id`) | `checks.py: raw_pair_totals`, which recomputes spend and outcomes straight from the tables |
| Evidence available at `as_of` only | `facts.py: _latest`, `applicable_limit`; `context.py: _when` marks `[AFTER CUTOFF]`; `tools.py: get_records` adds a do-not-use note | `agent.py: gate`, `evidence.py: SourceIndex.visible`; `evidence_checks` fails any later citation |
| Inspect text, image or video | `tools.py: view_creative`, `media.py: creative_blocks` (images at 768 px, video frames labelled with their timestamp) | `checks.py: trace_checks`: a visual claim needs a `view_creative` call for that ad |
| Cite the exact timestamp, image detail or copy line | `prompts/system.md` (creative rules) | `checks.py: _grounded_reference` |
| Fund by the client's objective (cost per outcome, net value, outcomes per dollar) | `planner.py: primary_value`, `efficiency`, `rank_key`, `greedy_plan` | `planner.py: check_allocations`, run again in `decision_checks` |
| Eligibility, confirmed outcomes, secondary limit | `planner.py: evidence_block`, `block_reason`; `facts.py: Request.passes` | `check_allocations` |
| Budget, scope caps, ad limits, shared caps | `planner.py: Room`, `ad_cap`, `GroupCap` | `check_allocations`; `decision_checks` (allocations + unallocated = budget) |
| Fixed-price bookings | `planner.py: options_plan`, `evaluate_options`, `projected_outcomes` | `check_allocations` |
| Completed A/B comparison: both arms, what changed, credit only what is isolated | `prompts/system.md` (comparison rules); `agent.py: gate` (comparison exists, reported by cutoff, real arm IDs) | `reasoning_checks` (analyzed test exists) |
| Proposed test: arms, held fixed, decision rule | `tools.py` schema for `submit_plan`; `agent.py: finish_comparisons` | `reasoning_checks` (one varied element, decision rule present) |
| Test cost of both arms plus fees, against the budget left after the rollout | `agent.py: finish_comparisons` (`estimated_cost_usd`, `available_for_test_usd`, `fits_budget`) | `reasoning_checks` (fields agree); `trace_checks` (price stated in evidence) |
| Result date including delivery and reporting time | `finish_comparisons` (`fits_deadline` from `result_ready_by` and `result_needed_by`, kept only when the question names the date: `states_date`, D20) | `reasoning_checks` fails a `fits_deadline` with no stated date |
| Metric statuses; `null` for pending or unavailable, `0` only when measured | `facts.py: _pool_outcomes`, `_pool_secondary`; `evidence.py: metric_entry` | `answer.py: validate_row` (`metric_status_problems`, D20); `reasoning_checks` |
| Cite a creative recommendation's source; `null` ad ID for a new idea | `answer.py: build_row` cites each recommendation's `source_id`; `agent.py: gate` rejects an unknown ad (D20) | `evidence_checks`, `reasoning_checks` |
| `unallocated_budget_usd` from the rollout alone | `planner.py: Plan.unallocated` | `decision_checks` |
| Count each outcome once, after fulfillment confirms it | `facts.py: _confirms_outcomes` drops operational dashboard exports; `_latest` takes the newest signed snapshot by the cutoff | `raw_pair_totals` applies the same rule independently (D15) |
| Include the window's bounds when the request depends on which portion played | `prompts/system.md`; `view_creative` labels frames with their timestamps | `reasoning_checks`: 11 of 11 such requests give bounds |
| Follow-up test where the question asks where to repeat an edit | `context.py: _follow_up_section` (D19) | `evaluation/checks.py: reasoning_checks` warns when none is proposed |
| Peer ads as ideas; a benchmark only when comparable | `prompts/system.md` (peer rules); `context.py: _related_section` lists the campaign's peer ads; `context.py: _benchmark_fit` states whether a named extract matches the client's event, definition, window and scope (D17) | Comparability is computed in code; `evaluation/checks.py: trace_checks` warns when a comparable extract's target rate is missing from the rationale |
| Language comparison checks copy language and audience language | `context.py: _scope_line` shows the audience `language`; the ad copy is in the case file | Not checked mechanically; case_388 and case_642 read correctly by eye |
| Every `_json` cell is an array, `[]` when empty | `answer.py: build_row`, `validate_row` | `validate_row` failure gives the default-rules row (D13) |
| `evaluation.md`: one verdict per scored case | `evaluation/main.py: evaluate`, `evaluation_markdown` | 500 rows, 500 verdicts |
| `usage_report.md` from the final full run | `llm.py: Ledger`; `main.py: append_usage`; `evaluation/main.py: usage_markdown` | Rebuilt byte-identical in a clean extract of `code.zip` |
| No keys in submission files | `llm.py` reads credentials from the environment only; `.env.example` is blank | Secret scan before packaging |

## One case end to end: case_82

The request is: fund next week's $125 between two physiotherapy ads, with a shared cap that changed.

1. **Case file.** The file lists two eligible pairs:
   - ad_135 in scope_1381: $407.45 spend, 80 confirmed reviews, failure rate 9.09%;
   - ad_136 in scope_1382: $407.45 spend, 50 confirmed reviews, failure rate 10.47%.

   The limit is 12%. It also lists three cap rows:
   - a $133 shared cap from 2026-09-29;
   - a $110 shared cap published 2026-10-05;
   - a $125 ad_135 limit effective 2026-10-10, after the cutoff, so tagged *not yet effective*.
2. **Agent.** One turn, four tool calls:
   - `try_policy` with a shared cap of $110 over both ads;
   - `view_creative` on ad_136 and on ad_135;
   - `submit_plan` with the same policy.

   The policy's reason quotes the request: the $110 cap replaces the $133 one.
3. **Planner.** ad_135 ranks first at $5.09 per review and gets $72, its signed ad cap. ad_136, at $8.15, gets the $38 left under the $110 shared cap, and $15 stays unallocated.
4. **Gate.** No problems on the first submission.
5. **Row.** The allocations are `ad_135@scope_1381 = 72` and `ad_136@scope_1382 = 38`, with $15 unallocated. The two metric entries both meet the limit. `evaluation/cases.md` expects exactly this, and the evaluator gives PASS.

## Known weaknesses and the next fix for each

1. **The case file pre-loads most of the evidence.** `get_records` ran in only 83 of 500 cases (17%), so the retrieval tool rarely matters. Next: a search tool filtered by scope, ad, date and report type, with a slimmer first message. Measure tokens and sample accuracy before and after.
2. **There is no answer key for the scored set.** Correctness there rests on three things:
   - the code-computed numbers;
   - the evaluator's invariants;
   - 10 hand-checked cases.

   The written fields (creative recommendations, findings, rationale) are only checked for structure and grounding, not for quality. Next: a second model as a judge, with a rubric, on a sample of rows.
3. **One model run per case.** The policy, which decides the money, comes from one sample. Next: run the policy step twice and send disagreements to a third run or to review.
4. **The ready-by date of a test is model-computed.** `result_ready_by` comes from the model reading the start date and the reporting days. Code does not re-derive it. Next: parse the start date and the window from the limit row and compute it.

## Signals to watch without labels

These are the values in the final run.

| Signal | Value | What a change would mean |
|---|---|---|
| Rows from the fallback | 0 / 500 | The model or the gate is failing |
| Cases with a gate rejection | 21 (4.2%) | The prompt or the input data has drifted |
| Tool errors | 11 | Schema or input-shape problems |
| Plans that differ from the default rules | 71 (14%) | Read more or fewer rules from the text |
| Cases with an exclusion / booking options / a shared cap | 63 / 23 / 18 | Same |
| Cases with money left unallocated / with nothing funded | 149 / 4 | A rise means over-caution, a drop means over-spending |
| Cost per request | $0.055 | Context growth, or more turns |
| Refusals, refusal fallbacks | 0, 0 | Safety-classifier drift |
