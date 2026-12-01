"""Exercises the real Ollama client path (LangChain ChatOllama / OllamaEmbeddings over HTTP) against a mock server."""
import mock_ollama
import pytest

from hcloudpolicydesk.config import Settings
from hcloudpolicydesk.llm import check_ollama
from hcloudpolicydesk.service import HCloudPolicyDesk
from hcloudpolicydesk.vectorstore import build_index


@pytest.fixture(params=["ok", "liar", "slow"])
def ollama_desk(request, tmp_path):
    srv, url = mock_ollama.start(request.param)
    s = Settings(backend="ollama", ollama_base_url=url, chroma_dir=tmp_path / "chroma", llm_timeout_s=1.5,
                 llm_max_retries=0, audit_log_path=tmp_path / "audit.jsonl")
    assert check_ollama(s)["ok"]
    assert build_index(s)["chunks"] >= 20          # embeddings went through /api/embed
    yield request.param, HCloudPolicyDesk(s)
    srv.shutdown()


def test_ollama_path_end_to_end(ollama_desk):
    mode, desk = ollama_desk
    o = desk.submit("Can I claim a 420 dollar hotel for a two-day trip?")
    r = o.report
    assert o.state["category"] == "Finance"
    assert "999" not in r["summary"]                                  # invented figure never reaches the user
    assert any(li["item"] == "Hotel" and li["within_policy"] is False for li in r["line_items"])
    assert any("210 per night" in b or "director approval" in b for b in r["breakdown"] + [r["summary"]])
    if mode == "liar":
        assert any("Grounding guard" in b for b in r["breakdown"])
    if mode == "slow":
        assert o.state["routing"]["llm_error"] and any("Model unavailable" in b for b in r["breakdown"])
