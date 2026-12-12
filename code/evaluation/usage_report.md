# Token usage and cost

Run that produced the submitted `output.csv`: 500 requests, 20 minutes of wall time (summed over segments if the run was resumed). Provider: Anthropic (Claude API, Python SDK). Prices are list prices in USD per million tokens: input, output, cache write (5-minute), cache read.

Input tokens below count all prompt tokens: uncached input, cache writes and cache reads.

| Provider | Model | Calls | Input tokens | of which cache write | of which cache read | Output tokens | Total tokens | Est. cost (USD) |
|---|---|---|---|---|---|---|---|---|
| Anthropic | claude-opus-5-5 | 1118 | 13,183,957 | 2,354,481 | 10,826,202 | 762,289 | 13,946,246 | 29.20 |
| **All** | | 1118 | 13,183,957 | 2,354,481 | 10,826,202 | 762,289 | 13,946,246 | 29.20 |

| Per request (over all requests in the run) | Value |
|---|---|
| Model calls | 2.24 |
| Input tokens | 26,368 |
| Output tokens | 1,525 |
| Total tokens | 27,892 |
| Estimated cost (USD) | 0.0584 |

Prices used: claude-opus-5-5 $4.0/$20.0/$5.0/$0.2.
Refusals that ended a call: 0. Calls rescued by the server-side refusal fallback: 0.
