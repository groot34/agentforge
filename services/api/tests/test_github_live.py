"""Live integration test for GitHub repository ingestion (Phase 2, Task 013).

Fetches a small, stable, real public repository over the actual network using the
production fetch path (:func:`list_repository_files` / :func:`fetch_file_text`),
ingests one selected file's text through the existing ingestion service, searches
it back and deletes it — all against the running local Qdrant + Ollama. It skips
(only for the honest reason: a dependency is absent) when the network is
unreachable, Qdrant is down, Ollama is down, or the approved embedding model is
not pulled.

A dedicated test collection is used and removed afterwards; the production
collection is never touched.
"""

from __future__ import annotations

import httpx
import pytest

from app.config import Settings
from app.services.github_fetch import fetch_file_text, list_repository_files, parse_repository
from app.services.ingestion import IngestionService
from app.services.qdrant import QdrantClient
from app.services.vector_store import VectorStore

TEST_COLLECTION = "agentforge_itest_github"
DOCUMENT_ID = "live-github-1"

# A small, GitHub-owned demo repository that has been stable for years.
REPOSITORY = "octocat/Spoon-Knife"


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


def _github_reachable() -> bool:
    try:
        resp = httpx.get("https://api.github.com/rate_limit", timeout=5.0)
    except httpx.HTTPError:
        return False
    return resp.status_code < 500


def _environment_ready() -> bool:
    settings = _settings()
    return (
        _qdrant_ready(settings)
        and _ollama_up(settings)
        and _embed_model_present(settings)
        and _github_reachable()
    )


pytestmark = pytest.mark.skipif(
    not _environment_ready(),
    reason="network, Qdrant, Ollama, or the embedding model is not available",
)


async def test_github_ingestion_roundtrip() -> None:
    settings = _settings()

    async with httpx.AsyncClient() as http:
        # 1. The live repository is listed and filtered over the real network.
        repo = parse_repository(REPOSITORY)
        listing = await list_repository_files(repo, settings=settings, client=http)
        assert listing.commit_sha
        assert listing.candidates, "expected at least one supported file in the demo repo"

        candidate = listing.candidates[0]
        text = await fetch_file_text(
            repo, listing.commit_sha, candidate.path, settings=settings, client=http
        )
        assert text

        # 2. The fetched file is ingested under one document id.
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

            result = await service.ingest(
                text=text,
                document_id=DOCUMENT_ID,
                metadata={"repository_url": f"https://github.com/{repo.slug}", "file_path": candidate.path},
            )
            assert result.chunks >= 1
            assert await store.count_by_metadata("document_id", DOCUMENT_ID) == result.chunks

            # 3. The repository content is searchable with its provenance.
            hits = await store.search(text[:120], limit=5)
            assert any(hit.payload.get("document_id") == DOCUMENT_ID for hit in hits)
            assert any(hit.payload.get("file_path") == candidate.path for hit in hits)

            # 4. Deleting the document removes every chunk.
            deleted = await service.delete_document(DOCUMENT_ID)
            assert deleted == result.chunks
            assert await store.count_by_metadata("document_id", DOCUMENT_ID) == 0
        finally:
            await qdrant.delete_collection()
