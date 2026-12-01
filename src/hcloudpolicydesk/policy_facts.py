"""Extract numeric policy rules from *retrieved* policy text.

This is how we enforce "every number comes from the policy documents": the calculators
in ``tools.py`` never hard-code a limit - they only use values found here, and every value
carries the source it was read from. If a pattern isn't found, the limit is reported missing.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .schemas import SourceRef
from .text_utils import normalize


@dataclass
class PolicyFact:
    name: str
    value: float
    unit: str
    source: str          # "Travel_Policy.pdf › Accommodation"
    evidence: str        # the sentence the value was read from
    extra: tuple = ()


_N = r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)"

PATTERNS: list[tuple[str, str, str]] = [
    ("hotel_standard_per_night", rf"up to {_N} dollars per night in standard locations", "per night"),
    ("hotel_major_city_per_night", rf"up to {_N} dollars per night in major cities", "per night"),
    ("meal_daily_allowance", rf"daily meal allowance of {_N} dollars", "per day"),
    ("meal_receipt_threshold", rf"receipt is required for any single meal over {_N} dollars", "per meal"),
    ("receipt_threshold", rf"receipts? for any expense over {_N} dollars", "per expense"),
    ("client_meal_per_attendee", rf"up to {_N} dollars per attendee", "per attendee"),
    ("mileage_rate", rf"reimbursed at {_N} dollars per kilometer", "per km"),
    ("manager_approval_max", rf"claims up to {_N} dollars require manager approval", "per claim"),
    ("claim_deadline_days", rf"within {_N} days of the expense date", "days"),
    ("vacation_days_junior", rf"fewer than (\w+) years of service receive {_N} paid vacation days", "days/year"),
    ("vacation_days_senior", rf"(\w+) or more years of service receive {_N} paid vacation days", "days/year"),
]


def _sentence_containing(text: str, start: int) -> str:
    left = max(text.rfind(".", 0, start), text.rfind("\n", 0, start)) + 1
    right_dot = text.find(".", start)
    right = len(text) if right_dot == -1 else right_dot + 1
    return text[left:right].strip()


def extract_facts(docs: list[SourceRef]) -> dict[str, PolicyFact]:
    facts: dict[str, PolicyFact] = {}
    for d in docs:
        text = normalize(d.text)
        low = text.lower()
        for name, pattern, unit in PATTERNS:
            if name in facts:
                continue
            m = re.search(pattern, low)
            if not m:
                continue
            groups = m.groups()
            raw_value = groups[-1]
            extra: tuple = tuple(groups[:-1])
            if name == "hotel_major_city_per_night":
                cities = re.search(r"major cities \(([^)]+)\)", text, re.IGNORECASE)
                extra = tuple(c.strip() for c in cities.group(1).split(",")) if cities else ()
            facts[name] = PolicyFact(
                name=name, value=float(raw_value.replace(",", "")), unit=unit, source=d.label,
                evidence=_sentence_containing(text, m.start()), extra=extra,
            )
    return facts


def find_rule_sentences(docs: list[SourceRef], *keywords: str) -> list[tuple[str, str]]:
    """Sentences (with their source) that mention all given keywords - e.g. ("parking", "not reimbursable")."""
    out = []
    for d in docs:
        for sent in re.split(r"(?<=\.)\s+|\n", normalize_keep_lines(d.text)):
            s = sent.strip(" -")
            if s and all(k in s.lower() for k in keywords):
                out.append((s, d.label))
    return out


def normalize_keep_lines(text: str) -> str:
    return "\n".join(re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines())
