"""Vector store service: embed text with Ollama, store and search it in Qdrant.

This is the first Phase 2 vertical slice. It deliberately owns *only* the
join between the two existing pieces — Ollama embeddings (``app.services.ollama``)
and the Qdrant client (``app.services.qdrant``) — so route handlers stay thin and
the embedding logic is never duplicated.

Chunking, ingestion pipelines and background jobs are out of scope here; callers
pass a piece of text and an optional metadata payload.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import uuid4

import httpx

from app.config import Settings, get_settings
from app.services.ollama import generate_embedding
from app.services.qdrant import Point, QdrantClient, ScoredPoint, match_filter

logger = logging.getLogger(__name__)

# Payload key that groups the chunks of one document. Lives here (the store's
# payload convention) so both ingestion and retrieval can share it without an
# import cycle.
DOCUMENT_ID_KEY = "document_id"


class VectorStore:
    """High-level operations over an embedded-text collection."""

    def __init__(
        self,
        *,
        settings: Settings,
        qdrant: QdrantClient,
        http_client: httpx.AsyncClient,
    ) -> None:
        self._settings = settings
        self._qdrant = qdrant
        self._http = http_client

    @property
    def settings(self) -> Settings:
        return self._settings

    async def ensure_collection(self) -> bool:
        """Create the backing collection if it does not exist yet."""
        return await self._qdrant.ensure_collection()

    async def upsert_text(
        self,
        text: str,
        *,
        metadata: dict[str, Any] | None = None,
        point_id: str | None = None,
    ) -> str:
        """Embed ``text`` and store it with ``metadata`` as the point payload.

        The text is embedded via the shared Ollama service; the metadata is stored
        verbatim as the Qdrant payload. Returns the point id (a UUID unless one is
        supplied).

        Raises:
            ValueError: if ``text`` is empty.
            OllamaError: if embedding fails.
            QdrantError: if Qdrant is unreachable or rejects the point.
        """
        embedding = await generate_embedding(
            text, settings=self._settings, client=self._http
        )
        resolved_id = str(point_id) if point_id is not None else str(uuid4())
        point = Point(id=resolved_id, vector=embedding.vector, payload=dict(metadata or {}))
        await self._qdrant.upsert([point])
        return resolved_id

    async def search(
        self, text: str, *, limit: int = 5, document_id: str | None = None
    ) -> list[ScoredPoint]:
        """Embed ``text`` and return the closest stored points.

        When ``document_id`` is given, the search is restricted to that
        document's chunks via a Qdrant payload filter.
        """
        embedding = await generate_embedding(
            text, settings=self._settings, client=self._http
        )
        query_filter = (
            match_filter(DOCUMENT_ID_KEY, document_id)
            if document_id is not None
            else None
        )
        return await self._qdrant.search(
            embedding.vector, limit=limit, query_filter=query_filter
        )

    async def retrieve(self, point_ids: list[str | int]) -> list[dict[str, Any]]:
        """Return stored points (id + payload) for the given ids."""
        return await self._qdrant.retrieve(point_ids)

    async def delete(self, point_ids: list[str | int]) -> int:
        """Delete stored points by id; return the number requested for deletion."""
        return await self._qdrant.delete(point_ids)

    async def count_by_metadata(self, key: str, value: Any) -> int:
        """Count stored points whose payload ``key`` equals ``value``."""
        return await self._qdrant.count(key=key, value=value)

    async def list_ids_by_metadata(self, key: str, value: Any) -> list[str | int]:
        """Return the ids of stored points whose payload ``key`` equals ``value``.

        Used to snapshot a document's existing chunks so a replacement can be
        written before the superseded points are removed (see
        :meth:`app.services.ingestion.IngestionService.replace_document`).
        """
        return await self._qdrant.scroll_ids(key=key, value=value)

    async def list_by_metadata(self, key: str, value: Any) -> list[dict[str, Any]]:
        """Return raw stored points (``id`` + ``payload``) for a payload key/value.

        Used to inspect a whole group of documents — e.g. every file of one
        repository — so those whose source path is no longer present can be
        pruned (see
        :meth:`app.services.ingestion.IngestionService.prune_stale_documents`).
        """
        return await self._qdrant.scroll(key=key, value=value)

    async def delete_by_metadata(self, key: str, value: Any) -> int:
        """Delete every point whose payload ``key`` equals ``value``.

        Returns the number of points that matched (and were deleted). Counting
        first keeps the summary meaningful, since Qdrant's filter delete reports
        only completion, not an affected count.
        """
        matched = await self._qdrant.count(key=key, value=value)
        if matched:
            await self._qdrant.delete_where(key=key, value=value)
        return matched


def build_vector_store(
    *,
    settings: Settings | None = None,
    qdrant: QdrantClient,
    http_client: httpx.AsyncClient,
) -> VectorStore:
    """Assemble a :class:`VectorStore` from shared dependencies."""
    return VectorStore(
        settings=settings or get_settings(), qdrant=qdrant, http_client=http_client
    )
