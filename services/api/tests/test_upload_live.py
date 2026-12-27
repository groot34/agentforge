"""Live integration test for uploaded-file ingestion (Phase 2, Task 011).

Takes a small Markdown file's bytes through the same validation/decoding path the
``POST /documents/upload`` endpoint uses (``extract_text``), ingests the resulting
text via the existing ingestion service, searches it back and deletes it — all
against the running local Qdrant + Ollama. It skips (only for the honest reason:
the service is absent) when Qdrant is unreachable, Ollama is unreachable, or the
approved embedding model is not pulled.

A dedicated test collection is used and removed afterwards; the production
collection is never touched.
"""

from __future__ import annotations

import httpx
import pytest

from app.config import Settings
from app.services.ingestion import IngestionService
from app.services.qdrant import QdrantClient
from app.services.uploads import extract_text
from app.services.vector_store import VectorStore

TEST_COLLECTION = "agentforge_itest_upload"
DOCUMENT_ID = "live-upload-1"

_UPLOAD_BYTES = (
    b"# Notes\n\n"
    b"Kubernetes schedules containers across a cluster of machines. "
    b"Pods are the smallest deployable units in the cluster.\n"
)


def _settings() -> Settings:
    return Settings(_env_file=None, chunk_size=200, chunk_overlap=40)  # type: ignore[call-arg]


def _qdrant_ready(settings: Settings) -> bool:
    try:
        return httpx.get(f"{settings.qdrant_url}/readyz", timeout=3.0).status_code == 200
    except httpx.HTTPError:
        return False


def _ollama_up(settings: Settings) -> bool:
    try:
        return httpx.get(f"{settings.ollama_host}/api/version", timeout=3.0).status_code == 200
    except httpx.HTTPError:
        return False


def _embed_model_present(settings: Settings) -> bool:
    try:
        resp = httpx.get(f"{settings.ollama_host}/api/tags", timeout=3.0)
        resp.raise_for_status()
    except httpx.HTTPError:
        return False
    base = settings.ollama_embed_model.split(":")[0]
    return any(
        m["name"] == settings.ollama_embed_model or m["name"].split(":")[0] == base
        for m in resp.json().get("models", [])
    )


def _environment_ready() -> bool:
    settings = _settings()
    return _qdrant_ready(settings) and _ollama_up(settings) and _embed_model_present(settings)


pytestmark = pytest.mark.skipif(
    not _environment_ready(),
    reason="Qdrant, Ollama, or the embedding model is not available",
)


async def test_upload_ingestion_roundtrip() -> None:
    settings = _settings()

    # 1. The uploaded bytes are validated and decoded (the endpoint's own path).
    text = extract_text(
        data=_UPLOAD_BYTES, content_type="text/markdown", settings=settings
    )
    assert "Kubernetes" in text

    async with httpx.AsyncClient() as http:
        qdrant = QdrantClient(
            base_url=settings.qdrant_url,
            collection=TEST_COLLECTION,
            vector_size=settings.ollama_embed_dim,
            http_client=http,
        )
        store = VectorStore(settings=settings, qdrant=qdrant, http_client=http)
        service = IngestionService(settings=settings, vector_store=store)
        try:
            await qdrant.delete_collection()
            await store.ensure_collection()

            # 2. The extracted text is ingested under one document id.
            result = await service.ingest(
                text=text,
                document_id=DOCUMENT_ID,
                metadata={"filename": "notes.md"},
            )
            assert result.document_id == DOCUMENT_ID
            assert result.chunks >= 1
            assert await store.count_by_metadata("document_id", DOCUMENT_ID) == result.chunks

            # 3. The uploaded content is searchable.
            hits = await store.search("container scheduling", limit=5)
            assert hits
            assert any(hit.payload.get("document_id") == DOCUMENT_ID for hit in hits)
            assert any(hit.payload.get("filename") == "notes.md" for hit in hits)

            # 4. Deleting the document removes every chunk.
            deleted = await service.delete_document(DOCUMENT_ID)
            assert deleted == result.chunks
            assert await store.count_by_metadata("document_id", DOCUMENT_ID) == 0
        finally:
            await qdrant.delete_collection()
