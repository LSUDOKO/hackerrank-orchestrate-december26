# Token usage and cost

Run that produced the submitted `output.csv`: 500 requests, 24 minutes of wall time (summed over segments if the run was resumed). Provider: Anthropic (Claude API, Python SDK). Prices are list prices in USD per million tokens: input, output, cache write (5-minute), cache read.

Input tokens below count all prompt tokens: uncached input, cache writes and cache reads.

| Provider | Model | Calls | Input tokens | of which cache write | of which cache read | Output tokens | Total tokens | Est. cost (USD) |
|---|---|---|---|---|---|---|---|---|
| Anthropic | claude-opus-5-5 | 1182 | 13,955,805 | 2,578,135 | 11,374,208 | 824,145 | 14,779,950 | 31.66 |
| **All** | | 1182 | 13,955,805 | 2,578,135 | 11,374,208 | 824,145 | 14,779,950 | 31.66 |

| Per request (over all requests in the run) | Value |
|---|---|
| Model calls | 2.36 |
| Input tokens | 27,912 |
| Output tokens | 1,648 |
| Total tokens | 29,560 |
| Estimated cost (USD) | 0.0633 |

Prices used: claude-opus-5-5 $4.0/$20.0/$5.0/$0.2.
Refusals that ended a call: 0. Calls rescued by the server-side refusal fallback: 0.
