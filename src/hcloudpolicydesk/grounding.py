"""Grounding guard: no number may appear in an answer unless it appears in the evidence.

Evidence = retrieved policy text + the employee's own request + values computed by the
deterministic tools. Anything else is treated as an invented limit and rejected.
"""
from __future__ import annotations

from .text_utils import extract_numbers

ALWAYS_ALLOWED = {0.0, 1.0}


def _close(a: float, b: float) -> bool:
    return abs(a - b) < 0.005


def unsupported_numbers(answer: str, evidence_texts: list[str], extra_values: list[float] | None = None) -> list[float]:
    allowed: list[float] = list(ALWAYS_ALLOWED) + list(extra_values or [])
    for t in evidence_texts:
        allowed.extend(extract_numbers(t))
    bad = []
    for n in extract_numbers(answer):
        if not any(_close(n, a) for a in allowed):
            bad.append(n)
    return sorted(set(bad))
