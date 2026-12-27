"""Live integration test for document ingestion against real Qdrant + Ollama.

Exercises the Task 009 pipeline end to end — chunking, embedding, multi-chunk
storage under one document id, semantic search, metadata retrieval and
document-level deletion — against the running local services. It skips (for the
honest reason only: the service is absent) when Qdrant is unreachable, Ollama is
unreachable, or the approved embedding model is not pulled.

A dedicated test collection is used and removed afterwards; the production
collection is never touched.
"""

from __future__ import annotations

import httpx
import pytest

from app.config import Settings
from app.services.ingestion import IngestionService
from app.services.qdrant import QdrantClient
from app.services.vector_store import VectorStore

TEST_COLLECTION = "agentforge_itest_docs"
DOCUMENT_ID = "live-doc-1"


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


_DOCUMENT = (
    "Cats are small domesticated felines kept as pets around the world. " * 20
    + "Jupiter is the largest planet in the solar system and has many moons. " * 20
)


async def test_document_ingestion_roundtrip() -> None:
    settings = _settings()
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
            # 1. Fresh collection, sized from the embedding dimension.
            await qdrant.delete_collection()
            await store.ensure_collection()
            assert await qdrant.collection_exists() is True

            # 2. Ingest a long document -> multiple chunks under one document id.
            result = await service.ingest(
                text=_DOCUMENT, document_id=DOCUMENT_ID, metadata={"source": "live"}
            )
            assert result.document_id == DOCUMENT_ID
            assert result.chunks > 1, "expected the document to split into several chunks"
            assert len(result.point_ids) == result.chunks
            assert len(set(result.point_ids)) == result.chunks

            # 3. All chunks are grouped under the document id.
            stored_count = await store.count_by_metadata("document_id", DOCUMENT_ID)
            assert stored_count == result.chunks

            # 4. Metadata retrieval returns document id, chunk index and text.
            fetched = await store.retrieve([result.point_ids[0]])
            assert fetched
            payload = fetched[0]["payload"]
            assert payload["document_id"] == DOCUMENT_ID
            assert payload["chunk_index"] == 0
            assert payload["chunk_count"] == result.chunks
            assert payload["source"] == "live"
            assert payload["text"]

            # 5. Semantic search returns this document's chunks.
            hits = await store.search("a feline pet", limit=5)
            assert hits
            assert all(hit.payload.get("document_id") == DOCUMENT_ID for hit in hits)

            # 6. Deletion removes every chunk of the document.
            deleted = await service.delete_document(DOCUMENT_ID)
            assert deleted == result.chunks
            assert await store.count_by_metadata("document_id", DOCUMENT_ID) == 0
        finally:
            await qdrant.delete_collection()
