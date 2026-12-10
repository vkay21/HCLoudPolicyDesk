"""End-to-end workflow tests (LangGraph) for the offline backend and a misbehaving fake LLM."""
import pytest

from hcloudpolicydesk.graph import Workflow, needs_hr_crosscheck
from hcloudpolicydesk.llm import LLMError, LLMTimeout
from hcloudpolicydesk.service import HCloudPolicyDesk


@pytest.fixture
def desk(settings, retriever):
    return HCloudPolicyDesk(settings, Workflow(settings, retriever=retriever, llm=None))


def desk_with(settings, retriever, llm):
    wf = Workflow(settings, retriever=retriever)
    wf.llm = llm
    for agent in wf.agents.values():
        agent.llm = llm
    return HCloudPolicyDesk(settings, wf)


# ---------------------------------------------------------------- the five demo scenarios
def test_hr_question(desk):
    o = desk.submit("How many vacation days do I get after two years?")
    assert o.status == "Pending review" and o.state["category"] == "HR"
    assert "15 paid vacation days" in o.report["summary"]
    assert "HR_Policy.pdf › Vacation leave" in o.report["policy_references"]


def test_expense_reimbursement_with_clarification(desk):
    o = desk.submit("Can my travel claim be reimbursed: 420 dollars hotel, 110 dollars meals, 85 dollars transport?")
    assert o.awaiting_clarification and "how many nights you stayed" in o.question
    o = desk.reply(o.thread_id, "It was a 2-day trip, 2 nights in a standard location.")
    assert o.status == "Pending review"
    items = {li["item"]: li for li in o.report["line_items"]}
    assert items["Hotel"]["within_policy"] is False      # 210/night > 200
    assert items["Meals"]["within_policy"] is True       # 55/day <= 75
    assert "director approval" in o.report["recommendation"]


def test_it_troubleshooting(desk):
    o = desk.submit("I cannot log in to the VPN from home.")
    assert o.state["category"] == "IT Support" and "Restart the VPN client" in o.report["summary"]


def test_unclear_request_asks_then_routes(desk):
    o = desk.submit("I have a question about my trip next month.")
    assert o.awaiting_clarification and o.state["category"] == "unclear"
    o = desk.reply(o.thread_id, "What is the daily meal allowance?")
    assert o.state["category"] == "Finance" and "75 dollars" in o.report["summary"]


def test_unanswerable_request_is_flagged(desk):
    o = desk.submit("Can you approve my 9,000 dollar purchase of new servers?")
    assert o.status == "Flagged for human review"
    assert any("procurement" in r.lower() for r in o.report["review_reasons"])


def test_complaint_routes_to_hr_and_is_flagged(desk):
    o = desk.submit("My manager treats me unfairly and I want to file a formal complaint.")
    assert o.state["category"] == "HR" and o.status == "Flagged for human review"


# ---------------------------------------------------------------- loop cap & cross-check
def test_clarification_loop_is_capped(desk):
    o = desk.submit("I have a question about my trip next month.")
    o = desk.reply(o.thread_id, "not sure")
    assert not o.awaiting_clarification and o.status == "Flagged for human review"


def test_hr_crosscheck_for_travel_eligibility(desk):
    assert needs_hr_crosscheck("Is a contractor eligible to claim a hotel on a business trip?")
    assert not needs_hr_crosscheck("Can I claim a hotel?")
    o = desk.submit("Is a contractor eligible to claim a 420 dollar hotel for a two-day trip?")
    nodes = [t["node"] for t in o.trace]
    assert "hr_crosscheck" in nodes
    assert any(f["agent"] == "HR Agent (cross-check)" for f in o.state["agent_findings"])


def test_empty_request_is_handled(desk):
    o = desk.submit("   ")
    assert o.status == "Flagged for human review" and o.state["errors"]


def test_audit_log_written(desk, settings):
    desk.submit("The shared printer is offline.")
    assert settings.audit_log_path.exists() and "printer" in settings.audit_log_path.read_text()


# ---------------------------------------------------------------- LLM path: guardrails hold
def test_invented_limit_is_rejected(settings, retriever, fake_llm_cls):
    liar = fake_llm_cls(classify="Finance", answer={
        "answer": "Hotels are reimbursed up to 350 dollars per night [S1].", "applied_rules": [], "covered": True})
    o = desk_with(settings, retriever, liar).submit("What is the hotel limit per night?")
    summary = o.report["summary"]
    assert "350" not in summary and "200 dollars per night" in summary
    assert any("Grounding guard" in b for b in o.report["breakdown"])


def test_grounded_llm_answer_is_kept_and_citations_resolved(settings, retriever, fake_llm_cls):
    good = fake_llm_cls(classify="Finance", answer={
        "answer": "Mileage is reimbursed at 0.61 dollars per kilometer [S1].",
        "applied_rules": ["Personal vehicle: 0.61 dollars per kilometer [S1]"], "covered": True})
    o = desk_with(settings, retriever, good).submit("What mileage rate applies to driving my own car?")
    assert o.report["summary"].startswith("Mileage is reimbursed at 0.61")
    assert "[Travel_Policy.pdf › Transportation]" in o.report["summary"]


@pytest.mark.parametrize("err", [LLMTimeout("timed out"), LLMError("bad json")])
def test_model_failure_falls_back(settings, retriever, fake_llm_cls, err):
    o = desk_with(settings, retriever, fake_llm_cls(classify=err, answer=err)).submit(
        "Can I carry over unused sick days?")
    assert o.state["category"] == "HR" and o.status == "Pending review"
    assert "5 unused sick days" in o.report["summary"]
    assert o.state["routing"]["llm_error"]


@pytest.mark.parametrize("bad_answer", ["No", "I like turtles and sunny weather on weekends very much."])
def test_useless_model_answer_is_replaced(settings, retriever, fake_llm_cls, bad_answer):
    llm = fake_llm_cls(classify="IT Support", answer={"answer": bad_answer, "applied_rules": [], "covered": True})
    o = desk_with(settings, retriever, llm).submit("I cannot log in to the VPN from home.")
    assert "Restart the VPN client" in o.report["summary"]
    assert any("Quality check" in b for b in o.report["breakdown"])


def test_good_it_answer_keeps_official_steps(settings, retriever, fake_llm_cls):
    llm = fake_llm_cls(classify="IT Support", answer={
        "answer": "Open the VPN client, sign in with your company credentials and approve the multi-factor prompt.",
        "applied_rules": [], "covered": True})
    o = desk_with(settings, retriever, llm).submit("I cannot log in to the VPN from home.")
    assert o.report["summary"].startswith("Open the VPN client")
    assert "Restart the VPN client" in o.report["summary"]
