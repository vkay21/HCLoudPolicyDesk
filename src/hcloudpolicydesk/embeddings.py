"""Embedding backends.

* ``NomicOllamaEmbeddings`` - nomic-embed-text served by Ollama. nomic is trained with task
  prefixes ("search_document: " / "search_query: "); adding them measurably improves retrieval.
* ``HashingEmbeddings`` - deterministic bag-of-words hashing vectors (with domain synonyms).
  No model needed: used for tests, CI and offline demos.
"""
from __future__ import annotations

import hashlib
import math

from langchain_core.embeddings import Embeddings

from .config import Settings, get_settings
from .text_utils import salient_terms


class NomicOllamaEmbeddings(Embeddings):
    def __init__(self, settings: Settings):
        from langchain_ollama import OllamaEmbeddings

        self._inner = OllamaEmbeddings(model=settings.embedding_model, base_url=settings.ollama_base_url)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._inner.embed_documents([f"search_document: {t}" for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._inner.embed_query(f"search_query: {text}")


class HashingEmbeddings(Embeddings):
    def __init__(self, dim: int = 768):
        self.dim = dim

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for term in salient_terms(text, expand=True):
            h = int(hashlib.md5(term.encode()).hexdigest(), 16)
            vec[h % self.dim] += 1.0 if (h >> 8) & 1 else -1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


def get_embeddings(settings: Settings | None = None) -> Embeddings:
    settings = settings or get_settings()
    if settings.backend == "offline":
        return HashingEmbeddings()
    return NomicOllamaEmbeddings(settings)
