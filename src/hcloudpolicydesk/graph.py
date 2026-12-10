"""LangGraph orchestration.

    intake -> supervisor --(HR)--------> hr_agent ----------------------> consolidate -> END
                         --(Finance)---> finance_agent --(eligibility?)-> hr_crosscheck -> consolidate
                         --(IT)--------> it_agent -----------------------> consolidate
                         --(unclear)---> clarify --(employee answers)--> supervisor
    consolidate --(missing info & rounds left)--> clarify

``clarify`` uses LangGraph's ``interrupt``: the run pauses, the UI shows the question, and the
run resumes with the employee's answer (``Command(resume=...)``). Rounds are capped.
"""
from __future__ import annotations

import functools
import logging
import re
import time
import uuid
from collections.abc import Callable

from langgraph.checkpoint.memory import MemorySaver
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .agents.specialist import SpecialistAgent, build_specialists
from .config import Settings, get_settings
from .llm import OllamaLLM, get_llm
from .router import check_escalation, load_escalation_rules, route
from .schemas import Department, FinalReport, Finding, GraphState, Status
from .tools import _money
from .vectorstore import DepartmentRetriever, get_retriever

log = logging.getLogger(__name__)

MAX_REQUEST_CHARS = 2000
CROSSCHECK_TRAVEL = re.compile(r"\b(travel\w*|trip|hotel|flight|conference|business trip)\b", re.IGNORECASE)
CROSSCHECK_ELIGIBILITY = re.compile(
    r"\b(eligib\w*|entitled|allowed|contractor|intern|part[- ]time|probation|new hire|on leave|parental leave|"
    r"first week|just started)\b", re.IGNORECASE)

NODE_LABELS = {
    "intake": "Validating request",
    "supervisor": "Supervisor: classifying and routing",
    "hr_agent": "HR agent: retrieving HR policy and analysing",
    "finance_agent": "Finance agent: retrieving travel & expense policy and checking limits",
    "it_agent": "IT Support agent: retrieving IT guide",
    "hr_crosscheck": "HR agent: eligibility cross-check for Finance",
    "clarify": "Supervisor: asking a clarifying question",
    "consolidate": "Supervisor: consolidating findings and deciding status",
}
AGENT_NODE = {"HR": "hr_agent", "Finance": "finance_agent", "IT Support": "it_agent"}


# How to ask for each missing detail in plain language.
MISSING_PHRASES = {
    "number of hotel nights": "how many nights you stayed",
    "number of travel days": "how many days the trip lasted",
    "number of attendees at the client meal": "how many people attended the meal",
    "years of service": "how many years you've worked at HCloud",
}


def friendly_question(missing: list[str]) -> str:
    parts = [MISSING_PHRASES.get(m, m) for m in missing]
    ask = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    return f"Happy to check that for you. Could you tell me {ask}?"


def needs_hr_crosscheck(request: str) -> bool:
    return bool(CROSSCHECK_TRAVEL.search(request) and CROSSCHECK_ELIGIBILITY.search(request))


def _timed(name: str, fn: Callable[[GraphState], dict]) -> Callable[[GraphState], dict]:
    """Adds per-node timing to the trace and turns unexpected exceptions into a flagged state."""
    @functools.wraps(fn)
    def wrapper(state: GraphState) -> dict:
        t0 = time.perf_counter()
        try:
            out = fn(state) or {}
            ok, err = True, None
        except GraphBubbleUp:      # interrupts must propagate to LangGraph
            raise
        except Exception as e:
            log.exception("Node %s failed", name)
            ok, err = False, f"{name}: {type(e).__name__}: {e}"
            out = {"errors": [err], "needs_human_review": True,
                   "review_reasons": list(state.get("review_reasons", [])) + [f"System error in {name}"]}
        out["trace"] = [{"node": name, "label": NODE_LABELS.get(name, name),
                         "ms": round((time.perf_counter() - t0) * 1000), "ok": ok, "error": err}]
        return out
    return wrapper


