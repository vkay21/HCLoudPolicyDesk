"""Domain types and the shared LangGraph state."""
from __future__ import annotations

import operator
from enum import Enum
from typing import Annotated, Any, TypedDict

from pydantic import BaseModel, Field


class Department(str, Enum):
    HR = "HR"
    FINANCE = "Finance"
    IT = "IT Support"
    UNCLEAR = "unclear"

    @classmethod
    def specialists(cls) -> list[Department]:
        return [cls.HR, cls.FINANCE, cls.IT]

    @classmethod
    def parse(cls, value: Any) -> Department | None:
        """Validate a free-text label against the fixed list. Returns None if invalid."""
        if value is None:
            return None
        v = str(value).strip().lower().replace("_", " ")
        aliases = {
            "hr": cls.HR, "human resources": cls.HR,
            "finance": cls.FINANCE, "financial": cls.FINANCE, "expenses": cls.FINANCE,
            "it": cls.IT, "it support": cls.IT, "information technology": cls.IT, "itsupport": cls.IT,
            "unclear": cls.UNCLEAR, "unknown": cls.UNCLEAR, "none": cls.UNCLEAR,
        }
        return aliases.get(v)


class Status(str, Enum):
    PENDING_REVIEW = "Pending review"            # normal outcome: a human approves the recommendation
    NEEDS_CLARIFICATION = "Awaiting clarification"
    HUMAN_REVIEW = "Flagged for human review"    # policy can't answer / sensitive / guardrail tripped
    ERROR = "Error"


class SourceRef(BaseModel):
    source: str
    section: str
    department: str
    chunk_id: str
    score: float | None = None
    text: str = ""

    @property
    def label(self) -> str:
        return f"{self.source} › {self.section}"


class LineItem(BaseModel):
    """One checked line of an expense claim."""
    item: str
    claimed: float
    limit: float | None = None
    unit: str = ""
    within_policy: bool | None = None  # None = could not be determined from policy
    note: str = ""
    source: str | None = None


class Finding(BaseModel):
    """Structured output every specialist returns to the Supervisor."""
    agent: str
    answer: str
    applied_rules: list[str] = Field(default_factory=list)
    line_items: list[LineItem] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)
    covered: bool = True
    missing_info: list[str] = Field(default_factory=list)
    needs_human_review: bool = False
    review_reasons: list[str] = Field(default_factory=list)
    used_fallback: bool = False


class FinalReport(BaseModel):
    request: str
    department: str
    summary: str
    breakdown: list[str] = Field(default_factory=list)
    line_items: list[LineItem] = Field(default_factory=list)
    policy_references: list[str] = Field(default_factory=list)
    recommendation: str
    status: Status
    review_reasons: list[str] = Field(default_factory=list)
    clarification_question: str | None = None


class GraphState(TypedDict, total=False):
    """Shared state that every node reads from and writes to."""
    request_id: str
    user_request: str                 # the request as currently understood (incl. clarifications)
    original_request: str
    clarifications: list[str]
    category: str                     # HR | Finance | IT Support | unclear
    routing: dict                     # router diagnostics (llm vote, keyword scores, confidence)
    assigned_agent: str
    retrieved_docs: list[dict]        # reset on every clarification round
    agent_findings: list[dict]
    escalations: list[dict]
    missing_info: list[str]
    needs_human_review: bool
    review_reasons: list[str]
    clarification_question: str | None
    clarification_rounds: int
    final_report: dict
    errors: Annotated[list[str], operator.add]
    trace: Annotated[list[dict], operator.add]   # per-node timing for the UI / audit log
