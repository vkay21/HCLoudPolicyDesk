"""HCloudPolicyDesk - Streamlit front end (chat).

Employees see a short, friendly answer first; details, policy sources and the claim breakdown are a
click away. Admins can switch on "Show technical details" in the sidebar (routing, timings,
retrieved chunks, evaluation).

Run:  streamlit run app/streamlit_app.py
"""
from __future__ import annotations

import re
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

st.set_page_config(page_title="HCloudPolicyDesk", page_icon="🗂️", layout="centered",
                   initial_sidebar_state="collapsed")

ASSISTANT_AVATAR = "🗂️"
USER_AVATAR = "🙂"
TEAM = {"HR": "HR team", "Finance": "Finance team", "IT Support": "IT Support team"}
AGENT_NAME = {"HR": "HR agent", "Finance": "Finance agent", "IT Support": "IT Support agent"}
STATUS_CHIP = {
    Status.PENDING_REVIEW.value: "✅ Ready for approval",
    Status.HUMAN_REVIEW.value: "👤 Passed to a person",
    Status.NEEDS_CLARIFICATION.value: "❓ Waiting for your reply",
    Status.ERROR.value: "⚠️ Something went wrong",
}
FRIENDLY_STEPS = {
    "supervisor": "Working out which team handles this",
    "hr_agent": "Checking the HR policy",
    "finance_agent": "Checking the travel and expense policies",
    "it_agent": "Checking the IT support guide",
    "hr_crosscheck": "Double-checking eligibility with HR",
    "consolidate": "Writing up your answer",
}
SUGGESTIONS = [
    ("🌴", "How many vacation days do I get?", "How many vacation days do I get after two years?"),
    ("🧾", "Check my travel expense claim",
     "Can my travel claim be reimbursed? 420 dollars hotel, 110 dollars meals, 85 dollars transport."),
    ("🔐", "I can't connect to the VPN", "I cannot log in to the VPN from home."),
    ("🚗", "What's the mileage rate?", "What mileage rate applies to driving my own car?"),
]
CSS = """
<style>
[data-testid="stHeader"] { background: transparent; }
.block-container { padding-top: 2.2rem; padding-bottom: 6rem; }
.hc-brand { display:flex; align-items:center; gap:.55rem; font-weight:700; font-size:1.15rem; color:inherit; }
.hc-brand small { font-weight:500; opacity:.6; font-size:.85rem; }
.hc-hero { text-align:center; margin: 3.2rem 0 1.6rem; }
.hc-hero h1 { font-size:2.1rem; margin-bottom:.35rem; }
.hc-hero p { opacity:.75; font-size:1.02rem; }
.hc-chip { display:inline-block; font-size:.8rem; padding:.18rem .6rem; border-radius:999px;
           background:#EEF3FC; color:#1F5FD6; margin-top:.35rem; }
.hc-route { display:inline-block; font-size:.82rem; opacity:.8; margin-bottom:.35rem; }
.hc-chip.review { background:#FFF4E5; color:#9A5B00; }
.stButton > button { border-radius:12px; text-align:left; justify-content:flex-start; padding:.85rem 1rem; }
[data-testid="stChatMessage"] { border-radius:16px; }
</style>
"""
_CITATION = re.compile(r"\s*\[[^\]]*\.pdf[^\]]*\]")
REASON_PLAIN = {
    "Request still unclear after clarification": "I couldn't work out exactly what you need.",
    "A system error occurred while processing": "Something went wrong on our side.",
}


# ----------------------------------------------------------------------------- text helpers
def policy_name(label: str) -> str:
    doc, _, section = label.partition(" › ")
    doc = doc.replace(".pdf", "").replace("_", " ")
    return f"{doc} – {section}" if section else doc


def plain(text: str) -> str:
    text = _CITATION.sub("", text or "")
    return text.replace("OVER LIMIT", "over the limit").replace("needs info", "need more information")


def money(v: float) -> str:
    return f"${v:,.0f}" if float(v).is_integer() else f"${v:,.2f}"


