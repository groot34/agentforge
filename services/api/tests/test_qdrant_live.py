"""Live integration test for the vector store against real Qdrant + Ollama.

This exercises the full Phase 2 vertical slice — collection creation, embedding,
upsert, semantic search, metadata retrieval and deletion — against the running
local services. It skips (for the honest reason only: the service is absent)
when Qdrant is unreachable, Ollama is unreachable, or the approved embedding
model is not pulled.

A dedicated test collection is used and removed afterwards; the production
collection is never touched.
"""

from __future__ import annotations

import httpx
import pytest

from app.config import Settings
from app.services.qdrant import QdrantClient
from app.services.vector_store import VectorStore

TEST_COLLECTION = "agentforge_itest"


def _settings() -> Settings:
    return Settings(_env_file=None)  # type: ignore[call-arg]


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


async def test_vector_store_roundtrip() -> None:
    settings = _settings()
    async with httpx.AsyncClient() as http:
        qdrant = QdrantClient(
            base_url=settings.qdrant_url,
            collection=TEST_COLLECTION,
            vector_size=settings.ollama_embed_dim,
            http_client=http,
        )
        store = VectorStore(settings=settings, qdrant=qdrant, http_client=http)
        try:
            # 1. Collection is created fresh and sized from the embedding dim.
            await qdrant.delete_collection()
            created = await store.ensure_collection()
            assert created is True
            assert await qdrant.collection_exists() is True

            # 2. Embed + upsert two chunks with metadata.
            cat_id = await store.upsert_text(
                "The cat sat on the mat.", metadata={"kind": "animal"}
            )
            space_id = await store.upsert_text(
                "Astronauts orbit the Earth in spacecraft.", metadata={"kind": "space"}
            )
            assert cat_id != space_id

            # 3. Semantic search returns the semantically closer chunk first.
            hits = await store.search("a feline resting on a rug", limit=2)
            assert hits, "search returned no hits"
            assert hits[0].id == cat_id
            assert space_id in [h.id for h in hits]

            # 4. Metadata retrieval returns the stored payload.
            fetched = await store.retrieve([cat_id])
            assert fetched and fetched[0]["payload"] == {"kind": "animal"}

            # 5. Deletion removes the point.
            assert await store.delete([cat_id]) == 1
            assert await store.retrieve([cat_id]) == []
        finally:
            await qdrant.delete_collection()
