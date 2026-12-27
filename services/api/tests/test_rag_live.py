"""Live integration test for the RAG pipeline against real Qdrant + Ollama.

Exercises the whole Task 010 flow end to end: ingest two small documents, answer
questions whose answers are present (with citations), restrict retrieval by
document id, and ask against an emptied collection to confirm the model is not
asked to answer without context. Skips (only when a service is genuinely absent)
if Qdrant, Ollama, the embedding model or the chat model is unavailable.

A dedicated test collection is used and removed afterwards; the production
collection is never touched.
"""

from __future__ import annotations

import httpx
import pytest

from app.config import Settings
from app.services.ingestion import IngestionService
from app.services.qdrant import QdrantClient
from app.services.rag import NO_CONTEXT_ANSWER, RagService
from app.services.retrieval import RetrievalService
from app.services.vector_store import VectorStore

TEST_COLLECTION = "agentforge_itest_rag"
CATS_ID = "live-rag-cats"
PLANETS_ID = "live-rag-planets"

_CATS_DOC = (
    "Cats are small domesticated felines kept as pets around the world. " * 15
)
_PLANETS_DOC = (
    "Jupiter is the largest planet in the solar system and has many moons. " * 15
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


def _models_present(settings: Settings) -> bool:
    try:
        resp = httpx.get(f"{settings.ollama_host}/api/tags", timeout=3.0)
        resp.raise_for_status()
    except httpx.HTTPError:
        return False
    names = {m["name"] for m in resp.json().get("models", [])}
    bases = {n.split(":")[0] for n in names}

    def present(model: str) -> bool:
        return model in names or model.split(":")[0] in bases

    return present(settings.ollama_embed_model) and present(settings.ollama_chat_model)


def _environment_ready() -> bool:
    settings = _settings()
    return _qdrant_ready(settings) and _ollama_up(settings) and _models_present(settings)


pytestmark = pytest.mark.skipif(
    not _environment_ready(),
    reason="Qdrant, Ollama, or an approved model is not available",
)


async def test_rag_question_answering_roundtrip() -> None:
    settings = _settings()
    async with httpx.AsyncClient() as http:
        qdrant = QdrantClient(
            base_url=settings.qdrant_url,
            collection=TEST_COLLECTION,
            vector_size=settings.ollama_embed_dim,
            http_client=http,
        )
        store = VectorStore(settings=settings, qdrant=qdrant, http_client=http)
        ingestion = IngestionService(settings=settings, vector_store=store)
        retrieval = RetrievalService(settings=settings, vector_store=store)
        rag = RagService(settings=settings, retrieval=retrieval, http_client=http)
        try:
            await qdrant.delete_collection()
            await store.ensure_collection()

            cats = await ingestion.ingest(text=_CATS_DOC, document_id=CATS_ID, metadata={"topic": "cats"})
            planets = await ingestion.ingest(
                text=_PLANETS_DOC, document_id=PLANETS_ID, metadata={"topic": "planets"}
            )
            assert cats.chunks >= 1 and planets.chunks >= 1

            # 1. Question whose answer is present, restricted to its document.
            answer = await rag.answer("What are cats?", document_id=CATS_ID)
            assert answer.answer.strip(), "expected a non-empty answer"
            assert answer.sources, "expected citations for a grounded answer"
            assert all(s.document_id == CATS_ID for s in answer.sources)
            assert all(isinstance(s.chunk_index, int) for s in answer.sources)

            # 2. A different document is retrieved when filtered to it.
            other = await rag.answer("What is the largest planet?", document_id=PLANETS_ID)
            assert other.answer.strip()
            assert other.sources
            assert all(s.document_id == PLANETS_ID for s in other.sources)

            # 3. Empty the knowledge base -> no context -> model not asked to guess.
            deleted_cats = await ingestion.delete_document(CATS_ID)
            deleted_planets = await ingestion.delete_document(PLANETS_ID)
            assert deleted_cats == cats.chunks
            assert deleted_planets == planets.chunks

            empty = await rag.answer("What are cats?")
            assert empty.sources == []
            assert empty.answer == NO_CONTEXT_ANSWER
        finally:
            await qdrant.delete_collection()
