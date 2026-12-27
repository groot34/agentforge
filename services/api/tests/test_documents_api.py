"""Tests for the document ingestion endpoints.

The ingestion-service dependency is replaced with an in-memory stub so routing,
validation and error mapping are exercised without a live Qdrant or Ollama.
``ASGITransport`` does not run the app lifespan, and the override replaces the
lifespan-managed service entirely.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

import httpx
from httpx import ASGITransport

from app.main import app
from app.routers.documents import get_ingestion_service
from app.services.ingestion import IngestionResult
from app.services.qdrant import QdrantError


class _StubService:
    """Minimal stand-in for :class:`IngestionService`."""

    def __init__(
        self, *, chunks: int = 2, deleted: int = 3, error: Exception | None = None
    ) -> None:
        self._chunks = chunks
        self._deleted = deleted
        self._error = error
        self.ingested: list[dict] = []
        self.deleted_documents: list[str] = []

    async def ingest(self, *, text, document_id=None, metadata=None) -> IngestionResult:
        if self._error is not None:
            raise self._error
        self.ingested.append(
            {"text": text, "document_id": document_id, "metadata": metadata}
        )
        return IngestionResult(
            document_id=document_id or "generated-id",
            chunks=self._chunks,
            point_ids=[f"p{i}" for i in range(self._chunks)],
        )

    async def delete_document(self, document_id: str) -> int:
        if self._error is not None:
            raise self._error
        self.deleted_documents.append(document_id)
        return self._deleted


@asynccontextmanager
async def _api_client(service: _StubService):
    app.dependency_overrides[get_ingestion_service] = lambda: service
    try:
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
    finally:
        app.dependency_overrides.clear()


async def test_ingest_returns_summary() -> None:
    service = _StubService(chunks=3)
    async with _api_client(service) as client:
        resp = await client.post(
            "/documents/ingest", json={"text": "hello world", "metadata": {"k": 1}}
        )

    assert resp.status_code == 201
    assert resp.json() == {
        "document_id": "generated-id",
        "chunks": 3,
        "point_ids": ["p0", "p1", "p2"],
    }
    assert service.ingested[0]["metadata"] == {"k": 1}


async def test_ingest_accepts_explicit_document_id() -> None:
    async with _api_client(_StubService()) as client:
        resp = await client.post(
            "/documents/ingest", json={"text": "x", "document_id": "doc-7"}
        )

    assert resp.status_code == 201
    assert resp.json()["document_id"] == "doc-7"


async def test_ingest_rejects_empty_text() -> None:
    async with _api_client(_StubService()) as client:
        resp = await client.post("/documents/ingest", json={"text": ""})

    assert resp.status_code == 422


async def test_ingest_rejects_whitespace_only_text() -> None:
    async with _api_client(_StubService()) as client:
        resp = await client.post("/documents/ingest", json={"text": "   \n\t "})

    assert resp.status_code == 422


async def test_delete_document_returns_count() -> None:
    service = _StubService(deleted=4)
    async with _api_client(service) as client:
        resp = await client.delete("/documents/doc-1")

    assert resp.status_code == 200
    assert resp.json() == {"document_id": "doc-1", "deleted": 4}
    assert service.deleted_documents == ["doc-1"]


async def test_ingest_backend_failure_maps_to_503() -> None:
    async with _api_client(_StubService(error=QdrantError("down"))) as client:
        resp = await client.post("/documents/ingest", json={"text": "hello"})

    assert resp.status_code == 503
    assert "detail" in resp.json()
