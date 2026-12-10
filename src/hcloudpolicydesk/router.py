"""Supervisor routing: LLM classification + keyword router ensemble, validated against a fixed list.

Why an ensemble: a 1B-parameter model mis-routes a meaningful share of short requests.
Keyword evidence is cheap, transparent and very precise on policy vocabulary, so:
  * vague requests (no specific topic)            -> "unclear" (ask a clarifying question)
  * keywords confident and LLM disagrees          -> keywords win (disagreement is logged)
  * keywords not confident                        -> LLM decides if its label is valid
  * LLM unavailable / invalid label               -> keywords, else "unclear"
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

import yaml

from .agents.prompts import SUPERVISOR_PROMPT, SUPERVISOR_SCHEMA
from .config import Settings, get_settings
from .llm import LLMError, OllamaLLM
from .schemas import Department
from .text_utils import STOPWORDS, tokens

log = logging.getLogger(__name__)

# weight 2 = specific policy vocabulary, weight 1 = weak hint
KEYWORDS: dict[str, dict[str, int]] = {
    "HR": {"vacation": 2, "holiday": 2, "pto": 2, "sick": 2, "parental": 2, "maternity": 2, "paternity": 2,
           "onboard*": 2, "contractor": 2, "new hire": 2, "benefit*": 2, "dental": 2,
           "retirement": 2, "complaint*": 2, "grievance*": 2, "harass*": 2, "leave": 2, "remote work": 2,
           "working hours": 2, "work from home": 2, "working from home": 2, "wfh": 2, "professional development": 2, "hire": 1, "manager": 1, "hours": 1, "salary": 2,
           "carry over": 1, "days off": 2, "unfair": 1},
    "Finance": {"reimburs*": 2, "expense*": 2, "receipt*": 2, "hotel": 2, "mileage": 2, "per diem": 2,
                "meal allowance": 2, "claim*": 2, "airfare": 2, "taxi": 2, "parking": 2, "invoice": 2,
                "purchase": 2, "dinner": 1, "meal": 1, "travel": 1, "trip": 1, "dollar": 1, "$": 1, "cost": 1,
                "flight": 1, "car": 1, "budget": 1},
    "IT Support": {"password*": 2, "vpn": 2, "log in": 2, "login": 2, "locked out": 2, "printer*": 2, "email": 2,
                   "laptop": 2, "software": 2, "wifi": 2, "wi-fi": 2, "multi-factor": 2, "mfa": 2, "install*": 2,
                   "account": 1, "computer": 2, "remote access": 2, "outlook": 2, "teams": 1, "monitor": 1, "offline": 1, "network": 1, "screen": 1, "sign in": 2},
}
GENERIC_WORDS = {"trip", "issue", "problem", "thing", "something", "request", "stuff", "query", "concern", "info",
                 "information", "matter", "regarding", "about", "have", "question", "questions"}

CLARIFY_TEMPLATES = {
    "Finance": ("What would you like to know about it? For example: whether a specific expense is reimbursable "
                "(please include amounts and the number of days/nights), meal or hotel limits, or trip approval."),
    "HR": "Could you say a bit more? For example, is this about leave, onboarding, benefits or working arrangements?",
    "IT Support": "Could you describe the technical problem: which system (email, VPN, printer, software) and what happens?",
    None: ("Could you tell me a bit more about what you need? For example, is it about leave or other HR matters, "
           "a travel or expense claim, or an IT problem - and what exactly would you like to know?"),
}


@dataclass
class RouteDecision:
    category: str
    confidence: str                       # high | medium | low
    keyword_scores: dict[str, int] = field(default_factory=dict)
    llm_label: str | None = None
    llm_reason: str | None = None
    llm_error: str | None = None
    vague: bool = False
    rule: str = ""
    clarification_question: str | None = None

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def _kw_match(word: str, text: str) -> bool:
    """Whole-word match (plural allowed); a trailing '*' means prefix match (e.g. 'reimburs*')."""
    if word.endswith("*"):
        pattern = rf"(?<![a-z]){re.escape(word[:-1])}"
    elif not word[0].isalnum():
        pattern = re.escape(word)
    else:
        pattern = rf"(?<![a-z]){re.escape(word)}(?:s|es)?(?![a-z])"
    return re.search(pattern, text) is not None


def keyword_scores(text: str) -> tuple[dict[str, int], int]:
    low = text.lower()
    scores, strong = {}, 0
    for dept, words in KEYWORDS.items():
        s = 0
        for w, wt in words.items():
            if _kw_match(w, low):
                s += wt
                strong += wt == 2
        scores[dept] = s
    return scores, strong


def is_vague(text: str, strong_hits: int) -> bool:
    if strong_hits:
        return False
    content = [t for t in tokens(text) if t not in STOPWORDS and t not in GENERIC_WORDS and len(t) > 2]
    return len(content) < 2


def route(request: str, llm: OllamaLLM | None) -> RouteDecision:
    scores, strong = keyword_scores(request)
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    (kw_top, kw_score), (_, kw_second) = ranked[0], ranked[1]
    kw_confident = kw_score >= 2 and kw_score - kw_second >= 2
    vague = is_vague(request, strong)

    llm_label = llm_reason = llm_err = None
    if llm is not None and not vague:
        try:
            out = llm.complete_json(SUPERVISOR_PROMPT, f"Request: {request}", SUPERVISOR_SCHEMA)
            parsed = Department.parse(out.get("category"))
            llm_reason = str(out.get("reason", ""))[:200]
            if parsed is None:
                llm_err = f"invalid category {out.get('category')!r}"
            else:
                llm_label = parsed.value
        except LLMError as e:
            llm_err = str(e)

    def decision(cat: str, conf: str, rule: str) -> RouteDecision:
        q = None
        if cat == Department.UNCLEAR.value:
            hint = kw_top if kw_score > 0 else None
            q = CLARIFY_TEMPLATES[hint]
        return RouteDecision(cat, conf, scores, llm_label, llm_reason, llm_err, vague, rule, q)

    if vague:
        return decision("unclear", "high", "vague request: no specific topic")
    if kw_confident:
        if llm_label in (None, kw_top):
            return decision(kw_top, "high", "keywords confident" + (" + LLM agrees" if llm_label else ""))
        return decision(kw_top, "medium", f"keywords confident; overrode LLM ({llm_label})")
    if llm_label and llm_label != "unclear":
        conf = "medium" if scores.get(llm_label, 0) > 0 else "low"
        return decision(llm_label, conf, "LLM decision (keywords not confident)")
    if kw_score > 0 and kw_score > kw_second:
        return decision(kw_top, "low", "weak keyword evidence")
    return decision("unclear", "low", "no reliable signal")


# ----------------------------------------------------------------- escalation rules
@dataclass
class EscalationHit:
    kind: str           # sensitive | out_of_scope | approval
    name: str
    reason: str
    department: str | None = None


def load_escalation_rules(settings: Settings | None = None) -> dict:
    settings = settings or get_settings()
    with open(settings.escalation_rules_path) as f:
        return yaml.safe_load(f) or {}


def check_escalation(request: str, rules: dict) -> list[EscalationHit]:
    low = f" {request.lower()} "
    hits: list[EscalationHit] = []
    for kind, key in (("sensitive", "sensitive_topics"), ("out_of_scope", "out_of_scope_topics")):
        for rule in rules.get(key, []):
            if any(m.lower() in low for m in rule.get("match", [])):
                hits.append(EscalationHit(kind, rule["name"], rule["reason"], rule.get("department")))
    if any(re.search(re.escape(p), low) for p in rules.get("approval_phrases", [])):
        hits.append(EscalationHit("approval", "Approval request",
                                  "I can't approve requests myself; an approver has to make that decision."))
    return hits
