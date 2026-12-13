# Campaign budget agent

For each marketing request, the agent decides where the remaining budget goes, what completed tests show, and which creative change or test to recommend. It writes one row of `output.csv` per request.

## How it works

The model reads; code computes.

```
request ─▶ case file (context.py) ─▶ Claude agent loop (agent.py)
                                        │  view_creative · get_records · try_policy
                                        ▼
                                   submit_plan(policy, written parts)
                                        │
                     planner.py builds allocations from the policy
                                        │
                     gate: IDs, cutoff, caps, quotes, tests ──▶ problems back to the model (≤ 2 rounds)
                                        │                         still failing ──▶ default-rules plan
                     validate_row ── fails ──▶ default-rules plan
                                        │
                     answer.py: metrics, evidence, test cost fields ─▶ output row
```

1. **Case file** (`campaign_agent/context.py`). The agent reads the following, rendered as text:
   - the request and the campaign brief;
   - every case scope, with its deliveries and their outcome, secondary, A/B and video-segment reports;
   - every ad-limit row, tagged *in force*, *superseded* or *not yet effective*;
   - the ads;
   - any record the question names;
   - the peer ads.

   Records published after the request's `as_of` are listed but marked `[AFTER CUTOFF]`. The file ends with the per-pair facts and the plan that the default rules produce.
2. **Agent loop** (`campaign_agent/agent.py`, `llm.py`, `tools.py`). Claude Opus 5.5 runs with adaptive thinking, effort `high`, streaming and prompt caching. It has three read-only tools and `submit_plan`, which ends the case through the gate:

   | Tool | What it does |
   |---|---|
   | `view_creative` | Shows an image, every card of a carousel, or video frames at chosen seconds, each labelled with its timestamp (`media.py`, ffmpeg). A missing or unreadable file is reported as such, so the model judges that part from the copy only (D21). |
   | `get_records` | Returns raw rows by ID. |
   | `try_policy` | Shows the plan a policy produces. |
   | `submit_plan` | Submits the answer. |

   The model never writes an allocation. It writes a **policy**:
   - exclusions, each quoting the rule word for word;
   - shared caps;
   - per-ad unit values for net value;
   - cap overrides;
   - minimum outcomes;
   - whole booking options with their conflicts.

   It also writes the creative recommendations, the comparisons, extra citations and the rationale.
3. **Planner** (`campaign_agent/planner.py`, `facts.py`). Code turns the policy into allocations.
   - **Ranking.** It ranks fundable pairs by the objective: cost per outcome, net value per dollar, or outcomes per dollar.
   - **Greedy fill.** It funds the best pair first, up to the smallest of its ad cap in force, its scope room, its shared-cap room and the budget left. It then continues down the ranking.
   - **Booking options.** Whole options are solved exactly, over every allowed combination.
   - **Fundable.** A pair needs a confirmed qualifying outcome and a settled secondary rate that meets the limit, both visible by the cutoff.
4. **Gate** (`agent.py: gate`). It re-checks the submission:
   - unknown IDs;
   - exclusions (of an ad or a whole scope) whose quote is not in the request, brief, limit reasons or ad copy;
   - cap overrides above the ad limit in force, and booking options with half a stated secondary;
   - analyzed tests that do not exist or were reported after the cutoff;
   - citations after the cutoff;
   - net value with no value per outcome;
   - an exact tie split by the default rules with no exclusion to settle it.

   Problems go back to the model, at most twice. A submission that still fails after that is rejected (D13). The row then comes from the default rules, which are always valid. The same happens when the model never submits, when `submit_plan` raises in code three times, when the accepted plan cannot be built into a row or fails `validate_row`, and when the API call itself still fails after every retry. In that last case no trace is saved, so the next resumed run tries the request again. Every request gets a valid row.
5. **Answer** (`campaign_agent/answer.py`, `evidence.py`). Code writes:
   - `allocations_json` and `unallocated_budget_usd` (rollout allocations only);
   - `decision_metrics_json`, covering every ad in every eligible scope;
   - the core of `evidence_refs_json`: the request, eligible scopes, outcome and secondary reports, limits in force and funded deliveries, plus the model's extra citations after a visibility check;
   - the test cost fields.

