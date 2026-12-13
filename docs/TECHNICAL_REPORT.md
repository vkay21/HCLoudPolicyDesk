# HCloudPolicyDesk — Technical Report

*Multi-agent business process automation with self-hosted LLMs (HCloud Innovation)*

## 1. Problem and goal

HCloud Innovation receives hundreds of internal requests a week across HR, Finance and IT. Staff read
each one, find the policy, decide who owns it, and reply. HCloudPolicyDesk automates that **first pass**: it routes
the request, retrieves the relevant policy, checks the request against it and drafts a recommendation. A
human still makes the final approval. The core requirement is that **agents never invent a limit**: every
number must come from the policy documents.

## 2. Architecture

| Layer | Choice | Where it runs |
|---|---|---|
| UI | Streamlit (`app/streamlit_app.py`) | App server / dev machine |
| Orchestration | LangGraph `StateGraph`, `MemorySaver` checkpointer, `interrupt` for clarification | App server |
| Agents | Supervisor + HR / Finance / IT specialists (`agents/specialist.py`) | App server |
| Retrieval | ChromaDB (cosine), one collection, metadata `department`, `source`, `section` | App server |
| Models | Ollama: `llama3.2:1b` (generation), `nomic-embed-text` (embeddings) | Amazon EC2 t3.large, Ubuntu 24.04 |
| Documents | 4 policy PDFs, loaded from S3 (`HCLOUDPOLICYDESK_POLICIES_S3_URI`) or a local folder | Amazon S3 |

**Shared state** (`schemas.GraphState`): `user_request`, `category`, `routing`, `assigned_agent`,
`retrieved_docs`, `agent_findings`, `missing_info`, `needs_human_review`, `review_reasons`,
`clarification_question`, `clarification_rounds`, `final_report`, `errors`, `trace`. This covers every field
the brief suggests, plus diagnostics.

**Graph:** `intake → supervisor → {hr_agent | finance_agent | it_agent | clarify}`;
`finance_agent → hr_crosscheck` when a travel request depends on eligibility (contractor, on leave, intern…);
all specialists → `consolidate`; `consolidate → clarify` when required details are missing and rounds remain;
`clarify → supervisor` after the employee answers.

## 3. Key design decisions

1. **Deterministic numbers, generative language.** A 1B-parameter model is unreliable at arithmetic and
   tends to "remember" plausible limits. Limits are therefore *extracted from the retrieved chunks* by
   `policy_facts.py`, each with its source sentence. `tools.py` then does the arithmetic (per-night rate,
   per-day meals, approval level, receipt threshold). The LLM is told to repeat these verified conclusions,
   not recompute them. If a limit isn't in the retrieved text, the calculator reports it as missing; it
   never substitutes a value.
2. **Grounding guard.** After generation, every number in the answer is checked against the evidence
   (retrieved text, the request, and computed values). Any unsupported number causes the LLM answer to be
   replaced by an extractive answer built from policy sentences, and the event is recorded in the report.
   A test (`test_invented_limit_is_rejected`) proves this with a model that invents "350 dollars per night".
3. **Graceful degradation.** Timeouts, unreachable Ollama and invalid JSON trigger one retry, then the
   extractive answer. The workflow never stalls on the model. The same deterministic path powers the
   `offline` backend, so the whole system can be tested in CI without a model server.
4. **Routing ensemble with validation.** The LLM label is validated against the fixed list
   (`Department.parse`). It is combined with a transparent keyword router: vague requests go to
   clarification; when keywords are confident they win on disagreement; otherwise the LLM decides. Every
   decision records its rule (shown in the UI and the audit log).
5. **Section-aware chunking.** The policies are short and organised by headings, so we split on headings
   first and apply the 900-character / 150-overlap splitter only to long sections. Each chunk carries a
   `"<Document> - <Section>"` header, which improves retrieval and gives readable citations. We also
   repaired pypdf artefacts (hard-wrapped lines, `\x7f` bullets).
