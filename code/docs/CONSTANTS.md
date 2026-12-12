# Constants

Every fixed number in the code, where it lives, and where it came from.

| Constant | Value | Where | Origin |
|---|---|---|---|
| `MODEL` | `claude-opus-5-5` | `campaign_agent/llm.py` | Provider and model choice, D2 in DECISIONS.md. |
| `EFFORT` | `high` | `campaign_agent/llm.py` | Opus 5.5 defaults to `medium`; the Claude API docs advise at least `high` for intelligence-sensitive work. Agent default. |
| `MAX_TOKENS` | 32000 | `campaign_agent/llm.py` | Room for adaptive thinking plus a full `submit_plan` call. A case so far used under 3,000 output tokens per call. |
| `FALLBACK_BETA` / `fallbacks="default"` | `server-side-fallback-2026-07-01` | `campaign_agent/llm.py` | Claude API refusal fallback, opt-in by default for Opus 5.5. |
| `PRICES` | Opus 5.5: $4 input, $20 output, $5 cache write, $0.20 cache read per million tokens | `campaign_agent/llm.py` | Claude API price list (cache write = 1.25 × input for the 5-minute cache). |
| Client retries / timeout | 6 SDK retries, 900 s; 4 extra attempts on connection, 5xx and rate-limit errors with 20 s × attempt back-off | `campaign_agent/llm.py` | Keeps a 500-case run alive through transient errors. |
| `MAX_TURNS` | 24 | `campaign_agent/agent.py` | Upper bound on model turns per case. The sample case used 2. |
| `MAX_GATE_ROUNDS` | 2 | `campaign_agent/agent.py` | The gate sends problems back at most twice; the third submission is accepted and its problems are recorded in the trace and the evaluation. |
| `MAX_FRAMES` | 16 | `campaign_agent/media.py` | Videos in the dataset run 12–30 s; one frame per second covers a 15 s clip. |
| Image size | 768 px long side | `campaign_agent/media.py` | Enough to read on-image text; the source images are 1080×1920. |
| Video frame height | 360 px | `campaign_agent/media.py` | The source videos are 360 px tall. |
| `--workers` | 6 | `main.py` | Cases run in parallel; raise it if the account's rate limit allows. |
| Rounding | money to cents; rates to 2 decimals; cost per outcome to 2 decimals | `campaign_agent/planner.py`, `facts.py` | The worked sample plans (`dataset/sample_output.csv`). |
| Projected outcomes | floor(price × outcomes ÷ spend), exact with `Fraction` | `campaign_agent/planner.py` | D6 in DECISIONS.md; matches the worked plans for fixed-price bookings. |
