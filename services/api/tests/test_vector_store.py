"""Unit tests for the vector store service.

Both dependencies — the Ollama embedding service and the Qdrant client — are
served by a single ``httpx.MockTransport`` that routes on the request path, so
the whole embed -> store -> search path is exercised without any live service.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import asynccontextmanager

import httpx
import pytest

from app.config import Settings
from app.services.ollama import OllamaError
from app.services.qdrant import QdrantClient, QdrantError
from app.services.vector_store import VectorStore

Handler = Callable[[httpx.Request], httpx.Response]

EMBEDDING = [0.5] * 768


def _settings() -> Settings:
    return Settings(_env_file=None)  # type: ignore[call-arg]


@asynccontextmanager
async def _store(handler: Handler):
    settings = _settings()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        qdrant = QdrantClient(
            base_url="http://qdrant.test",
            collection="test",
            vector_size=settings.ollama_embed_dim,
            http_client=http,
        )
        yield VectorStore(settings=settings, qdrant=qdrant, http_client=http)


def _router(
    *,
    embed: dict | None = None,
    qdrant: Callable[[httpx.Request], httpx.Response] | None = None,
) -> tuple[Handler, list[httpx.Request]]:
    calls: list[httpx.Request] = []
    embed_body = embed if embed is not None else {"model": "m", "embeddings": [EMBEDDING]}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == "/api/embed":
            return httpx.Response(200, json=embed_body)
        assert qdrant is not None, f"unexpected non-embed request: {request.url.path}"
        return qdrant(request)

    return handler, calls


async def test_upsert_text_embeds_and_stores() -> None:
    def qdrant(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"result": {"status": "completed"}})

    handler, calls = _router(qdrant=qdrant)
    async with _store(handler) as store:
        point_id = await store.upsert_text("hello world", metadata={"source": "doc"})

    assert isinstance(point_id, str) and point_id
    qdrant_calls = [c for c in calls if c.url.path != "/api/embed"]
    assert len(qdrant_calls) == 1
    body = json.loads(qdrant_calls[0].content)
    point = body["points"][0]
    assert point["id"] == point_id
    assert point["vector"] == EMBEDDING
    assert point["payload"] == {"source": "doc"}


async def test_upsert_text_accepts_explicit_point_id() -> None:
    def qdrant(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"result": {"status": "completed"}})

    handler, _ = _router(qdrant=qdrant)
    async with _store(handler) as store:
        point_id = await store.upsert_text("hi", point_id="fixed-id")

    assert point_id == "fixed-id"


async def test_search_embeds_query_and_returns_hits() -> None:
    def qdrant(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/collections/test/points/search"
        return httpx.Response(
            200, json={"result": [{"id": "a", "score": 0.9, "payload": {"text": "cat"}}]}
        )

    handler, _ = _router(qdrant=qdrant)
    async with _store(handler) as store:
        hits = await store.search("cat", limit=3)

    assert len(hits) == 1
    assert hits[0].id == "a"
    assert hits[0].payload == {"text": "cat"}


async def test_upsert_text_propagates_ollama_error_on_bad_embed_dimension() -> None:
    handler, _ = _router(embed={"embeddings": [[0.1, 0.2]]})

    async with _store(handler) as store:
        with pytest.raises(OllamaError):
            await store.upsert_text("hi")


async def test_search_propagates_qdrant_unavailable() -> None:
    def qdrant(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    handler, _ = _router(qdrant=qdrant)
    async with _store(handler) as store:
        with pytest.raises(QdrantError):
            await store.search("hi")


async def test_upsert_text_rejects_empty_text() -> None:
    handler, _ = _router()
    async with _store(handler) as store:
        with pytest.raises(ValueError):
            await store.upsert_text("   ")
