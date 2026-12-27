"""Document ingestion: split text, embed it and store the chunks (Task 009).

Composes the existing pieces rather than duplicating them: chunking
(:mod:`app.services.chunking`), embedding + storage
(:class:`app.services.vector_store.VectorStore`, which itself uses Ollama and the
Qdrant client). Each chunk is stored with a ``document_id`` payload so all the
chunks of one document can be counted and deleted together.

Partial failures are rolled back: if embedding or storage fails midway, the
chunks already written for this document are deleted before the error is
re-raised, so a failed ingestion does not leave a half-written document behind.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from app.config import Settings, get_settings
from app.services.chunking import chunk_text
from app.services.ollama import OllamaError
from app.services.qdrant import QdrantError
from app.services.vector_store import VectorStore

logger = logging.getLogger(__name__)

# Payload key that groups the chunks of one document.
DOCUMENT_ID_KEY = "document_id"


@dataclass(frozen=True)
class IngestionResult:
    """Summary of one document ingestion."""

    document_id: str
    chunks: int
    point_ids: list[str]


class IngestionService:
    """Ingest documents (chunk -> embed -> store) into the vector store."""

    def __init__(self, *, settings: Settings, vector_store: VectorStore) -> None:
        self._settings = settings
        self._store = vector_store

    @property
    def settings(self) -> Settings:
        return self._settings

    async def ingest(
        self,
        *,
        text: str,
        document_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> IngestionResult:
        """Chunk ``text``, embed each chunk and store them under one document id.

        Args:
            text: The document text to ingest.
            document_id: Optional caller-supplied id; a UUID is generated when
                omitted (or blank).
            metadata: Optional payload copied onto every chunk. The reserved
                keys ``document_id``, ``chunk_index``, ``chunk_count`` and
                ``text`` always win over caller-supplied values.

        Returns:
            An :class:`IngestionResult` with the document id, chunk count and
            the stored point ids in chunk order.

        Raises:
            ValueError: if ``text`` is empty or whitespace only.
            OllamaError: if an embedding call fails (already-stored chunks are
                rolled back first).
            QdrantError: if Qdrant is unreachable or rejects a write (already
                stored chunks are rolled back first).
        """
        chunks = chunk_text(
            text,
            chunk_size=self._settings.chunk_size,
            overlap=self._settings.chunk_overlap,
        )
        if not chunks:
            raise ValueError("text must contain at least one non-whitespace character")

        resolved_id = (document_id or "").strip() or str(uuid4())
        base_metadata = dict(metadata or {})
        chunk_total = len(chunks)

        stored: list[str] = []
        try:
            for index, chunk in enumerate(chunks):
                payload = dict(base_metadata)
                payload.update(
                    {
                        DOCUMENT_ID_KEY: resolved_id,
                        "chunk_index": index,
                        "chunk_count": chunk_total,
                        "text": chunk,
                    }
                )
                stored.append(await self._store.upsert_text(chunk, metadata=payload))
        except (OllamaError, QdrantError):
            await self._rollback(resolved_id, stored)
            raise

        logger.info(
            "Ingested document %s as %d chunk(s)", resolved_id, chunk_total
        )
        return IngestionResult(
            document_id=resolved_id, chunks=chunk_total, point_ids=stored
        )

    async def delete_document(self, document_id: str) -> int:
        """Delete every chunk of ``document_id``; return the number removed."""
        return await self._store.delete_by_metadata(DOCUMENT_ID_KEY, document_id)

    async def _rollback(self, document_id: str, point_ids: list[str]) -> None:
        """Best-effort removal of chunks written before a mid-ingestion failure."""
        if not point_ids:
            return
        try:
            await self._store.delete(point_ids)
        except QdrantError as exc:
            logger.warning(
                "Ingestion rollback failed for document %s: %s", document_id, exc
            )


def build_ingestion_service(
    *, settings: Settings | None = None, vector_store: VectorStore
) -> IngestionService:
    """Assemble an :class:`IngestionService` from shared dependencies."""
    return IngestionService(
        settings=settings or get_settings(), vector_store=vector_store
    )
