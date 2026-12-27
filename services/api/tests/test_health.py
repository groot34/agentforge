"""Tests for the health endpoints.

No external dependency and no model is needed: the readiness probe's HTTP and
Qdrant clients are supplied through the app's dependency overrides, backed by an
``httpx.MockTransport`` that fakes Ollama (``/api/version``) and Qdrant
(``/readyz``), and the ARQ Redis pool is installed on ``app.state`` as an
in-memory fake. Healthy, unreachable, timeout and unhealthy responses are all
exercised without a live server.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Self

import httpx
import pytest
from httpx import ASGITransport
from sqlalchemy.exc import SQLAlchemyError

from app.clients import get_http_client, get_qdrant_client
from app.main import app
from app.routers import health
from app.services.qdrant import QdrantClient

Handler = Callable[[httpx.Request], httpx.Response]

OLLAMA_PATH = "/api/version"
QDRANT_PATH = "/readyz"


class _FakeRedisPool:
    """Minimal stand-in for the ARQ Redis pool used by the readiness probe."""

    def __init__(self, *, fail_ping: bool = False, ping_delay: float = 0.0) -> None:
        self.fail_ping = fail_ping
        self.ping_delay = ping_delay
        self.ping_calls = 0

    async def ping(self):
        self.ping_calls += 1
        if self.ping_delay:
            await asyncio.sleep(self.ping_delay)
        if self.fail_ping:
            raise ConnectionError("redis down")
        return True


class _FakeConnection:
    """Async-context-manager connection returned by :class:`_FakeEngine`."""

    def __init__(self, engine: _FakeEngine) -> None:
        self._engine = engine

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_exc: object) -> bool:
        return False

    async def execute(self, *_args: object, **_kwargs: object) -> None:
        if self._engine.delay:
            await asyncio.sleep(self._engine.delay)
        if self._engine.fail:
            raise SQLAlchemyError("postgres down")


class _FakeEngine:
    """Stand-in for the SQLAlchemy async engine used by the readiness probe."""

    def __init__(self, *, fail: bool = False, delay: float = 0.0) -> None:
        self.fail = fail
        self.delay = delay

    def connect(self) -> _FakeConnection:
        return _FakeConnection(self)


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


def _handler(*, ollama: str = "ok", qdrant: str = "ok") -> Handler:
    """Build a MockTransport handler for the two HTTP dependency probes.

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
async def _dependencies(
    handler: Handler, *, redis: _FakeRedisPool | None = None
) -> AsyncIterator[list[httpx.Request]]:
    """Install mock HTTP, Qdrant and Redis dependencies on the app for one test.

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
    previous_pool = getattr(app.state, "redis_pool", None)
    app.state.redis_pool = redis or _FakeRedisPool()
    app.dependency_overrides[get_http_client] = lambda: mock_http
    app.dependency_overrides[get_qdrant_client] = lambda: mock_qdrant
    try:
        yield calls
    finally:
        app.dependency_overrides.clear()
        app.state.redis_pool = previous_pool
        await mock_http.aclose()


async def test_health_returns_ok(client: httpx.AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_health_is_liveness_only_and_ignores_dependencies(
    client: httpx.AsyncClient,
) -> None:
    """Liveness stays 200 even when every dependency is down."""
    async with _dependencies(
        _handler(ollama="unreachable", qdrant="unreachable"),
        redis=_FakeRedisPool(fail_ping=True),
    ):
        resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_ready_when_all_dependencies_healthy(client: httpx.AsyncClient) -> None:
    pool = _FakeRedisPool()
    async with _dependencies(_handler(), redis=pool) as calls:
        resp = await client.get("/health/ready")

    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ready",
        "checks": {"ollama": "ok", "qdrant": "ok", "redis": "ok"},
    }
    # Each HTTP dependency is probed exactly once, with a bounded timeout.
    assert sorted(call.url.path for call in calls) == [OLLAMA_PATH, QDRANT_PATH]
    for call in calls:
        assert call.extensions["timeout"]["read"] == 5.0
    # Redis is pinged exactly once.
    assert pool.ping_calls == 1


async def test_ready_degraded_when_qdrant_unavailable(client: httpx.AsyncClient) -> None:
    """Ollama healthy, Qdrant unreachable -> 503 with per-dependency detail."""
    async with _dependencies(_handler(qdrant="unreachable")):
        resp = await client.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "degraded",
        "checks": {"ollama": "ok", "qdrant": "unavailable", "redis": "ok"},
    }


async def test_ready_degraded_when_qdrant_times_out(client: httpx.AsyncClient) -> None:
    async with _dependencies(_handler(qdrant="timeout")):
        resp = await client.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "degraded",
        "checks": {"ollama": "ok", "qdrant": "unavailable", "redis": "ok"},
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
        "checks": {"ollama": "ok", "qdrant": "unavailable", "redis": "ok"},
    }


async def test_ready_degraded_when_ollama_unreachable_qdrant_healthy(
    client: httpx.AsyncClient,
) -> None:
    async with _dependencies(_handler(ollama="unreachable")):
        resp = await client.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "degraded",
        "checks": {"ollama": "unreachable", "qdrant": "ok", "redis": "ok"},
    }


async def test_ready_degraded_when_redis_unavailable(client: httpx.AsyncClient) -> None:
    """Ollama + Qdrant healthy, Redis unreachable -> 503 with redis flagged."""
    async with _dependencies(_handler(), redis=_FakeRedisPool(fail_ping=True)):
        resp = await client.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "degraded",
        "checks": {"ollama": "ok", "qdrant": "ok", "redis": "unavailable"},
    }


async def test_ready_degraded_when_redis_times_out(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A ping that exceeds the readiness budget is reported, not hung on."""
    monkeypatch.setattr(health, "READINESS_TIMEOUT_SECONDS", 0.05)
    pool = _FakeRedisPool(ping_delay=0.5)
    async with _dependencies(_handler(), redis=pool):
        resp = await client.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "degraded",
        "checks": {"ollama": "ok", "qdrant": "ok", "redis": "unavailable"},
    }


