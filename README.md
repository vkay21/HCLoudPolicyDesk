# HCloudPolicyDesk — Multi-Agent Policy Assistant on Self-Hosted LLMs

HCloudPolicyDesk reads an employee's internal request, routes it to **HR, Finance or IT Support**, finds the
relevant company policy, checks the request against it, and returns a **grounded recommendation with
citations**, leaving the final decision to a human approver.

It runs entirely on infrastructure you control. The models are served by Ollama on your own EC2 instance,
so policy documents and employee requests never leave your AWS account.

| | |
|---|---|
| **Agents** | Supervisor + HR, Finance, IT Support specialists (one shared model, different roles and knowledge) |
| **Orchestration** | LangGraph: shared state, conditional routing, HR cross-check, clarification loop with pause/resume |
| **RAG** | pypdf → section-aware chunks → `nomic-embed-text` → ChromaDB, filtered per department, hybrid re-rank |
| **Model** | `llama3.2:1b` via Ollama on Amazon EC2 (swappable through config) |
| **UI** | Streamlit: live progress, sources, report, claim breakdown, session history, built-in evaluation |
| **Trust** | No number reaches the user unless it appears in the policy text; deterministic claim calculator; escalation rules; audit log |

![Expense claim](docs/screenshots/2_expense.png)

---

## Quick start

```bash
pip install -e ".[aws,dev]"
cp .env.example .env            # set HCLOUDPOLICYDESK_OLLAMA_BASE_URL to your EC2 instance
hcloudpolicydesk health               # model server reachable + models pulled?
hcloudpolicydesk ingest               # build the knowledge base from data/policies/*.pdf (or S3)
streamlit run app/streamlit_app.py
```

**No model server yet?** Every component also runs on a deterministic offline backend:

```bash
HCLOUDPOLICYDESK_BACKEND=offline streamlit run app/streamlit_app.py
make test           # 37 tests incl. Ollama HTTP integration against a mock server, no real model needed
make eval-offline   # evaluation on the labelled test set + held-out set
```

**Everything local in Docker** (Ollama + app): `docker compose up --build`, then open http://localhost:8501.

## AWS deployment

```bash
KEY_NAME=my-keypair ./infra/aws_setup.sh     # S3 bucket + upload, security group, t3.large Ubuntu 24.04 EC2
./infra/verify_ollama.sh http://<EC2_IP>:11434   # proof of a successful model call (screenshot this)
```

`aws_setup.sh` creates:

* **S3**: private, encrypted, versioned bucket holding the policy PDFs (`HCLOUDPOLICYDESK_POLICIES_S3_URI`).
* **Security group**: port 22 and port 11434 open **only to your IP**. Ollama has no authentication, so
  11434 must never be open to `0.0.0.0/0`.
* **EC2**: Ubuntu 24.04, t3.large, 50 GB encrypted gp3, IMDSv2. Its user data (`infra/ec2_user_data.sh`)
  installs Ollama, sets `OLLAMA_HOST=0.0.0.0`, pulls both models and warms them up.

Stop the instance when you're not using it: `aws ec2 stop-instances --instance-ids <id>`.

## How a request flows

```mermaid
flowchart LR
    A[Employee - Streamlit] --> B[intake<br/>validate, sanitize]
    B --> C{Supervisor<br/>LLM + keyword ensemble<br/>+ escalation rules}
    C -- HR --> H[HR agent]
    C -- Finance --> F[Finance agent<br/>+ claim calculator]
    C -- IT Support --> I[IT agent]
    C -- unclear --> Q[clarify<br/>interrupt - wait for employee]
    F -- travel eligibility? --> X[HR cross-check]
    H & I & X --> R[consolidate<br/>missing info? review needed?]
    F --> R
    R -- missing info, rounds left --> Q
    Q --> C
    R --> Z[Final report<br/>breakdown, references,<br/>recommendation, status]
    H & F & I & X -.retrieve, own department only.-> V[(ChromaDB)]
```

Each specialist runs the same five steps: **retrieve** (own department only) → **calculate** (deterministic
tools for limits and arithmetic) → **generate** (LLM, structured JSON, cites `[S#]`) → **verify** (the grounding
guard rejects any number that isn't in the evidence) → **fall back** to an extractive answer built from
policy sentences if the model times out, returns invalid output, or fails verification.

## Project layout

```
src/hcloudpolicydesk/
  config.py          settings (env vars HCLOUDPOLICYDESK_*)
  schemas.py         Department, Status, Finding, FinalReport, shared GraphState
  ingest.py          PDF -> clean text -> section-aware chunks (local folder or S3)
  embeddings.py      nomic-embed-text (with task prefixes) | offline hashing embeddings
  vectorstore.py     ChromaDB index + per-department hybrid retriever
  llm.py             Ollama client: timeouts, retries, structured output, health check
  router.py          Supervisor routing ensemble + escalation rules
  policy_facts.py    extracts numeric limits FROM RETRIEVED TEXT (with source)
  tools.py           claim calculator, receipt / approval / vacation / non-reimbursable checks
  grounding.py       "no invented numbers" guard
  agents/            prompts + SpecialistAgent
  graph.py           LangGraph workflow
  service.py         HCloudPolicyDesk facade (submit / reply) + JSONL audit log
  evaluation.py      metrics harness
  cli.py             hcloudpolicydesk {health, ingest, ask, eval}
app/streamlit_app.py
config/escalation.yaml   customer-editable escalation rules
data/policies/           source PDFs        data/eval/   labelled test set + held-out set
infra/                   AWS provisioning, EC2 user data, model-call verification
tests/                   37 tests (ingestion, retrieval, tools, guardrails, routing, end-to-end, LLM failure modes, Ollama HTTP integration)
docs/                    technical report, demo script, product overview, screenshots
```

## Configuration

All settings live in `src/hcloudpolicydesk/config.py` and can be overridden with `HCLOUDPOLICYDESK_*` environment
variables or `.env`. The ones you'll most likely change:

| Variable | Default | Purpose |
|---|---|---|
| `HCLOUDPOLICYDESK_BACKEND` | `ollama` | `ollama` or `offline` |
| `HCLOUDPOLICYDESK_OLLAMA_BASE_URL` | `http://localhost:11434` | model server |
| `HCLOUDPOLICYDESK_GENERATION_MODEL` | `llama3.2:1b` | swap for `llama3.1:8b` etc. on a GPU instance |
| `HCLOUDPOLICYDESK_POLICIES_S3_URI` | – | load PDFs from S3 |
| `HCLOUDPOLICYDESK_MAX_CLARIFICATION_ROUNDS` | `1` | clarification loop cap (0–2) |
| `HCLOUDPOLICYDESK_LLM_TIMEOUT_S` | `90` | per-call timeout before falling back |

**Adding a policy:** drop the PDF in `data/policies/` (or the S3 prefix), map it to a department in
`ingest.DEPARTMENT_BY_SOURCE` (filenames containing `hr`, `travel`, `expense`, `it_` are mapped automatically),
then run `hcloudpolicydesk ingest` or click **Rebuild knowledge base** in the app.

**Changing escalation behaviour:** edit `config/escalation.yaml`. No code change is needed.

See `docs/TECHNICAL_REPORT.md` for design decisions, evaluation results and limitations.