def join_names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def friendly_reply(o: Outcome) -> tuple[str, list[str]]:
    """(short answer to show first, list of steps/points to show under it)."""
    r = o.report or {}
    team = TEAM.get(o.state.get("category"), "help desk")
    items = r.get("line_items") or []

    if o.status == Status.ERROR.value:
        return "Sorry, something went wrong while checking this. I've passed it to the help desk.", []

    if o.status == Status.HUMAN_REVIEW.value:
        reasons = []
        for x in r.get("review_reasons", []):
            x = plain(REASON_PLAIN.get(x, x.split(": ", 1)[-1]))
            if x not in reasons:
                reasons.append(x)
        return (f"This one needs a person, so I've passed it to the **{team}**. "
                "They'll follow up with you."), reasons

    if items:
        over = [li for li in items if li["within_policy"] is False]
        unknown = [li for li in items if li["within_policy"] is None]
        if over:
            lead = (f"Mostly yes, but the **{join_names([li['item'].lower() for li in over])}** "
                    f"{'is' if len(over) == 1 else 'are'} over the policy limit.")
            pts = [f"{li['item']}: you claimed {money(li['claimed'])}, the policy allows {money(li['limit'])}"
                   + (f" ({li['unit']})" if li.get("unit") else "") + "." for li in over if li.get("limit")]
            pts.append("That part needs director approval and a short written justification. "
                       "Everything else can be approved as normal.")
            return lead, pts
        if unknown:
            return "I could check part of your claim, but I need a few more details for the rest.", []
        return "Yes, everything you listed is within policy and ready for approval.", []

    lines = [ln.lstrip("- ").strip() for ln in plain(r.get("summary", "")).splitlines() if ln.strip()]
    if o.state.get("category") == "IT Support":
        cut = next((i for i, ln in enumerate(lines) if ln.lower().startswith("from ")), None)
        intro = " ".join(lines[:cut]) if cut else ""
        body = lines[cut + 1:] if cut is not None else lines
        steps = [re.sub(r"\s*[^.]*:\s*$", "", ln) for ln in body]
        steps = [st_ for st_ in steps if st_]   # drop list headings like "Common fixes for ...:"
        return (intro + " Here's what to try:" if intro else "Here's what to try:"), steps
    if not lines:
        return plain(r.get("recommendation", "")), []
    return re.split(r"(?<=\.)\s+", lines[0])[0], []   # one sentence; the rest is under "Details"


# ----------------------------------------------------------------------------- app plumbing
@st.cache_resource(show_spinner="Starting up…")
def get_desk() -> HCloudPolicyDesk:
    return HCloudPolicyDesk()


def init_state() -> None:
    for key, default in (("pending", None), ("messages", [])):
        st.session_state.setdefault(key, default)


def tech() -> bool:
    return bool(st.session_state.get("tech_view"))


def run_with_progress(fn, *args) -> Outcome:
    with st.status("Checking the policies…", expanded=False) as box:
        def on_step(node: str, update: dict) -> None:
            if tech():
                extra = f" → **{update['category']}**" if node == "supervisor" and update.get("category") else ""
                box.write(f"✓ {NODE_LABELS.get(node, node)}{extra}")
            elif node == "supervisor" and update.get("category") in AGENT_NAME:
                box.update(label=f"Supervisor routed this to the {AGENT_NAME[update['category']]}…")
            elif node in FRIENDLY_STEPS:
                box.update(label=FRIENDLY_STEPS[node] + "…")
        outcome = fn(*args, on_step=on_step)
        box.update(label="Done", state="complete")
    return outcome


def sidebar(desk: HCloudPolicyDesk) -> None:
    s = get_settings()
    st.sidebar.markdown('<div class="hc-brand">🗂️ HCloudPolicyDesk</div>', unsafe_allow_html=True)
    if st.sidebar.button("✏️ New conversation", width="stretch"):
        st.session_state.messages, st.session_state.pending = [], None
        st.rerun()
    st.sidebar.divider()
    st.sidebar.toggle("Show technical details", key="tech_view")
    if tech():
        health = check_ollama(s)
        where = f" at `{health['url']}`" if health.get("url") else ""
        st.sidebar.caption(f"Backend: **{health['backend']}**{where} ({health['detail']})")
        st.sidebar.caption(f"Generation model: `{s.generation_model if s.backend == 'ollama' else 'offline'}`")
        st.sidebar.caption(f"Embedding model: `{s.embedding_model if s.backend == 'ollama' else 'hashing'}`")
        st.sidebar.caption(f"Knowledge base: {desk.workflow.retriever.count()} policy chunks")
        if st.sidebar.button("📊 Run evaluation", width="stretch"):
            evaluation_dialog(desk)
        if st.sidebar.button("Rebuild knowledge base", width="stretch"):
            from hcloudpolicydesk.vectorstore import build_index
            with st.sidebar.status("Re-indexing policies…"):
                info = build_index(s)
            st.cache_resource.clear()
            st.sidebar.success(f"Indexed {info['chunks']} chunks")