async def test_ready_degraded_when_both_dependencies_unavailable(
    client: httpx.AsyncClient,
) -> None:
    async with _dependencies(
        _handler(ollama="unreachable", qdrant="unreachable"),
        redis=_FakeRedisPool(fail_ping=True),
    ):
        resp = await client.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "degraded",
        "checks": {
            "ollama": "unreachable",
            "qdrant": "unavailable",
            "redis": "unavailable",
        },
    }


@asynccontextmanager
async def _postgres(engine: _FakeEngine) -> AsyncIterator[None]:
    """Install a fake Postgres engine on ``app.state`` for one test.

    The readiness probe reads the lifespan-managed engine off ``app.state`` via
    :func:`app.db.get_db_engine`, so installing (and restoring) it here exercises
    the optional Postgres branch without a live database.
    """
    previous = getattr(app.state, "db_engine", None)
    app.state.db_engine = engine
    try:
        yield
    finally:
        app.state.db_engine = previous


async def test_ready_omits_postgres_when_unconfigured(client: httpx.AsyncClient) -> None:
    """With no DSN configured the probe reports no ``postgres`` key (unchanged)."""
    async with _dependencies(_handler()):
        resp = await client.get("/health/ready")
    assert resp.status_code == 200
    assert resp.json()["checks"] == {"ollama": "ok", "qdrant": "ok", "redis": "ok"}


async def test_ready_reports_postgres_when_configured_and_reachable(
    client: httpx.AsyncClient,
) -> None:
    async with _dependencies(_handler()), _postgres(_FakeEngine()):
        resp = await client.get("/health/ready")
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ready",
        "checks": {"ollama": "ok", "qdrant": "ok", "redis": "ok", "postgres": "ok"},
    }


async def test_ready_degraded_when_postgres_unreachable(
    client: httpx.AsyncClient,
) -> None:
    async with _dependencies(_handler()), _postgres(_FakeEngine(fail=True)):
        resp = await client.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "degraded",
        "checks": {
            "ollama": "ok",
            "qdrant": "ok",
            "redis": "ok",
            "postgres": "unavailable",
        },
    }


async def test_ready_degraded_when_postgres_times_out(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(health, "READINESS_TIMEOUT_SECONDS", 0.05)
    async with _dependencies(_handler()), _postgres(_FakeEngine(delay=0.5)):
        resp = await client.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json()["checks"]["postgres"] == "unavailable"
