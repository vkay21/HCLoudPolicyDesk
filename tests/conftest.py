import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hcloudpolicydesk.config import Settings
from hcloudpolicydesk.llm import LLMError, LLMTimeout
from hcloudpolicydesk.vectorstore import build_index, get_retriever


@pytest.fixture(scope="session")
def settings(tmp_path_factory) -> Settings:
    tmp = tmp_path_factory.mktemp("pd")
    return Settings(backend="offline", chroma_dir=tmp / "chroma", audit_log_path=tmp / "audit.jsonl")


@pytest.fixture(scope="session")
def retriever(settings):
    build_index(settings)
    return get_retriever(settings)


class FakeLLM:
    """Stands in for Ollama. ``script`` maps a substring of the user prompt to a response or exception."""

    def __init__(self, classify: str = "HR", answer: dict | Exception | None = None):
        self.classify = classify
        self.answer = answer
        self.calls: list[str] = []

    def complete_json(self, system: str, user: str, schema=None) -> dict:
        self.calls.append(user)
        if "Classify the employee request" in system:
            if isinstance(self.classify, Exception):
                raise self.classify
            return {"category": self.classify, "reason": "test"}
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer or {"answer": "See policy [S1].", "applied_rules": ["Rule [S1]"], "covered": True}


@pytest.fixture
def fake_llm_cls():
    return FakeLLM


__all__ = ["LLMError", "LLMTimeout"]