# ----------------------------------------------------------------------------- rendering
def render_answer(o: Outcome) -> None:
    if o.awaiting_clarification:
        agent = AGENT_NAME.get(o.state.get("category"))
        route = (f"🔀 Supervisor routed this to the <b>{agent}</b>" if agent
                 else "🔀 Supervisor needs a bit more detail before choosing an agent")
        st.markdown(f'<span class="hc-route">{route}</span>', unsafe_allow_html=True)
        st.markdown(o.question)
        return

    r = o.report or {}
    agent = AGENT_NAME.get(o.state.get("category"))
    if agent:
        st.markdown(f'<span class="hc-route">🔀 Supervisor routed this to the <b>{agent}</b></span>',
                    unsafe_allow_html=True)
    lead, points = friendly_reply(o)
    st.markdown(lead)
    if points:
        numbered = o.state.get("category") == "IT Support" and o.status != Status.HUMAN_REVIEW.value
        st.markdown("\n".join(f"{i + 1}. {p}" if numbered else f"- {p}" for i, p in enumerate(points)))

    items = r.get("line_items") or []
    if items:
        verdict = {True: "✅ Within policy", False: "⚠️ Over the limit", None: "❔ Need details"}
        st.dataframe(pd.DataFrame([{
            "Item": li["item"], "Claimed": money(li["claimed"]),
            "Policy allows": money(li["limit"]) if li.get("limit") is not None else "No fixed limit",
            "Result": verdict[li["within_policy"]],
        } for li in items]), hide_index=True, width="stretch")

    chip = STATUS_CHIP.get(o.status, o.status)
    if o.status == Status.PENDING_REVIEW.value and not items:
        chip = "✅ Answered from company policy"
    css = "hc-chip review" if o.status == Status.HUMAN_REVIEW.value else "hc-chip"
    st.markdown(f'<span class="{css}">{chip}</span>', unsafe_allow_html=True)

    refs = r.get("policy_references", [])
    with st.expander("Details and policy sources"):
        details = [ln.lstrip("- ").strip() for ln in plain(r.get("summary", "")).splitlines() if ln.strip()]
        details = [d for d in details if d.strip() != lead.strip() and not d.lower().startswith("from ")
                   and d not in points and not any(d.lower().startswith(li["item"].lower()) for li in items)]
        if r.get("recommendation") and o.status != Status.HUMAN_REVIEW.value:
            st.markdown(f"**Recommendation for the approver:** {plain(r['recommendation'])}")
        if details:
            st.markdown("**What the policy says**")
            st.markdown("\n".join(f"- {d}" for d in details))
        if refs:
            st.markdown("**Based on:** " + " · ".join(policy_name(p) for p in refs))
            shown = set()
            for d in o.state.get("retrieved_docs", []):
                label = f"{d['source']} › {d['section']}"
                if label in refs and label not in shown:
                    shown.add(label)
                    st.caption(f"{policy_name(label)}: " + d["text"].split("\n", 1)[-1].replace("\n", " "))

    if tech():
        render_technical(o)


def render_technical(o: Outcome) -> None:
    r = o.report or {}
    with st.expander("🔧 Technical details"):
        c1, c2, c3 = st.columns(3)
        c1.metric("Status", o.status)
        c2.metric("Department", o.state.get("category") or "-")
        c3.metric("Time", f"{o.elapsed_s:.1f} s")
        st.markdown("**Agent answer (raw)**")
        st.text(r.get("summary", ""))
        if r.get("breakdown"):
            st.markdown("**Rules applied and cross-checks**")
            st.markdown("\n".join(f"- {b}" for b in r["breakdown"]))
        st.markdown("**Routing**")
        st.json(o.state.get("routing", {}))
        st.markdown("**Retrieved chunks**")
        seen = set()
        for d in o.state.get("retrieved_docs", []):
            if d["chunk_id"] not in seen:
                seen.add(d["chunk_id"])
                st.markdown(f"`{d['source']} › {d['section']}` · {d['department']} · relevance {d['score']}")
        st.markdown("**Timing per step**")
        st.dataframe(pd.DataFrame(o.trace)[["label", "ms", "ok"]], hide_index=True, width="stretch")


