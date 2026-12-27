"""Semantic retrieval over stored document chunks (Task 010, RAG).

Sits between the vector store and the RAG service: it embeds a natural-language
question (reusing :func:`app.services.ollama.generate_embedding` via
:meth:`VectorStore.search`) and turns the closest Qdrant hits into typed
:class:`RetrievedChunk` records carrying text, document id, chunk index, score
and any caller metadata. No generation happens here.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from app.config import Settings, get_settings
from app.services.qdrant import ScoredPoint
from app.services.vector_store import DOCUMENT_ID_KEY, VectorStore

logger = logging.getLogger(__name__)

# Payload keys owned by the ingestion pipeline; everything else is caller
# metadata and is surfaced separately from the reserved fields.
_RESERVED_KEYS = frozenset({DOCUMENT_ID_KEY, "chunk_index", "chunk_count", "text"})


@dataclass(frozen=True)
class RetrievedChunk:
    """One retrieved document chunk with its similarity score and provenance."""

    point_id: str | int
    score: float
    text: str
    document_id: str | None
    chunk_index: int | None
    metadata: dict[str, Any] = field(default_factory=dict)


class RetrievalService:
    """Embed a question and return the most relevant stored chunks."""

    def __init__(self, *, settings: Settings, vector_store: VectorStore) -> None:
        self._settings = settings
        self._store = vector_store

    @property
    def settings(self) -> Settings:
        return self._settings

    async def retrieve(
        self,
        question: str,
        *,
        top_k: int | None = None,
        document_id: str | None = None,
    ) -> list[RetrievedChunk]:
        """Return up to ``top_k`` chunks most similar to ``question``.

        Chunks whose cosine similarity is below ``settings.rag_min_score`` are
        discarded, so an unrelated question (whose nearest chunks are all weak)
        yields no chunks rather than being grounded in noise. A floor of ``0.0``
        disables the filter and returns every retrieved chunk.

        Args:
            question: Natural-language question (non-empty).
            top_k: Maximum number of chunks; defaults to ``settings.rag_top_k``.
            document_id: Optional document id restricting the search to that
                document's chunks.

        Raises:
            ValueError: if ``question`` is empty/whitespace or ``top_k`` < 1.
            OllamaError: if embedding the question fails.
            QdrantError: if the search request fails.
        """
        if not question or not question.strip():
            raise ValueError("question must be a non-empty string")
        limit = self._settings.rag_top_k if top_k is None else top_k
        if limit < 1:
            raise ValueError("top_k must be >= 1")

        hits = await self._store.search(question, limit=limit, document_id=document_id)
        chunks = [self._to_chunk(hit) for hit in hits]
        return self._apply_relevance_floor(chunks)

    def _apply_relevance_floor(
        self, chunks: list[RetrievedChunk]
    ) -> list[RetrievedChunk]:
        """Drop chunks scoring below ``settings.rag_min_score`` (0.0 disables)."""
        floor = self._settings.rag_min_score
        if floor <= 0.0:
            return chunks
        return [chunk for chunk in chunks if chunk.score >= floor]

    @staticmethod
    def _to_chunk(hit: ScoredPoint) -> RetrievedChunk:
        payload = hit.payload or {}
        metadata = {k: v for k, v in payload.items() if k not in _RESERVED_KEYS}
        return RetrievedChunk(
            point_id=hit.id,
            score=hit.score,
            text=str(payload.get("text", "")),
            document_id=payload.get(DOCUMENT_ID_KEY),
            chunk_index=payload.get("chunk_index"),
            metadata=metadata,
        )


def build_retrieval_service(
    *, settings: Settings | None = None, vector_store: VectorStore
) -> RetrievalService:
    """Assemble a :class:`RetrievalService` from shared dependencies."""
    return RetrievalService(
        settings=settings or get_settings(), vector_store=vector_store
    )
