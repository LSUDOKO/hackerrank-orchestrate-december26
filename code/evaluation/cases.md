# Hand-checked evaluation cases

Scored requests have no published answer. For one request from each hard family, the expected plan was worked out by hand from the dataset and the request text, then checked with the planner. `python -m evaluation.main --cases` runs the agent's saved rows for these cases (from `traces/heldout`, or any `--run`) against this table.

Format of `expected`: `ad@scope=usd` pairs separated by `;`, or `none`.

| case_id | expected | unallocated | Family and why |
|---|---|---|---|
| case_82 | ad_135@scope_1381=72; ad_136@scope_1382=38 | 15 | Shared cap: a limit reason caps ad_135 and ad_136 together at $110. Greedy fill without it books $125. |
| case_54 | ad_41@scope_336=150 | 10 | Whole blocks: one signed block at most; projected outcomes floor(150 × 11 ÷ spend) beat the other block's 7. |
| case_59 | ad_101@scope_340=135 | 0 | Net value with per-ad signed contribution ($9.20 vs $6.30) minus the request's $0.55 incentive; full-budget reservations, one at most. |
| case_61 | ad_64@scope_1087=140 | 0 | Placement approval requires a specific explainer creative; ad_63 does not carry it, so the cheaper ad is excluded. |
| case_236 | ad_13@scope_1179=105 | 25 | The slot needs a pickup-time choice shown in the video; ad_12 is text only and cannot clear it, though the two tie on cost. |
| case_36 | ad_09@scope_1379=125 | 0 | Net value with different signed contribution per ad ($22 vs $25); ad_09 wins per dollar. |
| case_293 | ad_13@scope_291=60; ad_12@scope_292=60 | 0 | Fixed booking options judged on the combined secondary: both standalone buys give 20 orders at 4/40 = 10% (passes ≤ 10%); the overlapping bundle gives 17. |
| case_55 | ad_47@scope_338=60 | 60 | Settled-zero rule: ad_46's final report shows 0 outcomes, so only ad_47 is funded and a follow-up test is recommended. |
| case_209 | ad_55@scope_425=130 | 0 | Audited rate: ad_54 is at 77.5%, under the 80% floor, so ad_55 is funded. |
| case_62 | ad_136@scope_675=62 | 63 | An updated $0 approval blocks the cheaper ad; ad_136 is capped at $62. |
