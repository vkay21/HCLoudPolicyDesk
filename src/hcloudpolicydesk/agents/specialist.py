"""Specialist agent: retrieve (own department only) -> calculate -> generate -> verify."""
from __future__ import annotations

import logging
import re
from collections.abc import Callable

from ..config import Settings, get_settings
from ..grounding import unsupported_numbers
from ..llm import LLMError, OllamaLLM
from ..schemas import Finding, SourceRef
from ..text_utils import extract_numbers, overlap_score, split_sentences
from ..tools import (
    ToolResult,
    _money,
    check_approval_level,
    check_expense_claim,
    check_non_reimbursable,
    check_receipt_question,
    check_vacation_entitlement,
    parse_claim,
)
from ..vectorstore import DepartmentRetriever
from .prompts import CROSSCHECK_PREFIX, SPECIALIST_PROMPTS, SPECIALIST_SCHEMA

log = logging.getLogger(__name__)

Tool = Callable[[str, list[SourceRef]], ToolResult]

ELIGIBILITY_TERMS = re.compile(r"\b(contractor|intern|part[- ]time|probation|new hire|on leave|parental leave|"
                               r"full[- ]time|employee)s?\b", re.IGNORECASE)

DEPARTMENT_TOOLS: dict[str, list[Tool]] = {
    "HR": [check_vacation_entitlement],
    "Finance": [check_expense_claim, check_non_reimbursable, check_receipt_question, check_approval_level],
    "IT Support": [],
}


def _merge(results: list[ToolResult]) -> ToolResult:
    out = ToolResult()
    for r in results:
        out.line_items += r.line_items
        out.notes += [n for n in r.notes if n not in out.notes]
        out.missing_info += [m for m in r.missing_info if m not in out.missing_info]
        out.needs_director_approval |= r.needs_director_approval
        out.total = r.total if r.total is not None else out.total
    return out


def _body(doc: SourceRef) -> str:
    """Chunk text without its "<Document> - <Section>" header line."""
    return doc.text.split("\n", 1)[1] if "\n" in doc.text else doc.text


