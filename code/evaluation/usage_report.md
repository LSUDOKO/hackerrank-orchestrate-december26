# Token usage and cost

Run that produced the submitted `output.csv`: 500 requests, 13 minutes of wall time (summed over segments if the run was resumed). Provider: Anthropic (Claude API, Python SDK). Prices are list prices in USD per million tokens: input, output, cache write (5-minute), cache read.

Input tokens below count all prompt tokens: uncached input, cache writes and cache reads.

| Provider | Model | Calls | Input tokens | of which cache write | of which cache read | Output tokens | Total tokens | Est. cost (USD) |
|---|---|---|---|---|---|---|---|---|
| Anthropic | claude-opus-5-5 | 1065 | 12,495,857 | 2,185,949 | 10,306,778 | 724,828 | 13,220,685 | 27.50 |
| **All** | | 1065 | 12,495,857 | 2,185,949 | 10,306,778 | 724,828 | 13,220,685 | 27.50 |

| Per request (over all requests in the run) | Value |
|---|---|
| Model calls | 2.13 |
| Input tokens | 24,992 |
| Output tokens | 1,450 |
| Total tokens | 26,441 |
| Estimated cost (USD) | 0.0550 |

Prices used: claude-opus-5-5 $4.0/$20.0/$5.0/$0.2.
Refusals that ended a call: 0. Calls rescued by the server-side refusal fallback: 0.
