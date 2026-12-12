# Token usage and cost

Run that produced the submitted `output.csv`: 500 requests, 16 minutes of wall time (summed over segments if the run was resumed). Provider: Anthropic (Claude API, Python SDK). Prices are list prices in USD per million tokens: input, output, cache write (5-minute), cache read.

Input tokens below count all prompt tokens: uncached input, cache writes and cache reads.

| Provider | Model | Calls | Input tokens | of which cache write | of which cache read | Output tokens | Total tokens | Est. cost (USD) |
|---|---|---|---|---|---|---|---|---|
| Anthropic | claude-opus-5-5 | 1070 | 12,547,392 | 2,207,384 | 10,336,864 | 727,249 | 13,274,641 | 27.66 |
| **All** | | 1070 | 12,547,392 | 2,207,384 | 10,336,864 | 727,249 | 13,274,641 | 27.66 |

| Per request (over all requests in the run) | Value |
|---|---|
| Model calls | 2.14 |
| Input tokens | 25,095 |
| Output tokens | 1,454 |
| Total tokens | 26,549 |
| Estimated cost (USD) | 0.0553 |

Prices used: claude-opus-5-5 $4.0/$20.0/$5.0/$0.2.
Refusals that ended a call: 0. Calls rescued by the server-side refusal fallback: 0.
