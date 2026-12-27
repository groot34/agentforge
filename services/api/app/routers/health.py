"""Health check endpoints.

``/health`` is a liveness probe — it only reports that the process is up. It
never contacts a dependency, so it stays ``200`` even when Ollama or Qdrant is
down; a liveness probe that failed because a dependency was unavailable would
make an orchestrator restart a perfectly healthy process.

``/health/ready`` is a readiness probe — it verifies every dependency the API
needs for normal operation: Ollama (chat + embeddings), Qdrant (the vector
store) and Redis (the background job queue). Each dependency reports its own
status under a key in ``checks`` and any failure makes the whole probe ``503``,
so an operator can see exactly which dependency is unavailable. All clients are
the lifespan-managed ones (the shared HTTP client, the Qdrant client and the ARQ
Redis pool), so a probe creates no new connection pool of its own.

The Redis check verifies only that the broker is **reachable** (so jobs can be
enqueued). It cannot tell whether a worker process is actually running and
consuming the queue — that is a separate concern, and this probe deliberately
does not conflate "Redis up" with "a worker is alive". Postgres has no client
yet, so it is not checked — a documented gap, not an oversight.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError

from app.clients import get_http_client, get_qdrant_client, get_redis_pool
from app.config import get_settings
from app.services.qdrant import QdrantClient
from app.services.queue import QueueError

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])

# Budget for a single readiness probe. Each dependency check is bounded by this
# explicit timeout so a hung dependency cannot stall readiness indefinitely.
READINESS_TIMEOUT_SECONDS = 5.0


@router.get("/health")
async def health() -> dict:
    """Liveness probe — process is up. Never contacts a dependency."""
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(
    request: Request,
    client: Annotated[httpx.AsyncClient, Depends(get_http_client)],
    qdrant: Annotated[QdrantClient, Depends(get_qdrant_client)],
) -> JSONResponse:
    """Readiness probe — every required dependency reachable.

    Checks Ollama (chat + embeddings), Qdrant (the vector store) and Redis (the
    background job queue) through their shared, lifespan-managed clients. Each
    result is reported under its own key and any failure makes the response
    ``503``. The Redis check confirms the broker is reachable — it does not
    verify a worker is running. Postgres is intentionally NOT checked because its
    client does not exist yet; it is added here in a later phase.
    """
    settings = get_settings()
    checks: dict[str, str] = {}
    ok = True

    try:
        resp = await client.get(
            f"{settings.ollama_host}/api/version", timeout=READINESS_TIMEOUT_SECONDS
        )
        resp.raise_for_status()
        checks["ollama"] = "ok"
    except (httpx.HTTPError, OSError) as exc:
        logger.warning("readiness check failed: ollama unreachable: %s", exc)
        checks["ollama"] = "unreachable"
        ok = False

    # ``is_ready`` never raises — a transport failure, timeout or any non-success
    # response is reported as not ready — so reusing it keeps a single definition
    # of "Qdrant is ready" and an unexpected response cannot break the probe.
    if await qdrant.is_ready(timeout=READINESS_TIMEOUT_SECONDS):
        checks["qdrant"] = "ok"
    else:
        logger.warning("readiness check failed: qdrant not ready")
        checks["qdrant"] = "unavailable"
        ok = False

    # Redis backs the background job queue. A pool that cannot be created (Redis
    # down at startup) or a ping that fails/times out marks the queue unavailable
    # without breaking the probe. This answers "can jobs be enqueued?", not "is a
    # worker consuming?".
    try:
        pool = await get_redis_pool(request)
        await asyncio.wait_for(pool.ping(), timeout=READINESS_TIMEOUT_SECONDS)
        checks["redis"] = "ok"
    except (TimeoutError, QueueError, RedisError, OSError) as exc:
        logger.warning("readiness check failed: redis unavailable: %s", exc)
        checks["redis"] = "unavailable"
        ok = False

    return JSONResponse(
        status_code=status.HTTP_200_OK if ok else status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"status": "ready" if ok else "degraded", "checks": checks},
    )
