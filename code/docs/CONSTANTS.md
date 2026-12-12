# Constants

Every fixed number in the code, where it lives, and where it came from.

| Constant | Value | Where | Origin |
|---|---|---|---|
| `MODEL` | `claude-opus-5-5` | `campaign_agent/llm.py` | Provider and model choice, D2 in DECISIONS.md. |
| `EFFORT` | `high` | `campaign_agent/llm.py` | Opus 5.5 defaults to `medium`; the Claude API docs advise at least `high` for intelligence-sensitive work. Agent default. |
| `MAX_TOKENS` | 32000 | `campaign_agent/llm.py` | Room for adaptive thinking plus a full `submit_plan` call. A case so far used under 3,000 output tokens per call. |
| `FALLBACK_BETA` / `fallbacks="default"` | `server-side-fallback-2026-07-01` | `campaign_agent/llm.py` | Claude API refusal fallback, opt-in by default for Opus 5.5. |
| `PRICES` | Opus 5.5: $4 input, $20 output, $5 cache write, $0.20 cache read per million tokens | `campaign_agent/llm.py` | Claude API price list (cache write = 1.25 × input for the 5-minute cache). |
| `SDK_MAX_RETRIES`, `REQUEST_TIMEOUT_S` | 6, 900 s | `campaign_agent/llm.py` | The SDK's own retries on 429/5xx; a long adaptive-thinking turn can take minutes. |
| `MAX_ATTEMPTS`, `BACKOFF_S` | 4, 20 s × attempt | `campaign_agent/llm.py` | Our own attempts per turn (3 retries) on top of the SDK retries, for connection drops mid-stream. Kept the 500-case run free of failed cases. |
| `MAX_TURNS` | 24 | `campaign_agent/agent.py` | Upper bound on model turns per case. The sample case used 2. |
| `MAX_GATE_ROUNDS` | 2 | `campaign_agent/agent.py` | The gate sends problems back at most twice; a third failing submission is rejected and the case gets the default plan (D13). In the scored run, 21 cases had a rejection and all fixed it. |
| `MAX_SUBMIT_ERRORS` | 3 | `campaign_agent/agent.py` | A `submit_plan` that raises in code three times will not be fixed by more turns; the case gets the default plan (D9). |
| `MAX_RECORD_IDS` | 40 | `campaign_agent/tools.py` | IDs read per `get_records` call; keeps one tool result small. |
| `MIN_QUOTE_CHARS` | 8 | `campaign_agent/tools.py` | An exclusion quote must be a phrase, not a single word (D11). |
| `RATE_EPS` | 1e-9 | `campaign_agent/facts.py` | A secondary rate exactly at the limit passes; guards float noise in the percentage. |
| `OPERATIONAL_EXPORT` | "Operational dashboard export" | `campaign_agent/facts.py` | Measurement-definition prefix of outcome snapshots that count raw submissions; they are never used as confirmed outcomes (D15). |
| `EPS` | 1e-6 | `campaign_agent/planner.py` | Money comparisons below a millionth of a dollar count as equal. |
| `MAX_FRAMES` | 16 | `campaign_agent/media.py` | Videos in the dataset run 12–30 s; one frame per second covers a 15 s clip. |
| `IMAGE_LONG_SIDE` | 768 px | `campaign_agent/media.py` | Enough to read on-image text; the source images are 1080×1920. |
| `FRAME_HEIGHT` | 360 px | `campaign_agent/media.py` | The source videos are 360 px tall. |
| `DEFAULT_WORKERS` | 6 | `main.py` | Cases run in parallel; the final run used `--workers 10`. |
| Grounded quote length | 12 characters | `evaluation/checks.py` | A creative reference quoting ad copy must quote at least a short phrase. |
| Rounding | money to cents; rates to 2 decimals; cost per outcome to 2 decimals | `campaign_agent/planner.py`, `facts.py` | The worked sample plans (`dataset/sample_output.csv`). |
| Projected outcomes | floor(price × outcomes ÷ spend), exact with `Fraction` | `campaign_agent/planner.py` | D6 in DECISIONS.md; matches the worked plans for fixed-price bookings. |