6. **Hybrid retrieval.** Vector similarity (department-filtered) is re-ranked with lexical overlap and
   domain synonyms (e.g. *mileage → kilometer*, *car → vehicle*). Exact policy terms surface even when
   embedding similarity is noisy. nomic's `search_document:` / `search_query:` prefixes are applied.
7. **Human-in-the-loop by design.** The system never approves anything. Status is *Pending review* for
   normal outcomes and *Flagged for human review* when the policy can't answer, a sensitive or out-of-scope
   topic is detected (`config/escalation.yaml`, editable without code), an approval is requested, details
   are still missing after clarification, or an error occurred.
8. **Real clarification loop.** `clarify` uses LangGraph `interrupt`. The run pauses with its state
   checkpointed and resumes with `Command(resume=answer)`. Rounds are capped by
   `max_clarification_rounds` (default 1), so the loop cannot run forever.

## 4. Error handling

| Failure | Handling |
|---|---|
| Invalid category from the LLM | Rejected by `Department.parse`; keyword router decides, or clarification |
| Empty retrieval | Finding marked not covered → human review with reason "Empty retrieval result" |
| Model timeout / unreachable / bad JSON | Retry once → extractive grounded answer; note in report |
| Model invents a number | Grounding guard replaces the answer; note in report |
| Exception in any node | Caught by the node wrapper → `errors` + human review; never a crash |
| Empty / oversized input | Rejected at `intake` / truncated to 2,000 characters |

## 5. Evaluation

Run with `hcloudpolicydesk eval --dataset test_set|holdout_set`, or in the app: switch on **Show technical details** and click **📊 Run evaluation**. Metrics:

* **Routing accuracy**: the Supervisor's first routing decision vs the expected department
  (`unclear` for the vague request).
* **Retrieval quality**: whether the retrieved chunks contain the fact that answers the request.
* **Answer correctness**: whether the final answer contains the expected facts (e.g. "15", "0.61").
* **Outcome**: answer vs clarification vs human review, as expected.
* **Latency**: median and p95 for the full request.

### Results: deterministic offline backend (measured)

| Dataset | Routing | Retrieval has answer | Answer correct | Correct outcome | Median latency |
|---|---|---|---|---|---|
| Brief's test set (15) | 100% | 100% | 100% | 100% | 0.01 s |
| Held-out rewordings (15), **before** fixes | 86.7% | 84.6% | 61.5% | 73.3% | 0.01 s |
| Held-out rewordings (15), after fixes | 100% | 100% | 100% | 100% | 0.01 s |

**Honesty note.** The keyword router and synonyms were developed against the brief's test set, so 100% there
is expected. We therefore wrote a second set of 15 reworded requests that the system had not seen. The first run
exposed real gaps ("work from home", "remote access", unknown product names, "hotel in Vancouver was $480",
treating "sign off on" as an approval request). We fixed those with general rules rather than
case-specific ones. After that one round of fixes, the held-out set is no longer truly unseen. The next evaluation
should use a fresh sample of real employee requests.

### Results: real model, llama3.2:1b + nomic-embed-text via Ollama (measured)

15-request test set, run twice on the real model: first with the code from *before* the answer quality check
described below, then again after adding it:

| Dataset | Routing | Retrieval has answer | Answer correct | Correct outcome | Median latency | p95 latency |
|---|---|---|---|---|---|---|
| Test set, llama3.2:1b (before quality check) | 100% | 100% | 33.3% | 100% | 1.9 s | 5.0 s |
| Test set, llama3.2:1b (after quality check) | 100% | 100% | **100%** | 100% | 2.3 s | n/a |

Both runs used Ollama on the development Mac. Per-request table for the first run:
`data/eval/results/test_set_ollama.md`; raw scenario output: `docs/evidence/local_scenarios.txt`. The second run
is shown in `docs/screenshots/aws/8_evaluation_llama3.2_1b.png` (p95 was not recorded for it). The deployed
EC2 instance was then verified end to end through the app (`5_` and `6_` screenshots).

