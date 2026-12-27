"""Health check endpoints.

``/health`` is a liveness probe — it only reports that the process is up.

``/health/ready`` is a readiness probe. Today it verifies Ollama, the only
external dependency the API actually uses in Phase 1. Postgres, Qdrant and Redis
clients do not exist yet, so no checks for them are performed — this is a
documented gap, not an oversight. Those checks are added in Phase 2 alongside
the clients themselves.
"""

import logging
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from app.clients import get_http_client
from app.config import get_settings

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict:
    """Liveness probe — process is up."""
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(
    client: Annotated[httpx.AsyncClient, Depends(get_http_client)],
) -> JSONResponse:
    """Readiness probe — core dependencies reachable.

    Checks Ollama, the only external dependency implemented so far. Postgres,
    Qdrant and Redis are intentionally NOT checked because their clients do not
    exist yet; they are added here in Phase 2.
    """
    settings = get_settings()
    checks: dict[str, str] = {}
    ok = True

    try:
        resp = await client.get(f"{settings.ollama_host}/api/version", timeout=5.0)
        resp.raise_for_status()
        checks["ollama"] = "ok"
    except (httpx.HTTPError, OSError) as exc:
        logger.warning("readiness check failed: ollama unreachable: %s", exc)
        checks["ollama"] = "unreachable"
        ok = False

    return JSONResponse(
        status_code=status.HTTP_200_OK if ok else status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"status": "ready" if ok else "degraded", "checks": checks},
    )
