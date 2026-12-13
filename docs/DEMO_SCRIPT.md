# 10-minute live demo script

## Before the demo (30 minutes before)

1. Start the AWS Academy Learner Lab, then **EC2 → Instances → Start** `hcloudpolicydesk-ollama`.
2. Copy the instance's **new public IP** (it changes after every stop/start) into `.env`:
   `HCLOUDPOLICYDESK_OLLAMA_BASE_URL=http://<NEW-IP>:11434`
3. On a different network than at setup? **Security group → Edit inbound rules →** set both rules' source to
   **My IP** → Save.
4. Open `http://<NEW-IP>:11434` in the browser: it should say **"Ollama is running"**.
5. `cd ~/AIProj/HCloudPolicyDesk && source .venv/bin/activate && streamlit run app/streamlit_app.py`
6. Sidebar (**»** top left) → **Show technical details** → check **ollama at http://<NEW-IP>:11434 (ready)** and
   **23 policy chunks**. Ask one question to warm the model up, then click **✏️ New conversation**.
7. **Backup if EC2 or the network fails:** `HCLOUDPOLICYDESK_BACKEND=offline streamlit run app/streamlit_app.py`
   (same app, deterministic answers, no model server).

Keep **Show technical details off** while running the scenarios (clean employee view), and switch it on when
you explain how it works.

## Running order

| Time | What to do | What to say / point out |
|---|---|---|
| 0:00 | README architecture diagram (or a slide) | Four agents, **one model**: the Supervisor plus HR, Finance and IT specialists share llama3.2:1b and differ only by role, instructions and which policies they can read. LangGraph shared state; Ollama on EC2; policies in S3; ChromaDB for retrieval. |
| 1:00 | **Scenario 1, HR:** click **🌴 How many vacation days do I get?** | "Supervisor routed this to the HR agent." Answer: **15 days**. Open *Details and policy sources*: the exact policy sentence it came from. |
| 2:30 | **Scenario 2, Expense:** click **🧾 Check my travel expense claim** | The agent **asks a follow-up question** (number of nights and days). Type `2 nights, 2-day trip`. Claim table: hotel **over the limit** (420 vs 400 allowed), meals and transport within policy, director approval needed. *"Every limit is read from the policy text, and the arithmetic is done in code, never by the model."* |
| 4:30 | **Scenario 3, IT:** click **🔐 I can't connect to the VPN** | Routed to the IT Support agent; numbered troubleshooting steps taken word for word from the IT guide. |
| 5:30 | **Scenario 4, Unclear:** type `I have a question about my trip next month.` | "Supervisor needs a bit more detail before choosing an agent", so it asks a question. Reply `What is the daily meal allowance?`: now routed to Finance, answer **75 dollars per day**. |
| 7:00 | **Scenario 5, Can't answer:** type `Can you approve my 9,000 dollar purchase of new servers?` | **👤 Passed to a person**: no policy covers equipment purchases, and the assistant never approves anything itself. |
| 8:00 | Switch on **Show technical details**; open **🔧 Technical details** under an answer | The EC2 address in the sidebar; routing decision and rule; retrieved chunks filtered by department; time per step. |
| 9:00 | Results (report table or `8_evaluation` screenshot) | 100% routing, retrieval and outcomes. Answers went from **33% to 100%** after adding the quality check, because the 1B model sometimes replied just "No". Security: port 11434 restricted to my IP, caught and fixed during setup. |
| 9:45 | Wrap up | Limitations: small model's wording, keyword list needs maintenance, single-user session state. Questions. |

## If something goes wrong

* **Sidebar says "Connection refused":** EC2 is stopped, the IP changed, or your network IP isn't allowed. Check
  steps 2–4 above, or switch to the offline backup.
* **An answer looks odd:** switch on technical details and show the *Rules applied* section. Explaining that the
  quality check or grounding guard stepped in is a strength, not a failure.
* **App crashed:** Ctrl + C in the terminal, then run `streamlit run app/streamlit_app.py` again.