# ----------------------------------------------------------------------------- chat
def ask(desk: HCloudPolicyDesk, text: str) -> None:
    msgs = st.session_state.messages
    msgs.append({"role": "user", "text": text})
    with st.chat_message("user", avatar=USER_AVATAR):
        st.write(text)
    with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
        pending: Outcome | None = st.session_state.pending
        outcome = (run_with_progress(desk.reply, pending.thread_id, text) if pending is not None
                   else run_with_progress(desk.submit, text))
    st.session_state.pending = outcome if outcome.awaiting_clarification else None
    msgs.append({"role": "assistant", "outcome": outcome, "time": time.strftime("%H:%M")})
    st.rerun()


def welcome() -> str | None:
    st.markdown('<div class="hc-hero"><h1>Hi, how can we help today?</h1>'
                "<p>Ask about leave, expenses and travel, or an IT problem. "
                "I'll check the company policy and prepare an answer for approval.</p></div>",
                unsafe_allow_html=True)
    clicked = None
    cols = st.columns(2)
    for i, (icon, label, prompt) in enumerate(SUGGESTIONS):
        if cols[i % 2].button(f"{icon}  {label}", key=f"sugg{i}", width="stretch"):
            clicked = prompt
    return clicked


def page_chat(desk: HCloudPolicyDesk) -> None:
    msgs = st.session_state.messages
    clicked = None
    if not msgs:
        clicked = welcome()
    else:
        st.markdown('<div class="hc-brand">🗂️ HCloudPolicyDesk <small>HR · Finance · IT</small></div>',
                    unsafe_allow_html=True)
    for m in msgs:
        if m["role"] == "user":
            with st.chat_message("user", avatar=USER_AVATAR):
                st.write(m["text"])
        else:
            with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
                render_answer(m["outcome"])

    placeholder = ("Type your reply…" if st.session_state.pending is not None
                   else "Ask a question about leave, expenses, travel or IT…")
    typed = st.chat_input(placeholder)

    qp = st.query_params   # demo deep link: ?q=<request>&run=1
    if qp.get("q") and qp.get("run") == "1" and not st.session_state.get("deeplink_done"):
        st.session_state.deeplink_done = True
        clicked = qp["q"]

    text = (typed or clicked or "").strip()
    if text:
        ask(desk, text)


@st.dialog("Evaluation", width="large")
def evaluation_dialog(desk: HCloudPolicyDesk) -> None:
    from hcloudpolicydesk.evaluation import run_eval
    st.caption("Runs the labelled test set through the full workflow. Takes several minutes with a real model.")
    dataset = st.selectbox("Dataset", ["test_set", "holdout_set"])
    if st.button("Run evaluation", type="primary"):
        with st.spinner("Evaluating… keep this window open"):
            out = run_eval(dataset, desk=desk)
        s = out["summary"]
        cols = st.columns(5)
        cols[0].metric("Routing", f"{s['routing_accuracy_pct']}%")
        cols[1].metric("Retrieval", f"{s['retrieval_hit_pct']}%")
        cols[2].metric("Answers", f"{s['answer_correct_pct']}%")
        cols[3].metric("Outcomes", f"{s['outcome_correct_pct']}%")
        cols[4].metric("Median time", f"{s['latency_median_s']} s")
        st.dataframe(pd.DataFrame(out["results"]), hide_index=True, width="stretch")


def main() -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    init_state()
    try:
        desk = get_desk()
    except Exception as e:  # noqa: BLE001
        st.error("HCloudPolicyDesk can't start right now. Please contact the help desk.")
        with st.expander("Details for administrators"):
            st.code(f"{e}\n\nCheck that Ollama is reachable ({get_settings().ollama_base_url}) "
                    "and run `hcloudpolicydesk ingest`.")
        st.stop()
    sidebar(desk)
    page_chat(desk)


main()
