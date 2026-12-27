"""AgentForge API entrypoint."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.clients import create_http_client
from app.config import get_settings
from app.routers import health

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Create app-scoped resources on startup and release them on shutdown.

    The shared HTTP client lives for the whole application lifetime so its
    connection pool is reused across requests (and shared with the Ollama
    service and health checks). Future Postgres/Qdrant/Redis clients are
    created and closed here too when they land in Phase 2.
    """
    settings = get_settings()
    app.state.http_client = create_http_client(settings)
    logger.info("Shared HTTP client initialised (ollama_host=%s)", settings.ollama_host)
    try:
        yield
    finally:
        await app.state.http_client.aclose()
        logger.info("Shared HTTP client closed")


def create_app() -> FastAPI:
    settings = get_settings()

    logging.basicConfig(
        level=settings.api_log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    app = FastAPI(
        title="AgentForge API",
        version="0.1.0",
        description="Local-first AI knowledge platform backend.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health.router)
    return app


app = create_app()
