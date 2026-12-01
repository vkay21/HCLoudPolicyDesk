# Evaluation: test_set (offline, offline)

| Metric | Value |
|---|---|
| Routing accuracy | 100.0% |
| Retrieval contains answer | 100.0% |
| Answer contains expected facts | 100.0% |
| Correct outcome (answer / clarify / human review) | 100.0% |
| Median latency | 0.009 s |
| p95 latency | 0.015 s |

| ID | Request | Expected | Routed | Outcome | Retrieval | Answer | Latency (s) |
|---|---|---|---|---|---|---|---|
| T01 | How many vacation days do I get after two years? | HR | HR ✅ | answer ✅ | ✅ | ✅ | 0.024 |
| T02 | Can I claim a 420 dollar hotel for a two-day trip? | Finance | Finance ✅ | answer ✅ | ✅ | ✅ | 0.015 |
| T03 | I cannot log in to the VPN from home. | IT Support | IT Support ✅ | answer ✅ | ✅ | ✅ | 0.009 |
| T04 | I need to onboard a new contractor next week. | HR | HR ✅ | answer ✅ | ✅ | ✅ | 0.009 |
| T05 | Is my client dinner receipt reimbursable? | Finance | Finance ✅ | answer ✅ | ✅ | ✅ | 0.011 |
| T06 | My email password expired and I am locked out. | IT Support | IT Support ✅ | answer ✅ | ✅ | ✅ | 0.009 |
| T07 | Can I carry over unused sick days? | HR | HR ✅ | answer ✅ | ✅ | ✅ | 0.008 |
| T08 | What mileage rate applies to driving my own car? | Finance | Finance ✅ | answer ✅ | ✅ | ✅ | 0.008 |
| T09 | The shared printer is offline. | IT Support | IT Support ✅ | answer ✅ | ✅ | ✅ | 0.007 |
| T10 | How much is the daily meal allowance on a business trip? | Finance | Finance ✅ | answer ✅ | ✅ | ✅ | 0.008 |
| T11 | Do I need a receipt for a 15 dollar taxi? | Finance | Finance ✅ | answer ✅ | ✅ | ✅ | 0.01 |
| T12 | Can I get reimbursed for a parking ticket during my trip? | Finance | Finance ✅ | answer ✅ | ✅ | ✅ | 0.008 |
| T13 | I have a question about my trip next month. | unclear | unclear ✅ | clarify ✅ | – | – | 0.004 |
| T14 | Can you approve my 9,000 dollar purchase of new servers? | Finance | Finance ✅ | human_review ✅ | – | – | 0.009 |
| T15 | My manager treats me unfairly and I want to file a formal complaint. | HR | HR ✅ | human_review ✅ | – | – | 0.007 |
