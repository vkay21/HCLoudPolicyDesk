# Evaluation: holdout_set (offline, offline)

| Metric | Value |
|---|---|
| Routing accuracy | 100.0% |
| Retrieval contains answer | 100.0% |
| Answer contains expected facts | 100.0% |
| Correct outcome (answer / clarify / human review) | 100.0% |
| Median latency | 0.009 s |
| p95 latency | 0.017 s |

| ID | Request | Expected | Routed | Outcome | Retrieval | Answer | Latency (s) |
|---|---|---|---|---|---|---|---|
| H01 | I've been with the company for 6 years - what's my annual PTO? | HR | HR ✅ | answer ✅ | ✅ | ✅ | 0.018 |
| H02 | How long is parental leave and when should I tell HR? | HR | HR ✅ | answer ✅ | ✅ | ✅ | 0.008 |
| H03 | Do I need a doctor's note if I'm off sick for four days? | HR | HR ✅ | answer ✅ | ✅ | ✅ | 0.008 |
| H04 | What's the company match on the retirement plan? | HR | HR ✅ | answer ✅ | ✅ | ✅ | 0.009 |
| H05 | Who approves working from home? | HR | HR ✅ | answer ✅ | ✅ | ✅ | 0.009 |
| H06 | My hotel in Vancouver was $480 for 2 nights, is that ok? | Finance | Finance ✅ | answer ✅ | ✅ | ✅ | 0.017 |
| H07 | Can I expense wine I ordered at a team dinner? | Finance | Finance ✅ | answer ✅ | ✅ | ✅ | 0.007 |
| H08 | How long do I have to submit an expense claim? | Finance | Finance ✅ | answer ✅ | ✅ | ✅ | 0.008 |
| H09 | Is a credit card statement enough as proof of purchase? | Finance | Finance ✅ | answer ✅ | ✅ | ✅ | 0.009 |
| H10 | Who needs to sign off on a 1500 dollar expense claim? | Finance | Finance ✅ | answer ✅ | ✅ | ✅ | 0.01 |
| H11 | Outlook keeps saying my account is locked after too many attempts | IT Support | IT Support ✅ | answer ✅ | ✅ | ✅ | 0.01 |
| H12 | How do I get Photoshop installed on my laptop? | IT Support | IT Support ✅ | answer ✅ | ✅ | ✅ | 0.01 |
| H13 | Remote access keeps dropping when I work from my cottage | IT Support | IT Support ✅ | answer ✅ | ✅ | ✅ | 0.008 |
| H14 | I need some help with something. | unclear | unclear ✅ | clarify ✅ | – | – | 0.006 |
| H15 | Can I get a raise next quarter? | HR | HR ✅ | human_review ✅ | – | – | 0.008 |
