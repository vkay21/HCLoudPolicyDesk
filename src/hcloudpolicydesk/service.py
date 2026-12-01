"""Application service: the single entry point used by the UI, CLI and evaluation."""
from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from langgraph.types import Command

from .config import Settings, get_settings
from .graph import Workflow
from .schemas import Status

log = logging.getLogger(__name__)

StepCallback = Callable[[str, dict], None]


@dataclass
class Outcome:
    thread_id: str
    status: str
    report: dict | None
    question: str | None
    state: dict
    elapsed_s: float
    trace: list[dict] = field(default_factory=list)

    @property
    def awaiting_clarification(self) -> bool:
        return self.status == Status.NEEDS_CLARIFICATION.value


class HCloudPolicyDesk:
    def __init__(self, settings: Settings | None = None, workflow: Workflow | None = None):
        self.settings = settings or get_settings()
        self.workflow = workflow or Workflow(self.settings)

    def submit(self, request: str, thread_id: str | None = None, on_step: StepCallback | None = None) -> Outcome:
        thread_id = thread_id or uuid.uuid4().hex[:12]
        return self._run({"user_request": request, "request_id": thread_id}, thread_id, on_step)

    def reply(self, thread_id: str, answer: str, on_step: StepCallback | None = None) -> Outcome:
        """Resume a paused run with the employee's answer to the clarifying question."""
        return self._run(Command(resume=answer), thread_id, on_step)

    # ---------------------------------------------------------------- internal
    def _run(self, payload, thread_id: str, on_step: StepCallback | None) -> Outcome:
        config = {"configurable": {"thread_id": thread_id}}
        t0 = time.perf_counter()
        for chunk in self.workflow.graph.stream(payload, config, stream_mode="updates"):
            for node, update in chunk.items():
                if node.startswith("__") or on_step is None:
                    continue
                on_step(node, update or {})
        elapsed = time.perf_counter() - t0
        snap = self.workflow.graph.get_state(config)
        values = dict(snap.values)
        interrupts = [i for t in snap.tasks for i in getattr(t, "interrupts", ())]
        if interrupts:
            question = interrupts[0].value.get("question")
            outcome = Outcome(thread_id, Status.NEEDS_CLARIFICATION.value, None, question, values, elapsed,
                              values.get("trace", []))
        else:
            report = values.get("final_report")
            status = report["status"] if report else Status.ERROR.value
            outcome = Outcome(thread_id, status, report, None, values, elapsed, values.get("trace", []))
        self._audit(outcome)
        return outcome

    def _audit(self, o: Outcome) -> None:
        """Append-only JSONL audit trail: who asked what, where it went, what was recommended."""
        try:
            path = Path(self.settings.audit_log_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "thread_id": o.thread_id, "status": o.status,
                   "request": o.state.get("user_request"), "category": o.state.get("category"),
                   "routing_rule": (o.state.get("routing") or {}).get("rule"), "question": o.question,
                   "recommendation": (o.report or {}).get("recommendation"),
                   "review_reasons": (o.report or {}).get("review_reasons"),
                   "elapsed_s": round(o.elapsed_s, 3), "errors": o.state.get("errors", [])}
            with path.open("a") as f:
                f.write(json.dumps(rec) + "\n")
        except OSError as e:
            log.warning("Audit log write failed: %s", e)