**What the real model taught us**

1. **Routing held at 100% because of the ensemble, not the model.** In two of the five demo scenarios
   (the hotel claim and the server purchase) llama3.2:1b labelled a clear Finance request as "unclear". The
   keyword router was confident and overrode it (`routing_rule: keywords confident; overrode LLM (unclear)`).
   With the LLM alone, those requests would have been sent back to the employee for clarification.
2. **Retrieval and the deterministic calculators were unaffected by the model.** The hotel claim still produced
   the correct line-item verdict (210 per night against 200, director approval), because limits and
   arithmetic never pass through the model.
3. **The 1B model's free-text answers were the weak point.** Under structured-output (JSON) mode it often
   returned a one-word answer such as "false" or "No", which says nothing and contains no numbers, so the
   grounding guard had nothing to reject. This is why answer correctness was 33%.
4. **Fix: an answer quality check.** Specialist answers are now rejected if they are shorter than six words
   or share too little vocabulary with the retrieved policy text; the agent then falls back to the extractive
   answer built from policy sentences, and the event is recorded in the report. For IT requests the guide's
   official steps are always included after the model's summary, because procedures must be exact. Tests cover
   both failure modes ("No" and an off-topic answer). On the offline backend, which uses the same fallback
   path, answer correctness is 100%. The rerun on the real model confirms it: answer correctness rose from
   33.3% to 100%, with routing, retrieval and outcomes unchanged at 100%.
5. **Latency is acceptable for an internal help desk.** A median of about 2 seconds on a laptop CPU, with the
   slowest requests (about 5–6 s) being Finance claims that run a supplementary retrieval and a longer prompt.

## 6. Limitations

* **Keyword vocabulary** needs maintenance as policies grow. An unseen phrasing with no keyword hits relies on
  the 1B model (or goes to clarification in offline mode).
* **Rule extraction patterns** (`policy_facts.PATTERNS`) are written for the current policy wording. A
  reworded policy needs updated patterns. When a pattern fails, the system reports the limit as missing
  rather than guessing, which is the safe direction.