## How the agent uses comparisons

- **Analyzed.** When the request relies on a finished A/B test, the agent reads its rows: the assignment method, what changed, and what was held fixed. It reports:
  - each arm's primary result and secondary rate;
  - which arm meets the limit;
  - what is still pending;
  - whether the test isolates one change. If two elements changed at once, the lift is not credited to either.

  Only tests reported by the cutoff are allowed.
- **Proposed.** When the request asks for a follow-up test or a creative edit, the agent proposes a test with:
  - arms that vary one element;
  - what is held fixed;
  - a decision rule that names the primary result that would trigger a switch, and the secondary limit that must still hold.

  When the request prices the arms or gives a date, code fills in the rest. `estimated_cost_usd` is arms × price per arm plus fees. `available_for_test_usd` is the budget left after the rollout allocations. `fits_budget` is set from those two. `fits_deadline` is set from the date the result would settle and the date it is needed by, and only when the request names that date (D20).
- **Not used for money.** Comparisons explain and plan; they never move rollout money. What-if questions ("if one more return", "if the pending result cleared") are answered in the rationale. The allocation stays on today's evidence.

## Setup

Python 3.11 or later and `ffmpeg` (used for video frames).

```bash
cd code
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
ant auth login        # or: export ANTHROPIC_API_KEY=...   (see .env.example)
```

## Run

```bash
python main.py                 # all 500 scored requests -> ../output.csv, traces in traces/scored/
python main.py --sample        # the 37 sample requests  -> runs/sample_output.csv
python main.py --offline       # no model: default rules only (valid output, lower quality)
python main.py --cases case_82 case_293 --run try --out runs/try.csv
```

- **Resuming.** A run resumes from `traces/<run>/`: each finished case's row is rebuilt from its saved accepted submission with the current planner and row builder, with no model call and no new gate round (D20). Pass `--fresh` to start over; this also resets the usage ledger, so the usage report covers one run.
- **Parallelism.** `--workers` (default 6) sets how many requests run in parallel.

## Evaluate

```bash
python -m evaluation.main            # scored run: evaluation/evaluation.md and evaluation/usage_report.md
python -m evaluation.main --sample   # sample run, also scored column by column against the worked plans
python -m evaluation.main --cases    # hand-checked scored cases in evaluation/cases.md
```

The evaluator (`evaluation/checks.py`) gives one verdict per case: PASS, WARN or FAIL, plus one verdict for each of the four check groups (columns in `evaluation/evaluation.md`). It checks four things.

- **Evidence.**
  - The request and every eligible scope are cited.
  - No citation is unknown or published after the cutoff.
- **Reasoning.**
  - Every metric's spend and outcomes are recomputed from the raw tables, by a path separate from `facts.py`. Operational dashboard exports are not counted (D15).
  - Each creative reference is a copy line, a timestamp or an image detail, with a source record.
  - Analyzed tests exist.
  - Each proposed test varies one element and has a decision rule.
  - Each test's cost and fit fields agree with the unallocated budget.
  - A request that prices a test arm gets a priced test.
  - A request that depends on which portion of a video played gets the window's bounds (11 scored requests).
- **Decision.**
  - The planner audit passes: eligibility, confirmed outcomes, secondary limit, ad, scope and shared caps, and budget.
  - Allocations plus unallocated equal the budget.
  - A plan that differs from the default rules carries a recorded policy reason.
- **Trace.** These checks read what the agent did, from `traces/<run>/` (D14).
  - Every creative described by a visual detail or a timestamp was opened with `view_creative`.
  - Every exclusion still quotes its rule. This is re-checked independently of the gate.
  - Every test price per arm, or the arms' total, appears as a dollar amount in the case's evidence.

`evaluation.md` also has a table of how the agent worked: turns per case, how many cases called each tool, gate rejections and tool errors.