class Workflow:
    def __init__(self, settings: Settings | None = None, retriever: DepartmentRetriever | None = None,
                 llm: OllamaLLM | None = None, checkpointer=None):
        self.settings = settings or get_settings()
        self.retriever = retriever or get_retriever(self.settings)
        self.llm = llm if llm is not None else get_llm(self.settings)
        self.agents: dict[str, SpecialistAgent] = build_specialists(self.retriever, self.llm, self.settings)
        self.escalation_rules = load_escalation_rules(self.settings)
        self.graph = self._build().compile(checkpointer=checkpointer or MemorySaver())

    # ------------------------------------------------------------------ nodes
    def intake(self, state: GraphState) -> dict:
        req = re.sub(r"\s+", " ", (state.get("user_request") or "")).strip()[:MAX_REQUEST_CHARS]
        if not req:
            raise ValueError("Empty request")
        return {"request_id": state.get("request_id") or uuid.uuid4().hex[:12], "user_request": req,
                "original_request": state.get("original_request") or req, "clarifications": [],
                "clarification_rounds": 0, "agent_findings": [], "retrieved_docs": [], "missing_info": [],
                "needs_human_review": False, "review_reasons": [], "clarification_question": None}

    def supervisor(self, state: GraphState) -> dict:
        decision = route(state["user_request"], self.llm)
        hits = check_escalation(state["user_request"], self.escalation_rules)
        category = decision.category
        if category == Department.UNCLEAR.value:
            hinted = [h.department for h in hits if h.department]
            if hinted:
                category = hinted[0]
        return {
            "category": category,
            "assigned_agent": f"{category} Agent" if category != "unclear" else "Supervisor",
            "routing": decision.as_dict(),
            "escalations": [h.__dict__ for h in hits],
            "clarification_question": decision.clarification_question if category == "unclear" else None,
        }

    def _specialist(self, dept: str, crosscheck: bool = False) -> Callable[[GraphState], dict]:
        def node(state: GraphState) -> dict:
            finding: Finding = self.agents[dept].run(state["user_request"], crosscheck=crosscheck)
            if crosscheck:
                finding.agent = "HR Agent (cross-check)"
            return {
                "agent_findings": list(state.get("agent_findings", [])) + [finding.model_dump()],
                "retrieved_docs": list(state.get("retrieved_docs", [])) + [s.model_dump() for s in finding.sources],
            }
        return node

    def clarify(self, state: GraphState) -> dict:
        question = state.get("clarification_question") or "Could you add more detail to your request?"
        answer = interrupt({"question": question, "round": state.get("clarification_rounds", 0) + 1})
        answer = re.sub(r"\s+", " ", str(answer or "")).strip()[:MAX_REQUEST_CHARS]
        clar = list(state.get("clarifications", [])) + [answer]
        return {
            "clarifications": clar,
            "user_request": f"{state['original_request']} {' '.join(clar)}".strip(),
            "clarification_rounds": state.get("clarification_rounds", 0) + 1,
            "agent_findings": [], "retrieved_docs": [], "missing_info": [],
            "clarification_question": None,
        }

    def consolidate(self, state: GraphState) -> dict:
        findings = [Finding(**f) for f in state.get("agent_findings", [])]
        category = state.get("category") or Department.UNCLEAR.value
        rounds = state.get("clarification_rounds", 0)
        reasons: list[str] = list(state.get("review_reasons", []))
        for h in state.get("escalations", []):
            reasons.append(f"{h['name']}: {h['reason']}")
        for f in findings:
            reasons += [r for r in f.review_reasons if r not in reasons]
        if state.get("errors"):
            reasons.append("A system error occurred while processing")
        if category == "unclear" and not state.get("errors"):
            reasons.append("Request still unclear after clarification")

        missing = list(dict.fromkeys(m for f in findings for m in f.missing_info))
        can_ask = rounds < self.settings.max_clarification_rounds
        if missing and can_ask and not reasons:
            return {"missing_info": missing, "clarification_question": friendly_question(missing)}
        if missing and not can_ask:
            reasons.append("Required details still missing: " + ", ".join(missing))

        needs_review = bool(reasons)
        report = self._build_report(state, findings, category, missing, reasons, needs_review)
        return {"missing_info": missing, "needs_human_review": needs_review, "review_reasons": reasons,
                "clarification_question": None, "final_report": report.model_dump(mode="json")}

    # --------------------------------------------------------------- report
    def _build_report(self, state, findings, category, missing, reasons, needs_review) -> FinalReport:
        primary = findings[0] if findings else None
        summary = primary.answer if primary else "The request could not be matched to a department."
        breakdown: list[str] = []
        for f in findings:
            if f is not primary:
                breakdown.append(f"{f.agent}: {f.answer}")
            breakdown += [r for r in f.applied_rules if r not in breakdown and r not in summary]
        # Reference only the sections the findings actually cite (all retrieved chunks stay in retrieved_docs).
        cited_text = " ".join([f.answer for f in findings] + [r for f in findings for r in f.applied_rules] +
                              [li.source or "" for f in findings for li in f.line_items])
        refs = list(dict.fromkeys(s.label for f in findings for s in f.sources if s.label in cited_text))
        if not refs:
            refs = list(dict.fromkeys(f.sources[0].label for f in findings if f.sources))
        line_items = [li for f in findings for li in f.line_items]

        team = f"the {category} team" if category in AGENT_NODE else "the help desk"
        if state.get("errors"):
            rec = f"System error - route this request to {team} for manual handling."
        elif needs_review:
            rec = f"Escalate to {team} for human review. " + (
                "Policy guidance above can support the reviewer." if any(f.covered for f in findings) else
                "The policies in the knowledge base do not answer this request.")
        elif line_items:
            over = [li.item for li in line_items if li.within_policy is False]
            unknown = [li.item for li in line_items if li.within_policy is None]
            total = sum(li.claimed for li in line_items)
            if over:
                one = len(over) == 1
                rec = (f"Approve the lines within policy. {', '.join(over)} exceed{'s' if one else ''} the "
                       f"policy limit and need{'s' if one else ''} director approval with a written justification.")
            elif unknown:
                rec = f"Collect the missing details for {', '.join(unknown)} before approval."
            else:
                rec = f"All lines are within policy (total {_money(total)} dollars). Forward to the approver."
        elif category == "IT Support":
            rec = "Send the troubleshooting steps to the employee; if unresolved, open an IT help desk ticket."
        else:
            rec = f"Send the {category} policy guidance above to the employee."

        return FinalReport(
            request=state.get("user_request", ""), department=category, summary=summary, breakdown=breakdown,
            line_items=line_items, policy_references=refs, recommendation=rec,
            status=Status.HUMAN_REVIEW if needs_review else Status.PENDING_REVIEW, review_reasons=reasons,
        )

    # --------------------------------------------------------------- routing
    def _after_supervisor(self, state: GraphState) -> str:
        cat = state.get("category")
        if cat in AGENT_NODE:
            return AGENT_NODE[cat]
        if cat == "unclear" and state.get("clarification_rounds", 0) < self.settings.max_clarification_rounds:
            return "clarify"
        return "consolidate"

    def _after_finance(self, state: GraphState) -> str:
        return "hr_crosscheck" if needs_hr_crosscheck(state["user_request"]) else "consolidate"

    @staticmethod
    def _after_consolidate(state: GraphState) -> str:
        return "clarify" if state.get("clarification_question") and not state.get("final_report") else END

    def _build(self) -> StateGraph:
        g = StateGraph(GraphState)
        g.add_node("intake", _timed("intake", self.intake))
        g.add_node("supervisor", _timed("supervisor", self.supervisor))
        g.add_node("hr_agent", _timed("hr_agent", self._specialist("HR")))
        g.add_node("finance_agent", _timed("finance_agent", self._specialist("Finance")))
        g.add_node("it_agent", _timed("it_agent", self._specialist("IT Support")))
        g.add_node("hr_crosscheck", _timed("hr_crosscheck", self._specialist("HR", crosscheck=True)))
        g.add_node("clarify", _timed("clarify", self.clarify))
        g.add_node("consolidate", _timed("consolidate", self.consolidate))

        g.add_edge(START, "intake")
        g.add_conditional_edges("intake", lambda s: "consolidate" if s.get("errors") else "supervisor",
                                ["supervisor", "consolidate"])
        g.add_conditional_edges("supervisor", self._after_supervisor,
                                ["hr_agent", "finance_agent", "it_agent", "clarify", "consolidate"])
        g.add_conditional_edges("finance_agent", self._after_finance, ["hr_crosscheck", "consolidate"])
        g.add_edge("hr_agent", "consolidate")
        g.add_edge("it_agent", "consolidate")
        g.add_edge("hr_crosscheck", "consolidate")
        g.add_edge("clarify", "supervisor")
        g.add_conditional_edges("consolidate", self._after_consolidate, ["clarify", END])
        return g
