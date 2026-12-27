"""Tests for health endpoints.

These need no external dependencies and no models. The degraded-readiness test
points the app at an unreachable Ollama host, so it never contacts a real server.
"""

from __future__ import annotations

import httpx
import pytest
from httpx import ASGITransport

from app.config import Settings
from app.main import app
from app.routers import health as health_module


@pytest.fixture
async def client():
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_health_returns_ok(client: httpx.AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_ready_returns_status(client: httpx.AsyncClient) -> None:
    resp = await client.get("/health/ready")
    body = resp.json()
    assert "status" in body
    assert "checks" in body
    # Status code depends on whether Ollama happens to be running;
    # both 200 and 503 are valid responses from this endpoint.
    assert resp.status_code in (200, 503)


async def test_ready_reports_degraded_when_ollama_unreachable(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    unreachable = Settings(_env_file=None)  # type: ignore[call-arg]
    unreachable.ollama_host = "http://127.0.0.1:1"
    monkeypatch.setattr(health_module, "get_settings", lambda: unreachable)

    resp = await client.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json() == {"status": "degraded", "checks": {"ollama": "unreachable"}}
