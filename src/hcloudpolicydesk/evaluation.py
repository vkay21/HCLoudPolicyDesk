"""Evaluation harness: routing accuracy, retrieval quality, answer correctness, outcome handling, latency."""
from __future__ import annotations

import csv
import statistics
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .config import PROJECT_ROOT
from .schemas import Status
from .service import HCloudPolicyDesk

EVAL_DIR = PROJECT_ROOT / "data" / "eval"


@dataclass
class CaseResult:
    id: str
    request: str
    expected_route: str
    routed_to: str
    routing_correct: bool
    expected_outcome: str
    outcome: str
    outcome_correct: bool
    retrieval_hit: bool | None
    answer_hit: bool | None
    status: str
    latency_s: float
    routing_rule: str
    notes: str = ""


def _contains_all(text: str, needles: str) -> bool | None:
    parts = [p.strip().lower() for p in needles.split("|") if p.strip()]
    if not parts:
        return None
    t = text.lower()
    return all(p in t for p in parts)


def run_case(desk: HCloudPolicyDesk, row: dict) -> CaseResult:
    t0 = time.perf_counter()
    o = desk.submit(row["request"])
    first_category = o.state.get("category", "")
    first_rule = (o.state.get("routing") or {}).get("rule", "")
    if o.awaiting_clarification:
        outcome = "clarify"
        if row.get("clarification_reply"):
            o = desk.reply(o.thread_id, row["clarification_reply"])
    elif o.status == Status.HUMAN_REVIEW.value:
        outcome = "human_review"
    elif o.status == Status.PENDING_REVIEW.value:
        outcome = "answer"
    else:
        outcome = "error"
    latency = time.perf_counter() - t0

    retrieved = " ".join(d.get("text", "") for d in o.state.get("retrieved_docs", []))
    report = o.report or {}
    answer_text = " ".join([report.get("summary", "")] + report.get("breakdown", []) +
                           [li.get("note", "") for li in report.get("line_items", [])])
    return CaseResult(
        id=row["id"], request=row["request"], expected_route=row["expected_route"], routed_to=first_category,
        routing_correct=first_category == row["expected_route"], expected_outcome=row["expected_outcome"],
        outcome=outcome, outcome_correct=outcome == row["expected_outcome"],
        retrieval_hit=_contains_all(retrieved, row.get("retrieval_must_contain", "")),
        answer_hit=_contains_all(answer_text, row.get("answer_must_contain", "")),
        status=o.status, latency_s=round(latency, 3), routing_rule=first_rule,
        notes="; ".join(report.get("review_reasons", []))[:200],
    )


def summarize(results: list[CaseResult]) -> dict:
    def pct(vals):
        vals = [v for v in vals if v is not None]
        return round(100 * sum(vals) / len(vals), 1) if vals else None
    lat = [r.latency_s for r in results]
    return {
        "cases": len(results),
        "routing_accuracy_pct": pct([r.routing_correct for r in results]),
        "retrieval_hit_pct": pct([r.retrieval_hit for r in results]),
        "answer_correct_pct": pct([r.answer_hit for r in results]),
        "outcome_correct_pct": pct([r.outcome_correct for r in results]),
        "latency_median_s": round(statistics.median(lat), 3) if lat else None,
        "latency_p95_s": round(sorted(lat)[max(0, int(0.95 * len(lat)) - 1)], 3) if lat else None,
    }


def run_eval(dataset: str = "test_set", desk: HCloudPolicyDesk | None = None, out_dir: Path | None = None) -> dict:
    desk = desk or HCloudPolicyDesk()
    path = EVAL_DIR / f"{dataset}.csv"
    rows = list(csv.DictReader(path.open()))
    results = [run_case(desk, r) for r in rows]
    summary = summarize(results)
    summary["dataset"] = dataset
    summary["backend"] = desk.settings.backend
    summary["model"] = desk.settings.generation_model if desk.settings.backend == "ollama" else "offline"

    out_dir = out_dir or EVAL_DIR / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{dataset}_{summary['backend']}"
    with (out_dir / f"{stem}.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(asdict(results[0]).keys()))
        w.writeheader()
        w.writerows(asdict(r) for r in results)
    (out_dir / f"{stem}.md").write_text(to_markdown(summary, results))
    return {"summary": summary, "results": [asdict(r) for r in results]}


def to_markdown(summary: dict, results: list[CaseResult]) -> str:
    yn = {True: "✅", False: "❌", None: "–"}
    lines = [
        f"# Evaluation: {summary['dataset']} ({summary['backend']}, {summary['model']})", "",
        "| Metric | Value |", "|---|---|",
        f"| Routing accuracy | {summary['routing_accuracy_pct']}% |",
        f"| Retrieval contains answer | {summary['retrieval_hit_pct']}% |",
        f"| Answer contains expected facts | {summary['answer_correct_pct']}% |",
        f"| Correct outcome (answer / clarify / human review) | {summary['outcome_correct_pct']}% |",
        f"| Median latency | {summary['latency_median_s']} s |",
        f"| p95 latency | {summary['latency_p95_s']} s |", "",
        "| ID | Request | Expected | Routed | Outcome | Retrieval | Answer | Latency (s) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(f"| {r.id} | {r.request} | {r.expected_route} | {r.routed_to} {yn[r.routing_correct]} | "
                     f"{r.outcome} {yn[r.outcome_correct]} | {yn[r.retrieval_hit]} | {yn[r.answer_hit]} | {r.latency_s} |")
    return "\n".join(lines) + "\n"
