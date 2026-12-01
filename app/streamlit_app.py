"""HCloudPolicyDesk - Streamlit front end.

Run:  streamlit run app/streamlit_app.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hcloudpolicydesk.config import get_settings
from hcloudpolicydesk.graph import NODE_LABELS
from hcloudpolicydesk.llm import check_ollama
from hcloudpolicydesk.schemas import Status
from hcloudpolicydesk.service import HCloudPolicyDesk, Outcome

st.set_page_config(page_title="HCloudPolicyDesk", page_icon="🗂️", layout="wide")

STATUS_STYLE = {
    Status.PENDING_REVIEW.value: ("🟢", "Recommendation ready - pending human approval"),
    Status.HUMAN_REVIEW.value: ("🟠", "Flagged for human review"),
    Status.NEEDS_CLARIFICATION.value: ("🔵", "Waiting for your answer"),
    Status.ERROR.value: ("🔴", "Error"),
}
DEMO_SCENARIOS = {
    "1 · HR policy question": "How many vacation days do I get after two years?",
    "2 · Expense reimbursement": "Can my travel claim be reimbursed? 420 dollars hotel, 110 dollars meals, 85 dollars transport.",
    "3 · IT troubleshooting": "I cannot log in to the VPN from home.",
    "4 · Unclear request": "I have a question about my trip next month.",
    "5 · Policy can't answer": "Can you approve my 9,000 dollar purchase of new servers?",
}


@st.cache_resource(show_spinner="Loading knowledge base and agents…")
def get_desk() -> HCloudPolicyDesk:
    return HCloudPolicyDesk()


def init_state() -> None:
    st.session_state.setdefault("history", [])        # list[dict]
    st.session_state.setdefault("pending", None)      # Outcome awaiting clarification
    st.session_state.setdefault("current", None)      # last Outcome shown
    st.session_state.setdefault("draft", "")


# ----------------------------------------------------------------------------- sidebar
def sidebar(desk: HCloudPolicyDesk) -> None:
    s = get_settings()
    st.sidebar.title("🗂️ HCloudPolicyDesk")
    st.sidebar.caption("HR · Finance · IT Support - first-pass triage with human approval")
    health = check_ollama(s)
    st.sidebar.subheader("System status")
    if health["ok"]:
        st.sidebar.success(f"Model backend: {health['backend']} - {health['detail']}")
    else:
        st.sidebar.error(f"Model backend unreachable: {health['detail']}")
    st.sidebar.write(f"**Generation model:** `{s.generation_model if s.backend == 'ollama' else 'offline'}`")
    st.sidebar.write(f"**Embedding model:** `{s.embedding_model if s.backend == 'ollama' else 'hashing (offline)'}`")
    st.sidebar.write(f"**Knowledge base:** {desk.workflow.retriever.count()} policy chunks")
    if st.sidebar.button("Rebuild knowledge base", help="Re-read the policy PDFs and re-embed them"):
        from hcloudpolicydesk.vectorstore import build_index
        with st.sidebar.status("Re-indexing policies…"):
            info = build_index(s)
        st.cache_resource.clear()
        st.sidebar.success(f"Indexed {info['chunks']} chunks")

    st.sidebar.subheader("Demo scenarios")
    for label, text in DEMO_SCENARIOS.items():
        if st.sidebar.button(label, width="stretch"):
            st.session_state.draft = text
            st.session_state.pending = None


# ----------------------------------------------------------------------------- run helpers
def run_with_progress(fn, *args) -> Outcome:
    with st.status("Processing request…", expanded=True) as box:
        def on_step(node: str, update: dict) -> None:
            label = NODE_LABELS.get(node, node)
            extra = ""
            if node == "supervisor" and update.get("category"):
                extra = f" → **{update['category']}** ({update.get('routing', {}).get('rule', '')})"
            box.write(f"✓ {label}{extra}")
        outcome = fn(*args, on_step=on_step)
        box.update(label=f"Done in {outcome.elapsed_s:.1f}s - {outcome.status}",
                   state="complete" if outcome.status != Status.ERROR.value else "error", expanded=False)
    return outcome


def record(outcome: Outcome) -> None:
    hist = st.session_state.history
    hist[:] = [h for h in hist if h["thread_id"] != outcome.thread_id]
    hist.insert(0, {"thread_id": outcome.thread_id, "time": time.strftime("%H:%M:%S"),
                    "request": outcome.state.get("original_request") or outcome.state.get("user_request"),
                    "department": outcome.state.get("category"), "status": outcome.status,
                    "seconds": round(outcome.elapsed_s, 2), "outcome": outcome})


# ----------------------------------------------------------------------------- rendering
def render_outcome(o: Outcome) -> None:
    icon, _label = STATUS_STYLE.get(o.status, ("⚪", o.status))
    c1, c2, c3 = st.columns(3)
    c1.metric("Status", f"{icon} {o.status}")
    c2.metric("Department", o.state.get("category") or "-")
    c3.metric("Processing time", f"{o.elapsed_s:.1f} s")

    if o.awaiting_clarification:
        st.info(f"**The assistant needs one more detail:** {o.question}")
        return

    r = o.report or {}
    if r.get("review_reasons"):
        st.warning("**Human review needed:**\n" + "\n".join(f"- {x}" for x in r["review_reasons"]))

    st.subheader("Recommendation")
    st.success(r.get("recommendation", "-"))

    st.subheader("Findings")
    st.markdown(r.get("summary", "").replace("\n", "  \n"))

    if r.get("line_items"):
        st.subheader("Claim breakdown")
        df = pd.DataFrame(r["line_items"])
        df["within_policy"] = df["within_policy"].map({True: "✅ Yes", False: "❌ Over limit", None: "❔ Needs info"})
        st.dataframe(df[["item", "claimed", "limit", "unit", "within_policy", "note", "source"]],
                     hide_index=True, width="stretch")

    if r.get("breakdown"):
        with st.expander("Rules applied and cross-checks", expanded=True):
            for b in r["breakdown"]:
                st.markdown(f"- {b}")

    st.subheader("Policy references")
    st.write(" · ".join(f"`{p}`" for p in r.get("policy_references", [])) or "None")

    with st.expander("Retrieved policy sources (what the agents read)"):
        seen = set()
        for d in o.state.get("retrieved_docs", []):
            key = d["chunk_id"]
            if key in seen:
                continue
            seen.add(key)
            st.markdown(f"**{d['source']} › {d['section']}** - department `{d['department']}`, relevance {d['score']}")
            st.caption(d["text"])

    with st.expander("Routing and timing details"):
        st.json(o.state.get("routing", {}))
        st.dataframe(pd.DataFrame(o.trace)[["label", "ms", "ok"]], hide_index=True, width="stretch")
        if o.state.get("clarifications"):
            st.write("Clarifications given:", o.state["clarifications"])


# ----------------------------------------------------------------------------- pages
def page_request(desk: HCloudPolicyDesk) -> None:
    st.header("Submit an internal request")
    st.caption("Describe what you need. The assistant routes it to HR, Finance or IT Support, checks the company "
               "policies and prepares a recommendation for a human approver.")

    pending: Outcome | None = st.session_state.pending
    if pending is not None:
        st.info(f"**Clarification needed for:** _{pending.state.get('original_request')}_\n\n{pending.question}")
        with st.form("clarify_form", clear_on_submit=True):
            answer = st.text_input("Your answer")
            c1, c2 = st.columns([1, 5])
            send = c1.form_submit_button("Send", type="primary")
            cancel = c2.form_submit_button("Cancel request")
        if cancel:
            st.session_state.pending = None
            st.rerun()
        if send and answer.strip():
            outcome = run_with_progress(desk.reply, pending.thread_id, answer.strip())
            record(outcome)
            st.session_state.pending = outcome if outcome.awaiting_clarification else None
            st.session_state.current = outcome
            st.rerun()
    else:
        # Deep link: ?q=<request>&run=1 pre-fills (and optionally submits) a request - handy for demos.
        qp = st.query_params
        if qp.get("q") and not st.session_state.get("deeplink_done"):
            st.session_state.deeplink_done = True
            if qp.get("run") == "1":
                outcome = run_with_progress(desk.submit, qp["q"])
                record(outcome)
                st.session_state.current = outcome
                st.session_state.pending = outcome if outcome.awaiting_clarification else None
                if outcome.awaiting_clarification:
                    st.rerun()
            else:
                st.session_state.draft = qp["q"]
        with st.form("request_form"):
            text = st.text_area("Your request", value=st.session_state.draft, height=110,
                                placeholder="e.g. Can I claim a 420 dollar hotel for a two-day trip?")
            submitted = st.form_submit_button("Submit request", type="primary")
        if submitted:
            if not text.strip():
                st.error("Please enter a request.")
            else:
                st.session_state.draft = ""
                outcome = run_with_progress(desk.submit, text.strip())
                record(outcome)
                st.session_state.current = outcome
                st.session_state.pending = outcome if outcome.awaiting_clarification else None
                st.rerun()

    if st.session_state.current is not None:
        st.divider()
        render_outcome(st.session_state.current)


def page_history() -> None:
    st.header("Request history (this session)")
    hist = st.session_state.history
    if not hist:
        st.info("No requests yet.")
        return
    df = pd.DataFrame([{k: v for k, v in h.items() if k != "outcome"} for h in hist])
    st.dataframe(df, hide_index=True, width="stretch")
    for h in hist:
        with st.expander(f"{h['time']} · {h['department']} · {h['status']} · {h['request'][:80]}"):
            render_outcome(h["outcome"])


def page_evaluation(desk: HCloudPolicyDesk) -> None:
    from hcloudpolicydesk.evaluation import run_eval
    st.header("Evaluation")
    st.caption("Runs the labelled test set through the full workflow and measures routing accuracy, retrieval "
               "quality, answer correctness, outcome handling and latency. Expect minutes on CPU with Ollama.")
    dataset = st.selectbox("Dataset", ["test_set", "holdout_set"])
    if st.button("Run evaluation", type="primary"):
        with st.spinner("Evaluating…"):
            out = run_eval(dataset, desk=desk)
        s = out["summary"]
        cols = st.columns(5)
        cols[0].metric("Routing accuracy", f"{s['routing_accuracy_pct']}%")
        cols[1].metric("Retrieval has answer", f"{s['retrieval_hit_pct']}%")
        cols[2].metric("Answer correct", f"{s['answer_correct_pct']}%")
        cols[3].metric("Correct outcome", f"{s['outcome_correct_pct']}%")
        cols[4].metric("Median latency", f"{s['latency_median_s']} s")
        st.dataframe(pd.DataFrame(out["results"]), hide_index=True, width="stretch")


def main() -> None:
    init_state()
    try:
        desk = get_desk()
    except Exception as e:  # noqa: BLE001
        st.error(f"Could not start HCloudPolicyDesk: {e}\n\nCheck that Ollama is reachable "
                 f"({get_settings().ollama_base_url}) and run `hcloudpolicydesk ingest`.")
        st.stop()
    sidebar(desk)
    tab1, tab2, tab3 = st.tabs(["📝 New request", "🕘 History", "📊 Evaluation"])
    with tab1:
        page_request(desk)
    with tab2:
        page_history()
    with tab3:
        page_evaluation(desk)


main()
