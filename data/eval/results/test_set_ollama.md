# Evaluation: test_set (ollama, llama3.2:1b)

| Metric | Value |
|---|---|
| Routing accuracy | 100.0% |
| Retrieval contains answer | 100.0% |
| Answer contains expected facts | 100.0% |
| Correct outcome (answer / clarify / human review) | 100.0% |
| Median latency | 2.322 s |
| p95 latency | 5.53 s |

| ID | Request | Expected | Routed | Outcome | Retrieval | Answer | Latency (s) |
|---|---|---|---|---|---|---|---|
| T01 | How many vacation days do I get after two years? | HR | HR ✅ | answer ✅ | ✅ | ✅ | 4.996 |
| T02 | Can I claim a 420 dollar hotel for a two-day trip? | Finance | Finance ✅ | answer ✅ | ✅ | ✅ | 6.649 |
| T03 | I cannot log in to the VPN from home. | IT Support | IT Support ✅ | answer ✅ | ✅ | ✅ | 1.479 |
| T04 | I need to onboard a new contractor next week. | HR | HR ✅ | answer ✅ | ✅ | ✅ | 2.532 |
| T05 | Is my client dinner receipt reimbursable? | Finance | Finance ✅ | answer ✅ | ✅ | ✅ | 1.877 |
| T06 | My email password expired and I am locked out. | IT Support | IT Support ✅ | answer ✅ | ✅ | ✅ | 1.803 |
| T07 | Can I carry over unused sick days? | HR | HR ✅ | answer ✅ | ✅ | ✅ | 2.515 |
| T08 | What mileage rate applies to driving my own car? | Finance | Finance ✅ | answer ✅ | ✅ | ✅ | 2.918 |
| T09 | The shared printer is offline. | IT Support | IT Support ✅ | answer ✅ | ✅ | ✅ | 1.746 |
| T10 | How much is the daily meal allowance on a business trip? | Finance | Finance ✅ | answer ✅ | ✅ | ✅ | 1.899 |
| T11 | Do I need a receipt for a 15 dollar taxi? | Finance | Finance ✅ | answer ✅ | ✅ | ✅ | 5.53 |
| T12 | Can I get reimbursed for a parking ticket during my trip? | Finance | Finance ✅ | answer ✅ | ✅ | ✅ | 2.322 |
| T13 | I have a question about my trip next month. | unclear | unclear ✅ | clarify ✅ | – | – | 0.01 |
| T14 | Can you approve my 9,000 dollar purchase of new servers? | Finance | Finance ✅ | human_review ✅ | – | – | 5.253 |
| T15 | My manager treats me unfairly and I want to file a formal complaint. | HR | HR ✅ | human_review ✅ | – | – | 0.823 |
