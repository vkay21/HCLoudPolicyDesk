"""Deterministic policy calculators used by the specialist agents.

The LLM is good at language and bad at arithmetic, so line-item checks happen here.
Limits come exclusively from ``policy_facts.extract_facts`` (i.e. from retrieved text).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .policy_facts import PolicyFact, extract_facts, find_rule_sentences
from .schemas import LineItem, SourceRef
from .text_utils import word_or_int

_AMT = r"\$?\s?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d{1,2})?)\s*(?:dollars?|usd|cad|\$)?"
ITEM_ALIASES = {
    "hotel": r"hotel|accommodation|lodging|room",
    "meals": r"meals?|food|per diem|dinners?|lunch(?:es)?|breakfasts?",
    "transport": r"transport(?:ation)?|taxis?|cabs?|uber|lyft|rideshare|train|rail|flights?|airfare|bus|transit",
    "parking": r"parking(?! ticket| fine)",
}


@dataclass
class ToolResult:
    line_items: list[LineItem] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)          # grounded, human-readable findings
    missing_info: list[str] = field(default_factory=list)
    needs_director_approval: bool = False
    total: float | None = None

    @property
    def used(self) -> bool:
        return bool(self.line_items or self.notes or self.missing_info)


def _money(v: float) -> str:
    return f"{v:,.2f}".rstrip("0").rstrip(".") if v % 1 else f"{v:,.0f}"


def _first_count(pattern: str, text: str) -> int | None:
    """First match of pattern whose group is a number or number word ("two-day trip" -> 2)."""
    for m in re.finditer(pattern, text):
        n = word_or_int(m.group(1))
        if n and m.group(1) not in ("a", "an"):
            return n
    return None


def parse_claim(request: str) -> dict:
    low = request.lower()
    items: dict[str, float] = {}
    for item, alias in ITEM_ALIASES.items():
        num = r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d{1,2})?)"
        link = r"\s*(?:bill|cost|costs|of|:|=|was|were|is|at|totall?ing|came to)?\s*"
        m = re.search(rf"{_AMT}\s*(?:for\s+(?:the\s+|a\s+|my\s+)?)?(?:{alias})\b", low) or \
            re.search(rf"\b(?:{alias})\b(?:\s+[a-z]+){{0,3}}?{link}\$\s?{num}", low) or \
            re.search(rf"\b(?:{alias})\b{link}{num}\s*(?:dollars?|usd|cad)\b", low)
        if m:
            items[item] = float(m.group(1).replace(",", ""))
    days = _first_count(r"\b(\w+)[- ]days?\b", low)
    nights = _first_count(r"\b(\w+)[- ]nights?\b", low)
    attendees = _first_count(r"\b(\w+)\s+(?:people|attendees|guests|clients|persons)\b", low)
    km = re.search(r"(\d+(?:\.\d+)?)\s*(?:km|kms|kilometers|kilometres)\b", low)
    cities_mentioned = re.findall(r"\b(toronto|vancouver|montreal|new york|london|ottawa|calgary|boston|chicago)\b", low)
    return {
        "items": items,
        "days": days,
        "nights": nights,
        "attendees": attendees,
        "km": float(km.group(1)) if km else None,
        "city": cities_mentioned[0] if cities_mentioned else None,
        "client": "client" in low,
    }


def check_expense_claim(request: str, docs: list[SourceRef]) -> ToolResult:
    facts = extract_facts(docs)
    claim = parse_claim(request)
    res = ToolResult()
    items = claim["items"]

    # ---- Hotel -------------------------------------------------------------
    if "hotel" in items:
        amount = items["hotel"]
        std, major = facts.get("hotel_standard_per_night"), facts.get("hotel_major_city_per_night")
        if not std:
            res.line_items.append(LineItem(item="Hotel", claimed=amount, note="Hotel limit not found in retrieved policy."))
            res.missing_info.append("hotel nightly limit (not found in policy)")
        else:
            city = claim["city"]
            is_major = bool(city and major and any(city == c.lower() for c in major.extra))
            limit_fact: PolicyFact = major if is_major else std
            nights = claim["nights"] or claim["days"]
            assumption = ""
            if claim["nights"] is None and claim["days"]:
                assumption = f" (assuming {claim['days']} nights for a {claim['days']}-day trip)"
            if nights:
                per_night = amount / nights
                ok = per_night <= limit_fact.value
                note = (f"{_money(amount)} over {nights} night(s) = {_money(per_night)} per night{assumption}; "
                        f"limit is {_money(limit_fact.value)} per night"
                        f"{' in ' + city.title() if is_major else ' in standard locations'}.")
                if not ok:
                    note += " Above the limit: requires director approval and a written justification."
                    res.needs_director_approval = True
                if not is_major and major and not city:
                    note += (f" If the stay was in a major city ({', '.join(major.extra)}), the limit is "
                             f"{_money(major.value)} per night.")
                res.line_items.append(LineItem(item="Hotel", claimed=amount, limit=limit_fact.value * nights,
                                               unit=f"{_money(limit_fact.value)}/night x {nights}", within_policy=ok,
                                               note=note, source=limit_fact.source))
            elif amount <= limit_fact.value:
                res.line_items.append(LineItem(item="Hotel", claimed=amount, limit=limit_fact.value, unit="per night",
                                               within_policy=True, source=limit_fact.source,
                                               note="Within the nightly limit even for a single night."))
            else:
                res.line_items.append(LineItem(item="Hotel", claimed=amount, limit=limit_fact.value, unit="per night",
                                               within_policy=None, source=limit_fact.source,
                                               note="Need the number of nights to compare with the nightly limit."))
                res.missing_info.append("number of hotel nights")

    # ---- Meals -------------------------------------------------------------
    if "meals" in items:
        amount = items["meals"]
        if claim["client"]:
            cap = facts.get("client_meal_per_attendee")
            if cap and claim["attendees"]:
                limit = cap.value * claim["attendees"]
                ok = amount <= limit
                res.line_items.append(LineItem(item="Client meal", claimed=amount, limit=limit,
                                               unit=f"{_money(cap.value)}/attendee x {claim['attendees']}",
                                               within_policy=ok, source=cap.source,
                                               note="List all attendee names and the business purpose."))
            elif cap and amount <= cap.value:
                res.line_items.append(LineItem(item="Client meal", claimed=amount, limit=cap.value, unit="per attendee",
                                               within_policy=True, source=cap.source,
                                               note="Within the per-attendee limit even for one attendee."))
            elif cap:
                res.line_items.append(LineItem(item="Client meal", claimed=amount, limit=cap.value, unit="per attendee",
                                               within_policy=None, source=cap.source,
                                               note="Need the number of attendees."))
                res.missing_info.append("number of attendees at the client meal")
        else:
            allowance = facts.get("meal_daily_allowance")
            days = claim["days"] or claim["nights"]
            if not allowance:
                res.missing_info.append("daily meal allowance (not found in policy)")
            elif days:
                limit = allowance.value * days
                ok = amount <= limit
                res.line_items.append(LineItem(item="Meals", claimed=amount, limit=limit,
                                               unit=f"{_money(allowance.value)}/day x {days}", within_policy=ok,
                                               source=allowance.source,
                                               note=f"{_money(amount)} over {days} day(s) = {_money(amount / days)} per day."))
            elif amount <= allowance.value:
                res.line_items.append(LineItem(item="Meals", claimed=amount, limit=allowance.value, unit="per day",
                                               within_policy=True, source=allowance.source,
                                               note="Within the daily allowance even for a single day."))
            else:
                res.line_items.append(LineItem(item="Meals", claimed=amount, limit=allowance.value, unit="per day",
                                               within_policy=None, source=allowance.source,
                                               note="Need the number of travel days to compare with the daily allowance."))
                res.missing_info.append("number of travel days")
        meal_receipt = facts.get("meal_receipt_threshold")
        if meal_receipt:
            res.notes.append(f"An itemized receipt is required for any single meal over "
                             f"{_money(meal_receipt.value)} dollars [{meal_receipt.source}].")

    # ---- Transport / mileage -----------------------------------------------
    receipt = facts.get("receipt_threshold")
    if "transport" in items:
        amount = items["transport"]
        rule = find_rule_sentences(docs, "taxi") or find_rule_sentences(docs, "economy")
        src = rule[0][1] if rule else None
        note = "Reimbursable if reasonable; the policy sets no fixed dollar cap." if rule else \
            "No transportation rule found in retrieved policy."
        if receipt:
            need = amount > receipt.value
            note += (f" Receipt {'required' if need else 'not required'}: receipts are required for expenses over "
                     f"{_money(receipt.value)} dollars [{receipt.source}].")
        res.line_items.append(LineItem(item="Transport", claimed=amount, within_policy=True if rule else None,
                                       note=note, source=src))
    if claim["km"] is not None:
        rate = facts.get("mileage_rate")
        if rate:
            amount = round(claim["km"] * rate.value, 2)
            res.line_items.append(LineItem(item="Mileage", claimed=amount, unit=f"{claim['km']:g} km x {rate.value:g}/km",
                                           within_policy=True, source=rate.source,
                                           note=f"Personal vehicle reimbursed at {rate.value:g} dollars per kilometer."))

    # ---- Totals & approvals ------------------------------------------------
    if res.line_items:
        res.total = round(sum(li.claimed for li in res.line_items), 2)
        mgr = facts.get("manager_approval_max")
        if mgr:
            within = res.total <= mgr.value
            res.notes.append(f"Claim total {_money(res.total)} dollars is {'within' if within else 'above'} the "
                             f"{_money(mgr.value)} dollar manager-approval limit [{mgr.source}].")
        if res.needs_director_approval:
            res.notes.append("At least one line exceeds a policy limit, so director approval and a written "
                             "justification are required.")
    return res


NON_REIMBURSABLE_TRIGGERS = {
    "parking ticket": ("parking", "not reimbursable"), "parking fine": ("parking", "not reimbursable"),
    "traffic": ("traffic", "fines"), "speeding": ("traffic", "fines"), "fine": ("fines",),
    "alcohol": ("alcohol",), "wine": ("alcohol",), "beer": ("alcohol",),
    "personal": ("personal",),
}


def check_non_reimbursable(request: str, docs: list[SourceRef]) -> ToolResult:
    low = request.lower()
    res = ToolResult()
    for trigger, keys in NON_REIMBURSABLE_TRIGGERS.items():
        if trigger in low:
            for sent, src in find_rule_sentences(docs, *keys):
                line = f"{sent} [{src}]"
                if line not in res.notes:
                    res.notes.append(line)
            if res.notes:
                break
    return res


def check_receipt_question(request: str, docs: list[SourceRef]) -> ToolResult:
    res = ToolResult()
    low = request.lower()
    if "receipt" not in low:
        return res
    amounts = _amounts(low)
    facts = extract_facts(docs)
    thr = facts.get("receipt_threshold")
    if thr and amounts:
        a = amounts[0]
        res.notes.append(f"Receipts are required only for expenses over {_money(thr.value)} dollars, so a "
                         f"{_money(a)} dollar expense {'needs' if a > thr.value else 'does not need'} a receipt "
                         f"[{thr.source}].")
    return res


def check_approval_level(request: str, docs: list[SourceRef]) -> ToolResult:
    """'Who approves a 1,500 dollar claim?' -> manager vs director, from the Approval limits section."""
    res = ToolResult()
    low = request.lower()
    if not re.search(r"approv|sign[- ]?off|who (?:needs to|has to|must)", low) or parse_claim(request)["items"]:
        return res
    amounts = _amounts(low)
    mgr = extract_facts(docs).get("manager_approval_max")
    if mgr and amounts:
        a = amounts[0]
        who = "manager approval" if a <= mgr.value else "director approval"
        res.notes.append(f"A {_money(a)} dollar claim requires {who}: claims up to {_money(mgr.value)} dollars require "
                         f"manager approval and claims above that require director approval [{mgr.source}].")
    return res


def _amounts(low: str) -> list[float]:
    out = []
    for m in re.finditer(r"\$\s?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d{1,2})?)|(\d{1,3}(?:,\d{3})+|\d+(?:\.\d{1,2})?)\s*(?:dollars?|usd|cad)\b", low):
        out.append(float((m.group(1) or m.group(2)).replace(",", "")))
    return out


def check_vacation_entitlement(request: str, docs: list[SourceRef]) -> ToolResult:
    res = ToolResult()
    low = request.lower()
    if "vacation" not in low and "holiday" not in low and "pto" not in low:
        return res
    m = re.search(r"\b(\w+)\s+years?\b", low)
    years = word_or_int(m.group(1)) if m else None
    facts = extract_facts(docs)
    jr, sr = facts.get("vacation_days_junior"), facts.get("vacation_days_senior")
    if not (jr and sr):
        return res
    threshold = word_or_int(str(jr.extra[0])) if jr.extra else None
    if years is None or threshold is None:
        res.notes.append(f"{jr.evidence} [{jr.source}]")
        res.missing_info.append("years of service")
        return res
    fact = jr if years < threshold else sr
    res.notes.append(f"With {years} years of service ({'fewer than' if years < threshold else 'at least'} "
                     f"{jr.extra[0]} years), you receive {_money(fact.value)} paid vacation days per year [{fact.source}].")
    return res
