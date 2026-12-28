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

from app.config import Settings
from app.main import app
from app.routers.documents import get_ingestion_service
from app.services.ingestion import IngestionResult
from app.services.qdrant import QdrantError


class _StubService:
    """Minimal stand-in for :class:`IngestionService`."""

    def __init__(
        self,
        *,
        chunks: int = 2,
        deleted: int = 3,
        error: Exception | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._chunks = chunks
        self._deleted = deleted
        self._error = error
        self._settings = settings or Settings(_env_file=None)  # type: ignore[call-arg]
        self.ingested: list[dict] = []
        self.deleted_documents: list[str] = []

    @property
    def settings(self) -> Settings:
        return self._settings

    async def ingest(
        self,
        *,
        text,
        document_id=None,
        metadata=None,
        source_type=None,
        source_uri=None,
    ) -> IngestionResult:
        if self._error is not None:
            raise self._error
        self.ingested.append(
            {
                "text": text,
                "document_id": document_id,
                "metadata": metadata,
                "source_type": source_type,
                "source_uri": source_uri,
            }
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


# --- POST /documents/upload (Task 011) ---------------------------------------


def _upload_files(
    content: bytes = b"hello world",
    *,
    filename: str = "notes.txt",
    content_type: str = "text/plain",
) -> dict:
    return {"file": (filename, content, content_type)}


async def test_upload_ingests_text_file() -> None:
    service = _StubService(chunks=2)
    async with _api_client(service) as client:
        resp = await client.post(
            "/documents/upload",
            files=_upload_files(b"hello world"),
            data={"document_id": "doc-9"},
        )

    assert resp.status_code == 201
    assert resp.json() == {
        "document_id": "doc-9",
        "chunks": 2,
        "point_ids": ["p0", "p1"],
    }
    ingested = service.ingested[0]
    assert ingested["text"] == "hello world"
    assert ingested["metadata"]["filename"] == "notes.txt"


async def test_upload_merges_json_metadata() -> None:
    service = _StubService()
    async with _api_client(service) as client:
        resp = await client.post(
            "/documents/upload",
            files=_upload_files(b"body text"),
            data={"metadata": '{"source": "unit"}'},
        )

    assert resp.status_code == 201
    assert service.ingested[0]["metadata"]["source"] == "unit"
    assert service.ingested[0]["metadata"]["filename"] == "notes.txt"


async def test_upload_rejects_invalid_metadata_json() -> None:
    service = _StubService()
    async with _api_client(service) as client:
        resp = await client.post(
            "/documents/upload", files=_upload_files(), data={"metadata": "not-json"}
        )

    assert resp.status_code == 422
    assert service.ingested == []


async def test_upload_rejects_non_object_metadata() -> None:
    service = _StubService()
    async with _api_client(service) as client:
        resp = await client.post(
            "/documents/upload", files=_upload_files(), data={"metadata": "[1, 2]"}
        )

    assert resp.status_code == 422
    assert service.ingested == []


async def test_upload_rejects_oversize_file() -> None:
    service = _StubService(settings=Settings(_env_file=None, upload_max_bytes=5))  # type: ignore[call-arg]
    async with _api_client(service) as client:
        resp = await client.post(
            "/documents/upload", files=_upload_files(b"1234567890")
        )

    assert resp.status_code == 413
    assert service.ingested == []


async def test_upload_accepts_file_exactly_at_limit() -> None:
    service = _StubService(
        chunks=1, settings=Settings(_env_file=None, upload_max_bytes=10)  # type: ignore[call-arg]
    )
    async with _api_client(service) as client:
        resp = await client.post("/documents/upload", files=_upload_files(b"1234567890"))

    assert resp.status_code == 201
    assert service.ingested[0]["text"] == "1234567890"


async def test_upload_rejects_file_one_byte_over_limit_without_ingesting() -> None:
    service = _StubService(settings=Settings(_env_file=None, upload_max_bytes=10))  # type: ignore[call-arg]
    async with _api_client(service) as client:
        resp = await client.post("/documents/upload", files=_upload_files(b"12345678901"))

    assert resp.status_code == 413
    assert service.ingested == []


async def test_upload_rejects_disallowed_mime() -> None:
    service = _StubService()
    async with _api_client(service) as client:
        resp = await client.post(
            "/documents/upload",
            files=_upload_files(b"%PDF-1.7", content_type="application/pdf"),
        )

    assert resp.status_code == 415
    assert service.ingested == []


async def test_upload_rejects_empty_file() -> None:
    service = _StubService()
    async with _api_client(service) as client:
        resp = await client.post("/documents/upload", files=_upload_files(b"   "))

    assert resp.status_code == 422
    assert service.ingested == []


async def test_upload_backend_failure_maps_to_503() -> None:
    async with _api_client(_StubService(error=QdrantError("down"))) as client:
        resp = await client.post("/documents/upload", files=_upload_files())

    assert resp.status_code == 503
