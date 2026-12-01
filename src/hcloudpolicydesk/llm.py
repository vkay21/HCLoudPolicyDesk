"""Generation model client (Ollama) with timeouts, retries and tolerant JSON parsing.

``get_llm()`` returns ``None`` in offline mode. Every caller has a deterministic path for
that case, and the same path is used as a fallback when Ollama times out or returns junk,
so the workflow never stalls on the model.
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

import httpx

from .config import Settings, get_settings

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


class LLMTimeout(LLMError):
    pass


def parse_json_loose(text: str) -> dict:
    """Parse the first JSON object in a model response (models sometimes add prose or fences)."""
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        raise LLMError(f"No JSON object in model output: {text[:200]!r}")
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise LLMError(f"Invalid JSON from model: {e}") from e


class OllamaLLM:
    def __init__(self, settings: Settings):
        from langchain_ollama import ChatOllama

        self.settings = settings
        self._make = lambda fmt: ChatOllama(
            model=settings.generation_model,
            base_url=settings.ollama_base_url,
            temperature=settings.temperature,
            num_ctx=settings.num_ctx,
            format=fmt,
            client_kwargs={"timeout": settings.llm_timeout_s},
        )

    def complete_json(self, system: str, user: str, schema: dict | None = None) -> dict:
        """Call the model with structured output; retries on timeout / bad JSON."""
        llm = self._make(schema or "json")
        last_err: Exception | None = None
        for attempt in range(self.settings.llm_max_retries + 1):
            t0 = time.perf_counter()
            try:
                msg = llm.invoke([("system", system), ("human", user)])
                log.debug("LLM call %.1fs", time.perf_counter() - t0)
                return parse_json_loose(str(msg.content))
            except (httpx.TimeoutException, TimeoutError) as e:
                last_err = LLMTimeout(f"Model timed out after {self.settings.llm_timeout_s:.0f}s")
                log.warning("LLM timeout (attempt %d): %s", attempt + 1, e)
            except LLMError as e:
                last_err = e
                log.warning("LLM bad output (attempt %d): %s", attempt + 1, e)
            except httpx.HTTPError as e:
                raise LLMError(f"Cannot reach Ollama at {self.settings.ollama_base_url}: {e}") from e
        raise last_err or LLMError("Unknown LLM failure")


def check_ollama(settings: Settings | None = None) -> dict[str, Any]:
    """Health check used by the UI sidebar and the CLI."""
    settings = settings or get_settings()
    if settings.backend == "offline":
        return {"ok": True, "backend": "offline", "detail": "Deterministic offline backend (no model calls)"}
    try:
        r = httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=5)
        r.raise_for_status()
        names = {m["name"].split(":latest")[0] for m in r.json().get("models", [])}
        wanted = {settings.generation_model.split(":latest")[0], settings.embedding_model.split(":latest")[0]}
        missing = sorted(w for w in wanted if w not in names)
        return {"ok": not missing, "backend": "ollama", "url": settings.ollama_base_url,
                "models": sorted(names), "missing": missing,
                "detail": "ready" if not missing else f"missing models: {', '.join(missing)}"}
    except Exception as e:  # noqa: BLE001 - surface any connectivity problem to the operator
        return {"ok": False, "backend": "ollama", "url": settings.ollama_base_url, "detail": str(e)}


def get_llm(settings: Settings | None = None) -> OllamaLLM | None:
    settings = settings or get_settings()
    return None if settings.backend == "offline" else OllamaLLM(settings)
