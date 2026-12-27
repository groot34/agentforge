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
from app.services.qdrant import QdrantClient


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


def create_fetch_client(settings: Settings | None = None) -> httpx.AsyncClient:
    """Build the HTTP client dedicated to untrusted URL fetches.

    A fetched URL is pinned to a validated IP literal, so its connection pool
    would be keyed by that IP. Two different hostnames that happen to share an
    IP must never reuse each other's TLS connection (one host's SNI/``Host``
    sent over a connection negotiated for another), so keep-alive is disabled
    here and every hop opens a fresh connection. TLS verification keeps httpx's
    secure default - nothing here weakens certificate validation.

    This client is kept separate from the pooled :func:`create_http_client` so
    the Ollama/Qdrant connection pooling is unaffected.
    """
    settings = settings or get_settings()
    return httpx.AsyncClient(
        timeout=httpx.Timeout(settings.fetch_timeout_seconds),
        limits=httpx.Limits(max_connections=10, max_keepalive_connections=0),
    )


async def get_fetch_client(request: Request) -> httpx.AsyncClient:
    """FastAPI dependency returning the lifespan-managed URL-fetch client.

    Mirrors :func:`get_http_client`: created lazily and cached on ``app.state``
    when the lifespan did not run (tests).
    """
    client = getattr(request.app.state, "fetch_client", None)
    if client is None:
        client = create_fetch_client()
        request.app.state.fetch_client = client
    return client


def create_qdrant_client(
    settings: Settings | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> QdrantClient:
    """Build the Qdrant client, reusing the shared HTTP connection pool.

    The Qdrant client has no connection lifecycle of its own — it borrows the
    lifespan-managed ``httpx.AsyncClient`` — so its "lifecycle" is the shared
    client's: created on startup, closed on shutdown.
    """
    settings = settings or get_settings()
    if http_client is None:
        http_client = create_http_client(settings)
    return QdrantClient(
        base_url=settings.qdrant_url,
        collection=settings.qdrant_collection,
        vector_size=settings.ollama_embed_dim,
        http_client=http_client,
        timeout=settings.qdrant_timeout_seconds,
    )


async def get_qdrant_client(request: Request) -> QdrantClient:
    """FastAPI dependency returning the lifespan-managed Qdrant client.

    Mirrors :func:`get_http_client`: if the lifespan did not run (tests), the
    client is created lazily and cached on ``app.state``.
    """
    client = getattr(request.app.state, "qdrant_client", None)
    if client is None:
        http_client = await get_http_client(request)
        client = create_qdrant_client(get_settings(), http_client)
        request.app.state.qdrant_client = client
    return client
