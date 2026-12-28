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
from app.services.metadata import MetadataRecorder
from app.services.ollama import OllamaError
from app.services.qdrant import QdrantError
from app.services.vector_store import DOCUMENT_ID_KEY, VectorStore

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class IngestionResult:
    """Summary of one document ingestion."""

    document_id: str
    chunks: int
    point_ids: list[str]


class IngestionService:
    """Ingest documents (chunk -> embed -> store) into the vector store."""

    def __init__(
        self,
        *,
        settings: Settings,
        vector_store: VectorStore,
        metadata_recorder: MetadataRecorder | None = None,
    ) -> None:
        self._settings = settings
        self._store = vector_store
        # Best-effort PostgreSQL catalogue writer. Defaults to a disabled
        # recorder, so an installation without ``database_url`` behaves exactly
        # as before and no caller has to branch on ``None``.
        self._recorder = metadata_recorder or MetadataRecorder(None)

    @property
    def settings(self) -> Settings:
        return self._settings

    async def ingest(
        self,
        *,
        text: str,
        document_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        source_type: str = "text",
        source_uri: str | None = None,
    ) -> IngestionResult:
        """Chunk ``text``, embed each chunk and store them under one document id.

        Args:
            text: The document text to ingest.
            document_id: Optional caller-supplied id; a UUID is generated when
                omitted (or blank).
            metadata: Optional payload copied onto every chunk. The reserved
                keys ``document_id``, ``chunk_index``, ``chunk_count`` and
                ``text`` always win over caller-supplied values.
            source_type: Provenance recorded in the metadata catalogue
                (``text`` / ``upload`` / ``url`` / ``github``).
            source_uri: Optional source reference recorded in the catalogue
                (filename, URL or repository URL).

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
        # The chunks are safely stored, so record the catalogue row. Recording is
        # best-effort: it never raises and can never fail an ingestion that the
        # vector store has already accepted (see MetadataRecorder).
        await self._recorder.record_document(
            resolved_id,
            source_type=source_type,
            source_uri=source_uri,
            chunk_count=chunk_total,
        )
        return IngestionResult(
            document_id=resolved_id, chunks=chunk_total, point_ids=stored
        )

    async def delete_document(self, document_id: str) -> int:
        """Delete every chunk of ``document_id``; return the number removed.

        The vector store is authoritative for retrieval, so its chunks are
        removed first; the catalogue row is then deleted best-effort. PostgreSQL
        and Qdrant share no transaction, so a failed row deletion is logged (the
        row is merely stale) rather than raised - a delete is never reported as
        failed after its vectors are already gone.
        """
        deleted = await self._store.delete_by_metadata(DOCUMENT_ID_KEY, document_id)
        await self._recorder.forget_document(document_id)
        return deleted

    async def replace_document(
        self,
        *,
        text: str,
        document_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        source_type: str = "text",
        source_uri: str | None = None,
    ) -> IngestionResult:
        """Ingest ``text`` as ``document_id``, replacing any existing chunks safely.

        A naive ``delete``-then-``ingest`` replacement is not failure-safe: if the
        embed or store step fails after the delete, the previously valid document
        is gone and nothing replaces it. Here the existing chunks are snapshotted
        but left in place until the new content has been written successfully, so
        a failed update can never destroy the earlier document - :meth:`ingest`
        rolls back its own partial write and the old chunks remain untouched.

        Args:
            text: The replacement text.
            document_id: The document id to (re)write; a fresh id is generated when
                omitted (in which case there is nothing to replace).
            metadata: Payload copied onto every chunk.
            source_type: Provenance recorded in the metadata catalogue.
            source_uri: Optional source reference recorded in the catalogue.

        Returns:
            The :class:`IngestionResult` of the new content.

        Raises:
            ValueError: if ``text`` is empty or whitespace only.
            OllamaError: if an embedding call fails (the old document is left
                intact and the partial new write is rolled back).
            QdrantError: if Qdrant is unreachable or rejects a read/write.
        """
        resolved_id = (document_id or "").strip() or str(uuid4())
        previous_ids = await self._store.list_ids_by_metadata(DOCUMENT_ID_KEY, resolved_id)
        result = await self.ingest(
            text=text,
            document_id=resolved_id,
            metadata=metadata,
            source_type=source_type,
            source_uri=source_uri,
        )
        superseded = [pid for pid in previous_ids if pid not in set(result.point_ids)]
        if superseded:
            await self._store.delete(superseded)
        return result

    async def prune_stale_documents(
        self,
        *,
        match_key: str,
        match_value: Any,
        path_key: str,
        keep_paths: set[str],
        scope_prefix: str = "",
    ) -> int:
        """Delete a group's documents whose source path is no longer present.

        Latest-state ingestion keeps exactly one document per source path, so a
        newer snapshot that removes or renames a file would otherwise leave the
        earlier file's chunks behind as stale, duplicated results. This removes
        every point whose ``match_key`` equals ``match_value`` and whose
        ``path_key`` lies under ``scope_prefix`` but is **not** in ``keep_paths``.

        Safety: paths still present are never touched (so a file that failed to
        re-ingest keeps its previous version), the ``match_key``/``match_value``
        scope means unrelated groups are never affected, and ``scope_prefix``
        confines removal to the ingested sub-tree. Only ids that were actually
        found are deleted, so this is a no-op when everything is current.

        Args:
            match_key: Payload key selecting the group (e.g. ``repository_url``).
            match_value: The group's value (e.g. ``https://github.com/o/r``).
            path_key: Payload key holding the source path (e.g. ``file_path``).
            keep_paths: The paths still present in the new snapshot.
            scope_prefix: Optional path prefix limiting which documents are
                considered (e.g. a repository subpath, ``"src/"``).

        Returns:
            The number of chunks deleted.

        Raises:
            QdrantError: if Qdrant is unreachable or rejects a read/write.
        """
        points = await self._store.list_by_metadata(match_key, match_value)
        stale_ids: list[str | int] = []
        for point in points:
            payload = point.get("payload") or {}
            path = payload.get(path_key)
            if not isinstance(path, str):
                continue
            if scope_prefix and not path.startswith(scope_prefix):
                continue
            if path not in keep_paths:
                stale_ids.append(point["id"])
        if stale_ids:
            await self._store.delete(stale_ids)
            logger.info(
                "Pruned %d stale chunk(s) for %s=%s", len(stale_ids), match_key, match_value
            )
        return len(stale_ids)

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
    *,
    settings: Settings | None = None,
    vector_store: VectorStore,
    metadata_recorder: MetadataRecorder | None = None,
) -> IngestionService:
    """Assemble an :class:`IngestionService` from shared dependencies."""
    return IngestionService(
        settings=settings or get_settings(),
        vector_store=vector_store,
        metadata_recorder=metadata_recorder,
    )
