# Token usage and cost

Run that produced the submitted `output.csv`: 500 requests, 30 minutes of wall time (summed over segments if the run was resumed). Provider: Anthropic (Claude API, Python SDK). Prices are list prices in USD per million tokens: input, output, cache write (5-minute), cache read.

Input tokens below count all prompt tokens: uncached input, cache writes and cache reads.

| Provider | Model | Calls | Input tokens | of which cache write | of which cache read | Output tokens | Total tokens | Est. cost (USD) |
|---|---|---|---|---|---|---|---|---|
| Anthropic | claude-opus-5-5 | 1194 | 14,138,656 | 2,649,968 | 11,485,194 | 834,552 | 14,973,208 | 32.25 |
| **All** | | 1194 | 14,138,656 | 2,649,968 | 11,485,194 | 834,552 | 14,973,208 | 32.25 |

| Per request (over all requests in the run) | Value |
|---|---|
| Model calls | 2.39 |
| Input tokens | 28,277 |
| Output tokens | 1,669 |
| Total tokens | 29,946 |
| Estimated cost (USD) | 0.0645 |

Prices used: claude-opus-5-5 $4.0/$20.0/$5.0/$0.2.
Refusals that ended a call: 0. Calls rescued by the server-side refusal fallback: 0.
