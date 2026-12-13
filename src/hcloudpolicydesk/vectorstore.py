"""ChromaDB knowledge base + per-department hybrid retriever."""
from __future__ import annotations

import logging

from chromadb.errors import NotFoundError
from langchain_chroma import Chroma
from langchain_core.documents import Document

from .config import Settings, get_settings
from .embeddings import get_embeddings
from .ingest import load_policy_chunks
from .schemas import SourceRef
from .text_utils import overlap_score

log = logging.getLogger(__name__)


def _collection_name(settings: Settings) -> str:
    # Separate collections per backend: vectors from different embedding models are not comparable.
    return f"{settings.collection_name}_{settings.backend}"


def open_store(settings: Settings | None = None) -> Chroma:
    settings = settings or get_settings()
    return Chroma(
        collection_name=_collection_name(settings),
        embedding_function=get_embeddings(settings),
        persist_directory=str(settings.chroma_dir),
        collection_metadata={"hnsw:space": "cosine"},
    )


def build_index(settings: Settings | None = None, reset: bool = True) -> dict:
    """(Re)build the vector index from the policy PDFs. Idempotent: chunk IDs are stable."""
    settings = settings or get_settings()
    store = open_store(settings)
    if reset:
        # Empty the collection in place instead of dropping it: the collection keeps its ID, so other
        # processes or cached handles (e.g. a second app window) stay valid.
        existing = store.get(include=[])["ids"]
        if existing:
            store.delete(ids=existing)
    chunks = load_policy_chunks(settings)
    store.add_texts(
        texts=[c.text for c in chunks],
        metadatas=[c.metadata for c in chunks],
        ids=[c.id for c in chunks],
    )
    _RETRIEVERS.clear()
    by_dept: dict[str, int] = {}
    for c in chunks:
        by_dept[c.metadata["department"]] = by_dept.get(c.metadata["department"], 0) + 1
    log.info("Indexed %d chunks: %s", len(chunks), by_dept)
    return {"chunks": len(chunks), "by_department": by_dept, "collection": _collection_name(settings)}


class DepartmentRetriever:
    """Vector search filtered to one department, re-ranked with lexical overlap.

    Hybrid scoring protects against a weak embedding model: exact policy terms
    (e.g. "parking", "mileage") still surface even when cosine similarity is noisy.
    """

    def __init__(self, store: Chroma, settings: Settings):
        self.store = store
        self.settings = settings

    def _reopen(self) -> None:
        log.warning("Vector store handle went stale (collection recreated elsewhere) - reopening")
        self.store = open_store(self.settings)

    def count(self) -> int:
        try:
            return self.store._collection.count()
        except NotFoundError:
            self._reopen()
            return self.store._collection.count()

    def retrieve(self, query: str, department: str, k: int | None = None) -> list[SourceRef]:
        k = k or self.settings.top_k
        try:
            hits: list[tuple[Document, float]] = self.store.similarity_search_with_relevance_scores(
                query, k=k * 2, filter={"department": department}
            )
        except NotFoundError:
            self._reopen()
            hits = self.store.similarity_search_with_relevance_scores(
                query, k=k * 2, filter={"department": department}
            )
        ranked = []
        for doc, vec_score in hits:
            lex = overlap_score(query, doc.page_content)
            ranked.append((0.6 * max(vec_score, 0.0) + 0.4 * lex, doc))
        ranked.sort(key=lambda x: x[0], reverse=True)
        return [
            SourceRef(
                source=d.metadata["source"], section=d.metadata["section"], department=d.metadata["department"],
                chunk_id=str(d.id or d.metadata.get("section")), score=round(s, 3), text=d.page_content,
            )
            for s, d in ranked[:k]
        ]


_RETRIEVERS: dict[tuple, DepartmentRetriever] = {}


def get_retriever(settings: Settings | None = None) -> DepartmentRetriever:
    settings = settings or get_settings()
    key = (settings.backend, str(settings.chroma_dir), settings.collection_name)
    if key not in _RETRIEVERS:
        retriever = DepartmentRetriever(open_store(settings), settings)
        if retriever.count() == 0:
            log.warning("Knowledge base empty - building index now")
            build_index(settings)
            retriever = DepartmentRetriever(open_store(settings), settings)
        _RETRIEVERS[key] = retriever
    return _RETRIEVERS[key]