* **Trip-length assumption:** "a two-day trip" is treated as 2 nights (matching the brief's expected answer).
  The report states the assumption explicitly.
* **Coverage check** for "the policy doesn't answer this" is lexical overlap plus escalation rules. It can be
  fooled by a request that shares words with a policy but asks something else.
* **Single process state**: `MemorySaver` keeps paused conversations in memory. A multi-user deployment
  should use a persistent checkpointer (e.g. SQLite or Postgres) and put authentication in front of the app.
* **A 1B model writes weak free-text answers.** In our measurements it often returned a single word. The quality
  check makes this safe (the employee gets the policy text instead), but it means the model adds little to the
  wording of answers. A larger model (e.g. 3B or 8B) is the most direct improvement.
* **CPU inference is slow**; a GPU instance (e.g. g5.xlarge) with a larger model would improve answer quality
  and latency.

## 7. Security

* Port 11434 is restricted to the developer IP (Ollama has no authentication); SSH is restricted the same way.
  During setup, the 11434 rule was briefly created with source `0.0.0.0/0`; a review of the inbound rules caught
  it and it was changed to the developer's `/32` address. Lesson: always check the Source column after creating
  a security group, because the console's defaults are not safe for an unauthenticated service.
* Deployed on AWS Academy (us-east-1): EC2 t3.large running Ubuntu 24.04 with Ollama, and the policy PDFs in a
  private S3 bucket (`s3://hcloud-policies-voke/Data/`, Block all public access on).
* The S3 bucket is private, encrypted (SSE-S3), versioned, with public access blocked. EBS is encrypted and
  IMDSv2 is enforced.
* Data stays inside the AWS account. Requests and recommendations are written to an append-only JSONL audit log
  (`logs/audit.jsonl`).
* Inputs are length-limited, and the model is instructed to use only the provided excerpts.

## 8. Screenshots

### AWS deployment

![Figure 1. EC2 instance `hcloudpolicydesk-ollama` (t3.large, us-east-1) in the Running state.](screenshots/aws/1_ec2_instance_running.png)

*Figure 1. EC2 instance `hcloudpolicydesk-ollama` (t3.large, us-east-1) in the Running state.*

![Figure 2. User data at launch: installs Ollama, opens it on port 11434 and pulls both models (`infra/ec2_user_data.sh`).](screenshots/aws/2_ec2_user_data_setup.png)

*Figure 2. User data at launch: installs Ollama, opens it on port 11434 and pulls both models (`infra/ec2_user_data.sh`).*

![Figure 3. Security group inbound rules: SSH (22) and Ollama (11434) allowed only from the developer's /32 address.](screenshots/aws/3_security_group_rules_my_ip_only.png)

*Figure 3. Security group inbound rules: SSH (22) and Ollama (11434) allowed only from the developer's /32 address.*

![Figure 4. The same security group before the fix: port 11434 was open to 0.0.0.0/0 (see section 7).](screenshots/aws/3b_security_group_before_fix_0.0.0.0.png)

*Figure 4. The same security group before the fix: port 11434 was open to 0.0.0.0/0 (see section 7).*

![Figure 5. The Ollama API answering on the instance's public IP, port 11434.](screenshots/aws/4_ollama_running_on_ec2.png)

*Figure 5. The Ollama API answering on the instance's public IP, port 11434.*

![Figure 6. The Streamlit app connected to Ollama on EC2: both models ready, 23 policy chunks indexed.](screenshots/aws/5_app_connected_to_ec2.png)

*Figure 6. The Streamlit app connected to Ollama on EC2: both models ready, 23 policy chunks indexed.*

![Figure 7. A successful model call through EC2: the Supervisor routes to the HR agent, and the answer cites the HR policy.](screenshots/aws/6_successful_model_call_via_ec2.png)

*Figure 7. A successful model call through EC2: the Supervisor routes to the HR agent, and the answer cites the HR policy.*

![Figure 8. The policy PDFs uploaded to the private S3 bucket `hcloud-policies-voke/Data/`.](screenshots/aws/7_s3_bucket_policies_uploaded.png)

*Figure 8. The policy PDFs uploaded to the private S3 bucket `hcloud-policies-voke/Data/`.*

![Figure 9. Evaluation on the real model after the quality check: 100% routing, retrieval, answers and outcomes.](screenshots/aws/8_evaluation_llama3.2_1b.png)

*Figure 9. Evaluation on the real model after the quality check: 100% routing, retrieval, answers and outcomes.*

### The five demo scenarios

Captured with the deterministic offline backend so that they are reproducible; the same flows run on llama3.2:1b through EC2 (Figure 7).

![Figure 10. Scenario 1, HR policy question: routed to the HR agent, 15 days, with the policy source.](screenshots/1_hr.png)

*Figure 10. Scenario 1, HR policy question: routed to the HR agent, 15 days, with the policy source.*

![Figure 11. Scenario 2, expense claim: a follow-up question about nights and days, then a line-by-line check (hotel over the limit).](screenshots/2_expense.png)

*Figure 11. Scenario 2, expense claim: a follow-up question about nights and days, then a line-by-line check (hotel over the limit).*

![Figure 12. Scenario 3, IT troubleshooting: routed to the IT Support agent, steps taken from the IT guide.](screenshots/3_it.png)

*Figure 12. Scenario 3, IT troubleshooting: routed to the IT Support agent, steps taken from the IT guide.*

![Figure 13. Scenario 4, unclear request: the Supervisor asks for detail before choosing an agent, then routes to Finance.](screenshots/4_clarify.png)

*Figure 13. Scenario 4, unclear request: the Supervisor asks for detail before choosing an agent, then routes to Finance.*

![Figure 14. Scenario 5, request the policies cannot answer: passed to a person, with the reasons.](screenshots/5_escalation.png)

*Figure 14. Scenario 5, request the policies cannot answer: passed to a person, with the reasons.*
