"""Small, dependency-free text helpers shared by retrieval, routing and guardrails."""
from __future__ import annotations

import re

STOPWORDS = {"a", "an", "the", "and", "or", "but", "if", "of", "to", "in", "on", "at", "for", "from", "by", "with", "without", "about", "into", "over", "under", "is", "are", "was", "were", "be", "been", "being", "do", "does", "did", "have", "has", "had", "i", "me", "my", "we", "our", "you", "your", "it", "its", "this", "that", "these", "those", "can", "could", "would", "should", "will", "shall", "may", "might", "must", "not", "no", "yes", "what", "which", "who", "whom", "how", "when", "where", "why", "there", "here", "any", "some", "all", "each", "per", "as", "so", "than", "too", "very", "just", "also", "get", "got", "need", "needs", "want", "wants", "please", "thanks", "hi", "hello", "am", "up", "out", "off", "next", "last", "week", "month", "year", "today", "tomorrow", "help", "know", "tell", "question", "ask", "dollar", "dollars", "much", "many", "own"}

# Domain synonyms: map how employees talk -> how the policies are written.
SYNONYMS: dict[str, list[str]] = {
    "mileage": ["kilometer", "vehicle"], "car": ["vehicle"], "drive": ["vehicle"], "driving": ["vehicle"],
    "km": ["kilometer"], "hotel": ["accommodation", "night"], "lodging": ["accommodation", "hotel"],
    "taxi": ["rideshare", "receipt"], "uber": ["rideshare", "taxi"], "lyft": ["rideshare", "taxi"],
    "dinner": ["meal"], "lunch": ["meal"], "breakfast": ["meal"], "food": ["meal"],
    "holiday": ["vacation"], "pto": ["vacation"], "annual": ["vacation"], "leave": ["vacation", "sick"],
    "ill": ["sick"], "doctor": ["sick"], "maternity": ["parental"], "paternity": ["parental"],
    "login": ["sign", "password", "account"], "log": ["sign", "account"], "locked": ["lock", "account"],
    "password": ["reset", "portal"], "printing": ["printer"], "print": ["printer"],
    "contractor": ["onboarding", "agreement"], "hire": ["onboarding"], "onboard": ["onboarding"],
    "fine": ["fines", "ticket"], "ticket": ["fines", "parking"], "reimbursed": ["reimbursable"],
    "reimburse": ["reimbursable"], "claim": ["reimbursable", "claims"], "wfh": ["remote"],
    "install": ["software", "installation"], "installed": ["software", "installation"],
    "sign": ["approval"], "approve": ["approval"], "approves": ["approval", "approved"], "outlook": ["email"],
    "home": ["remote"], "laptop": ["equipment", "software"], "vpn": ["remote", "connect"],
}


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\x7f", " ")).strip()


def stem(word: str) -> str:
    """Tiny suffix stripper; good enough for overlap scoring on short policy text."""
    w = word.lower()
    for suf in ("ations", "ation", "ments", "ment", "ings", "ing", "ies", "ied", "ers", "er", "ed", "es", "s", "ly"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-zA-Z][a-zA-Z\-']+", text.lower())


def salient_terms(text: str, expand: bool = True) -> set[str]:
    """Content words of a request (stemmed), optionally expanded with domain synonyms."""
    out: set[str] = set()
    for t in tokens(text):
        if t in STOPWORDS or len(t) < 3:
            continue
        out.add(stem(t))
        if expand:
            for s in SYNONYMS.get(t, []):
                out.add(stem(s))
    return out


def term_set(text: str) -> set[str]:
    return {stem(t) for t in tokens(text) if t not in STOPWORDS}


def overlap_score(query: str, passage: str) -> float:
    """Share of the query's (unexpanded) content words that the passage covers, counting synonyms as hits."""
    passage_terms = term_set(passage)
    raw = [t for t in tokens(query) if t not in STOPWORDS and len(t) >= 3]
    if not raw:
        return 0.0
    hits = 0
    for t in raw:
        cands = {stem(t)} | {stem(s) for s in SYNONYMS.get(t, [])}
        if cands & passage_terms:
            hits += 1
    return hits / len(raw)


_NUM_RE = re.compile(r"(?<![\w.])\$?\s?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(?![\w])")


def extract_numbers(text: str) -> list[float]:
    """All numeric values in a text (handles 1,000 / 0.61 / $420)."""
    vals = []
    for m in _NUM_RE.finditer(text):
        whole = m.group(1).replace(",", "")
        frac = m.group(2)
        vals.append(float(f"{whole}.{frac}") if frac else float(whole))
    return vals


WORD_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "a": 1, "an": 1, "single": 1,
}


def word_or_int(s: str) -> int | None:
    s = s.lower()
    if s.isdigit():
        return int(s)
    return WORD_NUMBERS.get(s)


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [p.strip(" -•\x7f") for p in parts if len(p.strip(" -•\x7f")) > 3]