On the sample requests, `evaluation/scoring.py` also compares each column with the worked plans: allocations, unallocated amount, metric values, evidence recall and precision, and which comparisons and creatives are present.

`evaluation/usage_report.md` is built from `runs/usage_scored.json`. The token ledger records every model call, including any call served by the refusal fallback model.

## Results of the final run

The submitted `output.csv` came from one `--fresh` run of all 500 scored requests (`--workers 10`, about 13 minutes). Two requests, case_164 and case_323, were then rerun through the agent after the fix in D15; the run resumed from `traces/` for the other 498.

| Measure | Value |
|---|---|
| Rows written by the agent / by the fallback | 500 / 0 |
| Evaluator verdicts | 500 PASS, 0 WARN, 0 FAIL |
| Cases where the gate sent a plan back and the model fixed it | 21 |
| Model calls, tokens, cost | 1,194 calls; 15.0 M tokens; $32.25 ($0.065 per request), all segments including the D17, D19 and D21 reruns |
| Refusals, refusal fallbacks | 0, 0 |
| Sample requests against the worked plans | allocations, unallocated and metrics 1.000; evidence recall 0.965, precision 0.966 |
| Hand-checked scored cases (`evaluation/cases.md`) | 10 / 10 |

The first evaluation of that run gave 483 PASS and 17 WARN. Every WARN was the creative-reference check, which only accepted a reference that was exactly an ad copy line. All 17 were then read by eye against the ad copy and the images. Every one was grounded: it quoted the copy inside a sentence, quoted a peer ad's copy (checked word for word), or described on-image text that is in the image. The check was relaxed to accept those three forms. No row was changed for this.

**Code changed after the run.** After the run, a code audit split three long functions (`run_case`, `case_file`, `main`), removed unused code, named the remaining constants and made the gate strict (D13). These changes were checked as follows:

- The case file the model reads is byte-identical to the one in the run, for all 537 requests.
- No scored trace ended with gate problems or a validation problem, so the stricter paths would not have changed any row.
- Three sample cases were rerun live through the new loop and matched the worked plans.

**Later fixes (D17 to D21).** A data audit found that the agent refused every peer engagement target, even where the extract measures the same event, definition, window and scope as the client's delivery. Code now computes that comparability and states it in the case file. It runs for a named delivery outside the request's own case scopes, which changed the case file of exactly 17 requests; they were rerun, and their allocations, unallocated budget and metrics did not change. The robustness fixes of D18 change no case file and no row. For D19, at the user's decision, the 30 "what can we claim and where could we repeat it?" requests get a code-stated follow-up rule in their case file; exactly those 30 were rerun, and their allocations, unallocated budget and metrics did not change. D20 enforces the output-format rules where the row is built and rebuilds resumed rows with the current code: no model call, and only 9 cells changed (`fits_deadline` dropped where the request names no result date, and creative sources added to the evidence refs). For D21, at the user's decision, the four requests whose run had opened the ad_33 carousel while `view_creative` mistook it for text only were rerun with every card shown; their allocations, unallocated budget and metrics did not change.

## Failures found during development, and their fixes

| Failure | Cause | Fix |
|---|---|---|
| The API rejected the tool list with a 400 | Strict tools allow at most 16 union-typed parameters; the policy schema has 28 | Policy tools are non-strict and validated in code (D9) |
| case_28 excluded every ad | It read a stress-test question ("if one more failed") as a rule | Hypotheticals never move money (D10) |
| case_04 excluded the cheapest ad as "not a pickup creative" | A paraphrased, invented rule | Exclusions must quote their rule word for word (D11) |
| case_08 and case_25 ran out of turns | The quote check raised on an ad with no copy; the model kept resubmitting | Guard for empty text, and stop after three `submit_plan` errors |
| `cases.md` header parsed as a case | Parser read every table row | Only rows whose first cell is a case ID |
| case_164 and case_323 reported 27 outcomes for ad_01; the signed counts were 23 and 13 | The latest snapshot by date was an operational dashboard export, and the evaluator made the same assumption | Operational exports are never confirmed counts, in both paths; the two cases were rerun (D15) |
| 28 of 30 "where could we repeat it" requests gave the analyzed test alone, and a second run differed on 4 | No rule decided whether "where could we repeat it" asks for a follow-up test | The case file states the follow-up rule for this family; all 30 rerun (D19) |
| All 19 "set an engagement target from <peer>" requests answered no, 9 of them wrongly | The prompt's "a peer creative is a source of ideas only" outweighed the statement's "a benchmark when comparable" | Comparability is computed in code and stated in the case file; the 17 affected requests were rerun (D17) |

