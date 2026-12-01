# 10-minute live demo script

**Before the demo (T-30 min)**
1. Start the EC2 instance and wait for it to be running. `./infra/verify_ollama.sh http://<EC2_IP>:11434`
   should list both models and return a sentence.
2. `hcloudpolicydesk health` should report `"ok": true`.
3. `streamlit run app/streamlit_app.py`. Submit one request to warm the model (the first call loads it into RAM).
4. Backup plan if the network fails: `HCLOUDPOLICYDESK_BACKEND=offline streamlit run app/streamlit_app.py`. Same UI,
   deterministic answers.

| Time | What to do | What to point out |
|---|---|---|
| 0:00 | Architecture slide / README diagram | 4 agents, 1 model; LangGraph shared state; Ollama on EC2; S3; ChromaDB |
| 1:00 | Sidebar | Backend status (live health check), 23 policy chunks, demo buttons |
| 1:30 | **Scenario 1: HR**: "How many vacation days do I get after two years?" | Progress steps; routed to HR; **15 days** with a citation to *HR_Policy › Vacation leave* |
| 3:00 | **Scenario 2: Expense**: "420 dollars hotel, 110 dollars meals, 85 dollars transport" | The system **asks** for nights/days (clarification loop). Answer "2 nights, 2-day trip". Breakdown table: hotel 210/night > 200 → over limit; meals 55/day ≤ 75; receipt rule; director approval. *Every limit comes from the policy text.* |
| 5:00 | **Scenario 3: IT**: "I cannot log in to the VPN from home." | Troubleshooting steps straight from the IT guide + help-desk escalation |
| 6:00 | **Scenario 4: Unclear**: "I have a question about my trip next month." | Supervisor asks one clarifying question; answer "What is the daily meal allowance?" → routed to Finance → 75 dollars |
| 7:30 | **Scenario 5: Can't answer**: "Can you approve my 9,000 dollar purchase of new servers?" | **Flagged for human review**: no procurement policy, and the assistant never approves anything |
| 8:30 | Expanders: *Retrieved policy sources*, *Routing and timing* | Department-filtered retrieval; routing rule; per-node timings |
| 9:00 | Evaluation tab (or results file) | Routing accuracy, retrieval quality, latency; held-out set honesty note |
| 9:30 | Wrap up | Grounding guard (show the test), escalation YAML, audit log, limitations |
