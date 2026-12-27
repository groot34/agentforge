"""Unit tests for the retrieval service (Task 010).

A single ``httpx.MockTransport`` serves the Ollama embedding endpoint and the
Qdrant search endpoint, so question embedding + filtered search + hit mapping
are exercised without a live service.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import asynccontextmanager

import httpx
import pytest

from app.config import Settings
from app.services.qdrant import QdrantClient
from app.services.retrieval import RetrievalService
from app.services.vector_store import VectorStore

Handler = Callable[[httpx.Request], httpx.Response]
EMBEDDING = [0.5] * 768
SEARCH_PATH = "/collections/test/points/search"

_HITS = [
    {
        "id": "p0",
        "score": 0.91,
        "payload": {
            "document_id": "doc-1",
            "chunk_index": 0,
            "chunk_count": 2,
            "text": "cats are felines",
            "source": "unit",
        },
    },
    {"id": "p1", "score": 0.42, "payload": {"document_id": "doc-1", "chunk_index": 1, "text": "jupiter is big"}},
]


def _settings(*, top_k: int = 4, min_score: float = 0.3) -> Settings:
    return Settings(_env_file=None, rag_top_k=top_k, rag_min_score=min_score)  # type: ignore[call-arg]


def _handler(*, hits: list[dict] | None = None, seen: list[httpx.Request] | None = None) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"model": "m", "embeddings": [EMBEDDING]})
        assert request.url.path == SEARCH_PATH
        return httpx.Response(200, json={"result": hits if hits is not None else _HITS})

    return handler


@asynccontextmanager
async def _service(handler: Handler, *, top_k: int = 4, min_score: float = 0.3):
    settings = _settings(top_k=top_k, min_score=min_score)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        qdrant = QdrantClient(
            base_url="http://qdrant.test",
            collection="test",
            vector_size=settings.ollama_embed_dim,
            http_client=http,
        )
        store = VectorStore(settings=settings, qdrant=qdrant, http_client=http)
        yield RetrievalService(settings=settings, vector_store=store)


async def test_retrieve_maps_hits_to_chunks() -> None:
    async with _service(_handler()) as service:
        chunks = await service.retrieve("a feline pet")

    assert [c.point_id for c in chunks] == ["p0", "p1"]
    assert chunks[0].score == pytest.approx(0.91)
    assert chunks[0].text == "cats are felines"
    assert chunks[0].document_id == "doc-1"
    assert chunks[0].chunk_index == 0
    # Caller metadata is surfaced, reserved keys are not.
    assert chunks[0].metadata == {"source": "unit"}
    assert chunks[1].metadata == {}


async def test_retrieve_uses_top_k_as_search_limit() -> None:
    seen: list[httpx.Request] = []
    async with _service(_handler(seen=seen), top_k=7) as service:
        await service.retrieve("q", top_k=7)

    body = json.loads(seen[1].content)
    assert body["limit"] == 7
    assert body["vector"] == EMBEDDING
    assert "filter" not in body


async def test_retrieve_defaults_to_settings_top_k() -> None:
    seen: list[httpx.Request] = []
    async with _service(_handler(seen=seen), top_k=6) as service:
        await service.retrieve("q")

    assert json.loads(seen[1].content)["limit"] == 6


async def test_retrieve_adds_document_filter() -> None:
    seen: list[httpx.Request] = []
    async with _service(_handler(seen=seen)) as service:
        await service.retrieve("q", document_id="doc-1")

    body = json.loads(seen[1].content)
    assert body["filter"] == {"must": [{"key": "document_id", "match": {"value": "doc-1"}}]}


async def test_retrieve_rejects_empty_question() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("no request expected")

    async with _service(handler) as service:
        with pytest.raises(ValueError):
            await service.retrieve("   ")


async def test_retrieve_rejects_invalid_top_k() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("no request expected")

    async with _service(handler) as service:
        with pytest.raises(ValueError):
            await service.retrieve("q", top_k=0)


async def test_retrieve_no_hits_returns_empty() -> None:
    async with _service(_handler(hits=[])) as service:
        chunks = await service.retrieve("q")

    assert chunks == []


async def test_retrieve_drops_chunks_below_relevance_floor() -> None:
    # Regression (Task 018): a weak hit (0.42) must not ground an answer when it
    # falls below the configured relevance floor.
    async with _service(_handler(), min_score=0.5) as service:
        chunks = await service.retrieve("a feline pet")

    assert [c.point_id for c in chunks] == ["p0"]
    assert chunks[0].score == pytest.approx(0.91)


async def test_retrieve_floor_disabled_returns_every_hit() -> None:
    # A floor of 0.0 disables the filter (the pre-Task-018 behaviour).
    async with _service(_handler(), min_score=0.0) as service:
        chunks = await service.retrieve("a feline pet")

    assert [c.point_id for c in chunks] == ["p0", "p1"]


async def test_retrieve_floor_equal_score_is_kept() -> None:
    # The floor is inclusive: a chunk scoring exactly at the floor is retained.
    async with _service(_handler(), min_score=0.42) as service:
        chunks = await service.retrieve("a feline pet")

    assert [c.point_id for c in chunks] == ["p0", "p1"]