class SpecialistAgent:
    def __init__(self, department: str, retriever: DepartmentRetriever, llm: OllamaLLM | None,
                 settings: Settings | None = None):
        self.department = department
        self.name = f"{department} Agent"
        self.retriever = retriever
        self.llm = llm
        self.settings = settings or get_settings()
        self.system_prompt = SPECIALIST_PROMPTS[department]
        self.tools = DEPARTMENT_TOOLS[department]

    # ------------------------------------------------------------------ public
    def run(self, request: str, crosscheck: bool = False) -> Finding:
        focus = request
        if crosscheck:
            # Only the eligibility aspect matters to HR (e.g. "contractor", "on leave"), not the expense details.
            terms = ELIGIBILITY_TERMS.findall(request)
            focus = " ".join(terms) if terms else "eligibility"
        query = focus if not crosscheck else f"{focus} eligibility"
        docs = self.retriever.retrieve(query, self.department)
        if docs and self.department == "Finance" and not crosscheck and parse_claim(request)["items"]:
            # A claim with line items also needs the receipt and approval-limit rules.
            seen = {d.chunk_id for d in docs}
            docs += [d for d in self.retriever.retrieve("itemized receipts approval limits manager director claim",
                                                        "Finance", k=2) if d.chunk_id not in seen]
        if not docs:
            return Finding(agent=self.name, answer=f"No {self.department} policy documents could be retrieved.",
                           covered=False, needs_human_review=True,
                           review_reasons=[f"Empty retrieval result for {self.department}"])

        tool = _merge([t(request, docs) for t in self.tools]) if not crosscheck else ToolResult()
        coverage = overlap_score(focus, " ".join(d.text for d in docs[:2]))
        covered = tool.used or coverage >= self.settings.coverage_threshold
        log.info("%s coverage=%.2f tool_used=%s", self.name, coverage, tool.used)

        if not covered:
            return self._not_covered(docs, crosscheck)

        extractive = self._extractive_answer(focus, docs, tool)
        answer, rules, guard_notes, used_fallback = extractive, [], [], self.llm is None
        if self.llm is not None:
            try:
                answer, rules, llm_covered = self._generate(request, docs, tool, crosscheck)
                if not llm_covered and coverage < 0.75 and not tool.used:
                    return self._not_covered(docs, crosscheck)
                bad = unsupported_numbers(
                    answer + " " + " ".join(rules),
                    [d.text for d in docs] + [request] + tool.notes + [li.note for li in tool.line_items],
                    extra_values=self._tool_values(tool),
                )
                issue = self._quality_issue(answer, docs)
                if bad:
                    guard_notes.append(f"Grounding guard: model answer contained figures not in policy "
                                       f"({', '.join(f'{b:g}' for b in bad)}); replaced with extractive answer.")
                    answer, rules, used_fallback = extractive, [], True
                elif issue:
                    guard_notes.append(f"Quality check: model answer was {issue}; replaced with extractive answer.")
                    answer, rules, used_fallback = extractive, [], True
                elif self.department == "IT Support":
                    # Procedures must be exact: always include the guide's own steps after the model's summary.
                    answer = f"{answer}\n{extractive}"
            except LLMError as e:
                guard_notes.append(f"Model unavailable ({e}); used extractive answer from policy text.")
                used_fallback = True

        return Finding(
            agent=self.name, answer=answer, applied_rules=tool.notes + [r for r in rules if r not in tool.notes] + guard_notes,
            line_items=tool.line_items, sources=docs, covered=True, missing_info=tool.missing_info,
            used_fallback=used_fallback,
        )

    # ----------------------------------------------------------------- helpers
    def _not_covered(self, docs: list[SourceRef], crosscheck: bool) -> Finding:
        related = ", ".join(dict.fromkeys(d.label for d in docs[:2]))
        if crosscheck:
            msg = "HR policy does not state an eligibility rule for this travel request."
            reason = "Travel eligibility could not be confirmed from HR policy"
        else:
            msg = (f"The {self.department} policies do not cover this request. "
                   f"Closest sections checked: {related}.")
            reason = f"None of our {self.department} policies cover this request"
        return Finding(agent=self.name, answer=msg, sources=docs[:2], covered=False,
                       needs_human_review=True, review_reasons=[reason])

    @staticmethod
    def _quality_issue(answer: str, docs: list[SourceRef]) -> str | None:
        """Reject answers that are useless even if they contain no invented numbers (e.g. just "No")."""
        words = re.findall(r"[A-Za-z]+", answer)
        if len(words) < 6:
            return f"too short ({answer.strip()[:40]!r})"
        if overlap_score(answer, " ".join(d.text for d in docs)) < 0.25:
            return "not based on the policy text"
        return None

    @staticmethod
    def _tool_values(tool: ToolResult) -> list[float]:
        vals: list[float] = []
        for li in tool.line_items:
            vals += [li.claimed] + ([li.limit] if li.limit is not None else []) + extract_numbers(li.note + li.unit)
        if tool.total is not None:
            vals.append(tool.total)
        return vals

    def _extractive_answer(self, request: str, docs: list[SourceRef], tool: ToolResult) -> str:
        """Grounded-by-construction answer assembled from policy sentences (and tool results)."""
        lines: list[str] = []
        for li in tool.line_items:
            mark = {True: "within policy", False: "OVER LIMIT", None: "needs info"}[li.within_policy]
            lines.append(f"- {li.item} {_money(li.claimed)} dollars: {mark}. {li.note}")
        lines += [f"- {n}" for n in tool.notes]

        top = docs[0]
        if self.department == "IT Support":
            # Troubleshooting: give the whole matched procedure, it is short and ordered.
            lines.append(f"From {top.label}:")
            lines += [f"  {ln}" if ln.startswith("-") else f"- {ln}" for ln in _body(top).splitlines()]
            lines += self._related_sentence(request, docs)
        elif not tool.line_items and len(_body(top)) <= 600:
            # Short policy section: quote the best-matching section in full - it is the evidence.
            for ln in _body(top).splitlines():
                lines.append(f"{ln if ln.startswith('-') else '- ' + ln} [{top.label}]")
            lines += self._related_sentence(request, docs)
        else:
            scored = []
            item_sources = {li.source for li in tool.line_items if li.source}
            pool = [d for d in docs if d.label in item_sources] if item_sources else docs[:3]
            for d in pool:
                for s in split_sentences(_body(d)):
                    if s.endswith(":"):        # list lead-in without its bullets reads as a fragment
                        continue
                    sc = overlap_score(request, s)
                    if sc > 0:
                        scored.append((sc, s, d.label))
            scored.sort(key=lambda x: x[0], reverse=True)
            seen = set()
            budget = 2 if lines else 3
            best = scored[0][0] if scored else 0
            for sc, s, label in scored:
                if s in seen or any(s in ln for ln in lines):
                    continue
                if seen and (sc < 0.25 or sc < 0.6 * best):
                    break
                seen.add(s)
                lines.append(f"- {s} [{label}]")
                if len(seen) >= budget:
                    break
        return "\n".join(lines)

    @staticmethod
    def _related_sentence(request: str, docs: list[SourceRef]) -> list[str]:
        """One strongly related sentence from another retrieved section (e.g. account lockout rules)."""
        for d in docs[1:3]:
            best = max(((overlap_score(request, s), s) for s in split_sentences(_body(d))), default=(0, ""))
            if best[0] >= 0.5:
                return [f"- {best[1]} [{d.label}]"]
        return []

    def _generate(self, request: str, docs: list[SourceRef], tool: ToolResult, crosscheck: bool):
        excerpts = "\n\n".join(f"[S{i + 1}] ({d.label})\n{_body(d)}" for i, d in enumerate(docs))
        calc = ""
        if tool.used:
            items = [f"- {li.item}: claimed {li.claimed:g}; {li.note}" for li in tool.line_items]
            calc = "\n\nVerified calculations (repeat these conclusions, do not recompute):\n" + "\n".join(
                items + [f"- {n}" for n in tool.notes])
        user = (f"{CROSSCHECK_PREFIX if crosscheck else 'Employee request: '}{request}\n\n"
                f"Policy excerpts:\n{excerpts}{calc}\n\n"
                'Return JSON with keys "answer" (string), "applied_rules" (list of strings, each ending with its [S#] '
                'citation) and "covered" (true/false).')
        out = self.llm.complete_json(self.system_prompt, user, SPECIALIST_SCHEMA)
        answer = str(out.get("answer", "")).strip()
        if not answer:
            raise LLMError("Empty answer from model")
        rules = [str(r) for r in out.get("applied_rules", []) if str(r).strip()][:6]
        # Translate [S#] citations to human-readable source labels.
        for i, d in enumerate(docs):
            answer = answer.replace(f"[S{i + 1}]", f"[{d.label}]")
            rules = [r.replace(f"[S{i + 1}]", f"[{d.label}]") for r in rules]
        return answer, rules, bool(out.get("covered", True))


def build_specialists(retriever: DepartmentRetriever, llm: OllamaLLM | None,
                      settings: Settings | None = None) -> dict[str, SpecialistAgent]:
    return {d: SpecialistAgent(d, retriever, llm, settings) for d in ("HR", "Finance", "IT Support")}
