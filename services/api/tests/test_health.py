"""Tests for the health endpoints.

No external dependency and no model is needed: the readiness probe's HTTP and
Qdrant clients are supplied through the app's dependency overrides, backed by an
``httpx.MockTransport`` that fakes Ollama (``/api/version``) and Qdrant
(``/readyz``). Healthy, unreachable, timeout and unhealthy responses are all
exercised without a live server.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import httpx
import pytest
from httpx import ASGITransport

from app.clients import get_http_client, get_qdrant_client
from app.main import app
from app.services.qdrant import QdrantClient

Handler = Callable[[httpx.Request], httpx.Response]

OLLAMA_PATH = "/api/version"
QDRANT_PATH = "/readyz"


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


def _handler(*, ollama: str = "ok", qdrant: str = "ok") -> Handler:
    """Build a MockTransport handler for the two dependency probes.

    ``ollama``/``qdrant`` select the simulated response for that dependency:
    ``"ok"`` (200), ``"unreachable"`` (connection refused), ``"timeout"`` (read
    timeout) or ``"unhealthy"`` (a non-2xx, non-JSON body).
    """

    def handler(request: httpx.Request) -> httpx.Response:
        target = ollama if request.url.path == OLLAMA_PATH else qdrant
        if target == "ok":
            return httpx.Response(200, json={"status": "ready"})
        if target == "unreachable":
            raise httpx.ConnectError("connection refused", request=request)
        if target == "timeout":
            raise httpx.ReadTimeout("timed out", request=request)
        if target == "unhealthy":
            return httpx.Response(503, text="<<<not-json>>>")
        raise AssertionError(f"unknown dependency spec: {target}")

    return handler


@asynccontextmanager
async def _dependencies(handler: Handler) -> AsyncIterator[list[httpx.Request]]:
    """Install mock HTTP + Qdrant clients on the app for the duration of a test.

    Records every outgoing probe request so tests can assert the paths and the
    timeouts applied.
    """
    calls: list[httpx.Request] = []

    def recording_handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    mock_http = httpx.AsyncClient(transport=httpx.MockTransport(recording_handler))
    mock_qdrant = QdrantClient(
        base_url="http://qdrant.test",
        collection="agentforge_chunks",
        vector_size=768,
        http_client=mock_http,
    )
    app.dependency_overrides[get_http_client] = lambda: mock_http
    app.dependency_overrides[get_qdrant_client] = lambda: mock_qdrant
    try:
        yield calls
    finally:
        app.dependency_overrides.clear()
        await mock_http.aclose()


async def test_health_returns_ok(client: httpx.AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_health_is_liveness_only_and_ignores_dependencies(
    client: httpx.AsyncClient,
) -> None:
    """Liveness stays 200 even when both dependencies are down."""
    async with _dependencies(_handler(ollama="unreachable", qdrant="unreachable")):
        resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_ready_when_all_dependencies_healthy(client: httpx.AsyncClient) -> None:
    async with _dependencies(_handler()) as calls:
        resp = await client.get("/health/ready")

    assert resp.status_code == 200
    assert resp.json() == {"status": "ready", "checks": {"ollama": "ok", "qdrant": "ok"}}
    # Each dependency is probed exactly once, with a bounded timeout.
    assert sorted(call.url.path for call in calls) == [OLLAMA_PATH, QDRANT_PATH]
    for call in calls:
        assert call.extensions["timeout"]["read"] == 5.0


async def test_ready_degraded_when_qdrant_unavailable(client: httpx.AsyncClient) -> None:
    """Ollama healthy, Qdrant unreachable -> 503 with per-dependency detail."""
    async with _dependencies(_handler(qdrant="unreachable")):
        resp = await client.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "degraded",
        "checks": {"ollama": "ok", "qdrant": "unavailable"},
    }


async def test_ready_degraded_when_qdrant_times_out(client: httpx.AsyncClient) -> None:
    async with _dependencies(_handler(qdrant="timeout")):
        resp = await client.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "degraded",
        "checks": {"ollama": "ok", "qdrant": "unavailable"},
    }


async def test_ready_degraded_when_qdrant_response_is_unhealthy(
    client: httpx.AsyncClient,
) -> None:
    """A non-2xx / malformed Qdrant response is treated as not ready, not a crash."""
    async with _dependencies(_handler(qdrant="unhealthy")):
        resp = await client.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "degraded",
        "checks": {"ollama": "ok", "qdrant": "unavailable"},
    }


async def test_ready_degraded_when_ollama_unreachable_qdrant_healthy(
    client: httpx.AsyncClient,
) -> None:
    async with _dependencies(_handler(ollama="unreachable")):
        resp = await client.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "degraded",
        "checks": {"ollama": "unreachable", "qdrant": "ok"},
    }


async def test_ready_degraded_when_both_dependencies_unavailable(
    client: httpx.AsyncClient,
) -> None:
    async with _dependencies(_handler(ollama="unreachable", qdrant="unreachable")):
        resp = await client.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "degraded",
        "checks": {"ollama": "unreachable", "qdrant": "unavailable"},
    }