## Nondeterminism

- **Model output varies between runs.** Claude does not take a temperature on this model, and adaptive thinking varies from run to run.
  - Allocations vary only through the policy: which exclusions, caps, values and options the model reads from the text. The numbers are always computed by code.
  - In development, the full sample set gave 36/37, then 37/37 on reruns. The variance was in one request each time; see `docs/DECISIONS.md` D10 and D11.
  - Wording of rationales, comparisons and creatives changes from run to run.
- **Measured on the scored set.** After submission prep, a second, independent `--fresh` run of all 500 scored requests (1,087 calls, $27.83, not included in the totals above; it is kept outside `code/`) was compared with `output.csv`. The replica predates D17 and D19; the figures below compare it with the current file, which includes the 17 rows rerun for D17, the 30 rerun for D19, the 9 cells D20 rebuilt and the 4 rows rerun for D21:
  - allocations, unallocated budget and every decision metric agree on 500 of 500 rows;
  - the evidence-ref sets (by source ID) are identical on 338 rows (349 before D17 and D19), and no rationale is word-for-word the same;
  - before D19, comparisons or creative recommendations differed on 6 rows, 4 of them in the 30 "where could we repeat it" requests: one run added a proposed follow-up test where the other gave the analyzed test alone. That family was the least stable part of the output. D19 now gives it a code-stated rule, and all 30 rows carry a follow-up test; a second run of the 30 matched on all 30 (shape, decision fields, target ad and the element the test changes). The other two (case_219, case_642) are outside the family: only the submitted run proposed the follow-up the case_219 question asks about, and only it wrote the case_642 analyzed comparison.
- **Resumed runs.** A resumed run keeps the model's saved submissions in `traces/` and rebuilds their rows with the current code. A `--fresh` run can differ in those rows.
- **Fallback rows.** Rows from the fallback or offline path are deterministic.
- **Refusal fallback.** If the main model declines a request, the API re-runs it on a fallback model ("server-side fallback", `fallbacks="default"`). The usage report counts such calls.

## Files

| Path | What it is |
|---|---|
| `main.py` | CLI: runs the agent, writes `output.csv`, traces and the usage ledger |
| `campaign_agent/store.py` | Read-only index of the SQLite tables, briefs and media paths |
| `campaign_agent/facts.py` | Evidence visible at the cutoff: latest snapshots, limits in force, per-pair totals |
| `campaign_agent/planner.py` | Policy, ranking, greedy fill, exact booking options, allocation audit |
| `campaign_agent/context.py` | The case file the model reads |
| `campaign_agent/tools.py` | Tool schemas and handlers; policy parsing; quote check |
| `campaign_agent/agent.py` | Agent loop, gate, fallback, traces |
| `campaign_agent/llm.py` | Claude client, retries, refusal fallback, token ledger and prices |
| `campaign_agent/media.py` | Images and labelled video frames via ffmpeg |
| `campaign_agent/evidence.py`, `answer.py` | Metrics, evidence references, CSV rows and validation |
| `prompts/system.md` | System prompt |
| `evaluation/` | Checks, sample scoring, hand-checked cases, reports |
| `docs/DECISIONS.md`, `docs/CONSTANTS.md` | Design decisions with measurements; every constant and its origin |
| `traces/scored/` | One JSON trace per scored request: tool calls, gate rounds, submission, final row (images omitted) |
