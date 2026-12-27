"""Tests for the vector API endpoints.

The vector-store dependency is overridden with a store backed by a mock
transport, so these exercise routing, validation and error mapping without a
live Qdrant or Ollama. ``ASGITransport`` does not run the app lifespan, and the
override replaces the lifespan-managed store entirely.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import asynccontextmanager

import httpx
import pytest
from httpx import ASGITransport

from app.config import Settings
from app.main import app
from app.routers.vector import get_vector_store
from app.services.qdrant import QdrantClient
from app.services.vector_store import VectorStore

Handler = Callable[[httpx.Request], httpx.Response]
EMBEDDING = [0.1] * 768


def _default_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/api/embed":
        return httpx.Response(200, json={"model": "m", "embeddings": [EMBEDDING]})
    raise AssertionError(f"unexpected request: {request.method} {request.url.path}")


@asynccontextmanager
async def _api_client(handler: Handler = _default_handler):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as store_http:
        settings = Settings(_env_file=None)  # type: ignore[call-arg]
        qdrant = QdrantClient(
            base_url="http://qdrant.test",
            collection="test",
            vector_size=settings.ollama_embed_dim,
            http_client=store_http,
        )
        store = VectorStore(settings=settings, qdrant=qdrant, http_client=store_http)
        app.dependency_overrides[get_vector_store] = lambda: store
        try:
            transport = ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
                yield c
        finally:
            app.dependency_overrides.clear()


async def test_upsert_returns_created_point_id() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [EMBEDDING]})
        assert request.url.path == "/collections/test/points"
        return httpx.Response(200, json={"result": {"status": "completed"}})

    async with _api_client(handler) as client:
        resp = await client.post("/vector/points", json={"text": "hello", "metadata": {"k": 1}})

    assert resp.status_code == 201
    assert resp.json()["point_id"]


async def test_upsert_rejects_empty_text() -> None:
    async with _api_client() as client:
        resp = await client.post("/vector/points", json={"text": ""})

    assert resp.status_code == 422


async def test_search_returns_hits() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [EMBEDDING]})
        assert request.url.path == "/collections/test/points/search"
        return httpx.Response(
            200, json={"result": [{"id": "a", "score": 0.77, "payload": {"text": "cat"}}]}
        )

    async with _api_client(handler) as client:
        resp = await client.post("/vector/search", json={"query": "cat", "limit": 3})

    assert resp.status_code == 200
    body = resp.json()
    assert body["hits"][0]["id"] == "a"
    assert body["hits"][0]["score"] == pytest.approx(0.77)
    assert body["hits"][0]["payload"] == {"text": "cat"}


async def test_search_rejects_bad_limit() -> None:
    async with _api_client() as client:
        resp = await client.post("/vector/search", json={"query": "cat", "limit": 0})
    assert resp.status_code == 422


async def test_get_point_returns_payload() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/collections/test/points"
        return httpx.Response(200, json={"result": [{"id": "a", "payload": {"text": "x"}}]})

    async with _api_client(handler) as client:
        resp = await client.get("/vector/points/a")

    assert resp.status_code == 200
    assert resp.json() == {"id": "a", "payload": {"text": "x"}}


async def test_get_point_404_when_absent() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"result": []})

    async with _api_client(handler) as client:
        resp = await client.get("/vector/points/missing")

    assert resp.status_code == 404


async def test_delete_point_reports_count() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/collections/test/points/delete"
        assert json.loads(request.content) == {"points": ["a"]}
        return httpx.Response(200, json={"result": {"status": "completed"}})

    async with _api_client(handler) as client:
        resp = await client.delete("/vector/points/a")

    assert resp.status_code == 200
    assert resp.json() == {"deleted": 1}


async def test_qdrant_failure_maps_to_503() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [EMBEDDING]})
        return httpx.Response(500, text="qdrant boom")

    async with _api_client(handler) as client:
        resp = await client.post("/vector/search", json={"query": "cat"})

    assert resp.status_code == 503
    assert "detail" in resp.json()
