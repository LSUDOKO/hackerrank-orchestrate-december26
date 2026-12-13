# Evaluation

37 cases: 37 PASS, 0 WARN, 0 FAIL. Rows written by the agent: 37; by the deterministic fallback: 0.

Each case is checked in four groups. **Evidence**: the request and every eligible scope are cited, and no citation is unknown or published after the cutoff. **Reasoning**: each metric's spend and outcomes are recomputed from the raw tables; creative references are a copy line, a timestamp or an image detail with a source record; analyzed tests exist; proposed tests vary one element, have a decision rule, and their cost and fit fields agree with the unallocated budget. **Decision**: the allocations pass the planner's audit (eligibility, confirmed outcomes, secondary limit, ad, scope and shared caps, budget), add up with the unallocated amount, and differ from the default rules only when the policy records why. **Trace**: every creative described by a visual detail or timestamp was opened with `view_creative`, every exclusion still quotes its rule from the request, brief, limit reasons or ad copy, and every test price per arm (or the arms' total) is stated as a dollar amount in the case's evidence.

PASS means no finding, WARN means only warnings, FAIL means at least one hard error.

## How the agent worked

Read from the saved traces. A gate rejection is a `submit_plan` the code sent back with problems.

| Measure | Value |
|---|---|
| Model turns per case (mean) | 2.16 |
| Cases that called `view_creative` | 11 (30%), 17 calls |
| Cases that called `get_records` | 7 (19%), 7 calls |
| Cases that called `try_policy` | 31 (84%), 31 calls |
| Cases that called `submit_plan` | 37 (100%), 38 calls |
| Cases with at least one gate rejection, then fixed | 1 |
| Tool errors returned to the model | 0 |

## Against the worked sample plans

| Column check | Score |
|---|---|
| allocations | 1.000 |
| comparison_kinds | 1.000 |
| comparisons_present | 1.000 |
| creative_present | 1.000 |
| evidence_precision | 0.966 |
| evidence_recall | 0.965 |
| metrics | 1.000 |
| unallocated | 1.000 |

## Verdicts

One overall verdict per case, then the verdict of each check group.

| case_id | Verdict | Evidence | Reasoning | Decision | Trace | Findings |
|---|---|---|---|---|---|---|
| case_01 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_02 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_03 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_04 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_05 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_06 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_07 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_08 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_09 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_10 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_11 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_12 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_13 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_14 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_15 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_16 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_17 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_18 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_19 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_20 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_21 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_22 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_23 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_24 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_25 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_26 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_27 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_28 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_29 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_30 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_31 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_32 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_33 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_34 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_35 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_636 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
| case_637 | PASS | PASS | PASS | PASS | PASS | allocations match from the worked plan. none |
