"""Unit tests for the Qdrant REST client using ``httpx.MockTransport``.

These need no running Qdrant: the mock transport lets us assert request paths,
methods and bodies, and simulate success and error responses.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import asynccontextmanager

import httpx
import pytest

from app.services.qdrant import Point, QdrantClient, QdrantError

Handler = Callable[[httpx.Request], httpx.Response]
VECTOR_SIZE = 3
COLLECTION = "test"


@asynccontextmanager
async def _qdrant(handler: Handler, *, collection: str = COLLECTION, size: int = VECTOR_SIZE):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        yield QdrantClient(
            base_url="http://qdrant.test",
            collection=collection,
            vector_size=size,
            http_client=http,
        )


async def test_ensure_collection_creates_when_missing() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.method == "GET":
            return httpx.Response(404, json={"status": {"error": "not found"}})
        return httpx.Response(200, json={"result": True})

    async with _qdrant(handler) as qdrant:
        created = await qdrant.ensure_collection()

    assert created is True
    put = [c for c in calls if c.method == "PUT"]
    assert len(put) == 1
    assert put[0].url.path == f"/collections/{COLLECTION}"
    body = json.loads(put[0].content)
    assert body == {"vectors": {"size": VECTOR_SIZE, "distance": "Cosine"}}


async def test_ensure_collection_is_idempotent_when_present() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"result": {"status": "green"}})

    async with _qdrant(handler) as qdrant:
        created = await qdrant.ensure_collection()

    assert created is False
    assert [c.method for c in calls] == ["GET"]


async def test_collection_exists_returns_true_on_200() -> None:
    async with _qdrant(lambda r: httpx.Response(200, json={})) as qdrant:
        assert await qdrant.collection_exists() is True


async def test_upsert_sends_points_and_returns_count() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"result": {"status": "completed"}})

    points = [Point(id="a", vector=[0.1, 0.2, 0.3], payload={"text": "hi"})]
    async with _qdrant(handler) as qdrant:
        written = await qdrant.upsert(points)

    assert written == 1
    assert calls[0].method == "PUT"
    assert calls[0].url.path == f"/collections/{COLLECTION}/points"
    assert calls[0].url.params["wait"] == "true"
    body = json.loads(calls[0].content)
    assert body["points"][0]["id"] == "a"
    assert body["points"][0]["vector"] == [0.1, 0.2, 0.3]
    assert body["points"][0]["payload"] == {"text": "hi"}


async def test_upsert_empty_list_is_noop() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        raise AssertionError("no request expected for empty upsert")

    async with _qdrant(handler) as qdrant:
        assert await qdrant.upsert([]) == 0


async def test_upsert_rejects_wrong_dimension() -> None:
    async with _qdrant(lambda r: httpx.Response(200, json={})) as qdrant:
        with pytest.raises(ValueError):
            await qdrant.upsert([Point(id="a", vector=[0.1, 0.2])])


async def test_search_parses_hits() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            200,
            json={
                "result": [
                    {"id": "a", "score": 0.99, "payload": {"text": "cat"}},
                    {"id": "b", "score": 0.42, "payload": {}},
                ]
            },
        )

    async with _qdrant(handler) as qdrant:
        hits = await qdrant.search([0.1, 0.2, 0.3], limit=2)

    assert calls[0].method == "POST"
    assert calls[0].url.path == f"/collections/{COLLECTION}/points/search"
    assert json.loads(calls[0].content) == {
        "vector": [0.1, 0.2, 0.3],
        "limit": 2,
        "with_payload": True,
    }
    assert [h.id for h in hits] == ["a", "b"]
    assert hits[0].score == pytest.approx(0.99)
    assert hits[0].payload == {"text": "cat"}


async def test_search_rejects_invalid_limit_and_dimension() -> None:
    async with _qdrant(lambda r: httpx.Response(200, json={"result": []})) as qdrant:
        with pytest.raises(ValueError):
            await qdrant.search([0.1, 0.2, 0.3], limit=0)
        with pytest.raises(ValueError):
            await qdrant.search([0.1, 0.2])


async def test_retrieve_returns_points() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"/collections/{COLLECTION}/points"
        return httpx.Response(
            200, json={"result": [{"id": "a", "payload": {"text": "stored"}}]}
        )

    async with _qdrant(handler) as qdrant:
        points = await qdrant.retrieve(["a"])

    assert points == [{"id": "a", "payload": {"text": "stored"}}]


async def test_delete_posts_ids_and_returns_count() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"result": {"status": "completed"}})

    async with _qdrant(handler) as qdrant:
        deleted = await qdrant.delete(["a", "b"])

    assert deleted == 2
    assert calls[0].url.path == f"/collections/{COLLECTION}/points/delete"
    assert json.loads(calls[0].content) == {"points": ["a", "b"]}


async def test_http_error_becomes_qdrant_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    async with _qdrant(handler) as qdrant:
        with pytest.raises(QdrantError):
            await qdrant.upsert([Point(id="a", vector=[0.1, 0.2, 0.3])])


async def test_transport_error_becomes_qdrant_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with _qdrant(handler) as qdrant:
        with pytest.raises(QdrantError):
            await qdrant.ensure_collection()


async def test_is_ready_reflects_status() -> None:
    ready = lambda r: httpx.Response(200, json={"status": "ready"})
    down = lambda r: httpx.Response(500)

    async with _qdrant(ready) as qdrant:
        assert await qdrant.is_ready() is True
    async with _qdrant(down) as qdrant:
        assert await qdrant.is_ready() is False


async def test_is_ready_applies_timeout_override() -> None:
    """The optional ``timeout`` bounds the readiness probe for that one call."""
    seen: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.extensions["timeout"]["read"])
        return httpx.Response(200, json={"status": "ready"})

    async with _qdrant(handler) as qdrant:
        assert await qdrant.is_ready(timeout=2.5) is True

    assert seen == [2.5]


async def test_is_ready_reports_transport_failure_as_not_ready() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with _qdrant(handler) as qdrant:
        assert await qdrant.is_ready() is False
