"""Lifecycle-managed HTTP clients shared across the application.

A single pooled ``httpx.AsyncClient`` is created during FastAPI startup and
closed on shutdown (see ``app.main.lifespan``). It is exposed to request
handlers as a dependency so the same connection pool is reused everywhere
instead of a fresh client being built per call.
"""

from __future__ import annotations

import httpx
from fastapi import Request

from app.config import Settings, get_settings


def create_http_client(settings: Settings | None = None) -> httpx.AsyncClient:
    """Build the pooled HTTP client used for the application's lifetime.

    A default timeout is applied here, but individual requests override it
    (chat and embedding calls use different budgets), so callers pass an
    explicit ``timeout`` where it matters.
    """
    settings = settings or get_settings()
    return httpx.AsyncClient(
        timeout=httpx.Timeout(settings.ollama_timeout_seconds),
        limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
    )


async def get_http_client(request: Request) -> httpx.AsyncClient:
    """FastAPI dependency returning the lifespan-managed HTTP client.

    When the lifespan startup did not run — for example tests that drive the app
    through ``httpx.ASGITransport``, which skips lifespan events — a client is
    created lazily and cached on ``app.state`` so the same instance is reused.
    """
    client = getattr(request.app.state, "http_client", None)
    if client is None:
        client = create_http_client()
        request.app.state.http_client = client
    return client
