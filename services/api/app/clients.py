"""Lifecycle-managed HTTP clients shared across the application.

A single pooled ``httpx.AsyncClient`` is created during FastAPI startup and
closed on shutdown (see ``app.main.lifespan``). It is exposed to request
handlers as a dependency so the same connection pool is reused everywhere
instead of a fresh client being built per call.
"""

from __future__ import annotations

from dataclasses import replace as _replace

import httpx
from arq.connections import ArqRedis, RedisSettings, create_pool
from fastapi import Request
from redis.exceptions import RedisError

from app.config import Settings, get_settings
from app.services.qdrant import QdrantClient
from app.services.queue import QueueError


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


def build_redis_settings(settings: Settings | None = None) -> RedisSettings:
    """Derive ARQ's Redis connection settings from the configured ``redis_url``.

    Credentials and the database number travel in the URL (via the environment),
    never in source. The connect timeout is bounded and retries kept minimal so
    an unreachable Redis fails fast instead of stalling startup or a request.
    """
    settings = settings or get_settings()
    return _replace(
        RedisSettings.from_dsn(settings.redis_url),
        conn_timeout=settings.redis_connect_timeout_seconds,
        conn_retries=1,
        conn_retry_delay=0,
    )


async def create_redis_pool(settings: Settings | None = None) -> ArqRedis:
    """Create the ARQ Redis pool used to enqueue and inspect background jobs.

    Reuses the already-running Redis 7 container (``infra/docker-compose.yml``)
    and binds the pool to the configured job queue name, so AgentForge jobs stay
    isolated from anything else sharing the Redis instance.
    """
    settings = settings or get_settings()
    return await create_pool(
        build_redis_settings(settings),
        default_queue_name=settings.job_queue_name,
    )


async def get_redis_pool(request: Request) -> ArqRedis:
    """FastAPI dependency returning the lifespan-managed ARQ Redis pool.

    Mirrors :func:`get_http_client`: created lazily and cached on ``app.state``
    when the lifespan did not run (tests). A connection failure is surfaced as
    :class:`QueueError` so the job endpoints return a precise ``503`` rather than
    an opaque ``500``.
    """
    pool = getattr(request.app.state, "redis_pool", None)
    if pool is None:
        try:
            pool = await create_redis_pool()
        except (TimeoutError, RedisError, OSError) as exc:
            raise QueueError("job queue unavailable") from exc
        request.app.state.redis_pool = pool
    return pool
