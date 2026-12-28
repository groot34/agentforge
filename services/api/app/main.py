"""AgentForge API entrypoint."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.clients import (
    create_fetch_client,
    create_http_client,
    create_qdrant_client,
    create_redis_pool,
)
from app.config import Settings, get_settings
from app.db import create_db_engine, create_session_factory, init_models
from app.routers import chat, documents, health, jobs, vector
from app.services.github_fetch import GitHubError
from app.services.metadata import build_metadata_recorder
from app.services.ollama import OllamaError
from app.services.qdrant import QdrantClient, QdrantError
from app.services.queue import QueueError
from app.services.uploads import UploadError
from app.services.url_fetch import FetchError

logger = logging.getLogger(__name__)


async def _ensure_vector_collection(client: QdrantClient) -> None:
    """Best-effort collection bootstrap.

    Qdrant being down must not stop the API from starting: the store is only
    needed once a vector request arrives. A failure here is logged and retried
    implicitly on the next startup; vector endpoints surface QdrantError as 503.
    """
    try:
        created = await client.ensure_collection()
    except QdrantError as exc:
        logger.warning("Qdrant unavailable at startup; collection not ensured: %s", exc)
        return
    if created:
        logger.info("Qdrant collection '%s' created", client.collection)
    else:
        logger.info("Qdrant collection '%s' already present", client.collection)


async def _try_create_redis_pool(settings: Settings):
    """Best-effort ARQ Redis pool creation.

    Redis backs the background job queue, but the API can still serve the
    synchronous endpoints and report degraded readiness without it, so a
    connection failure at startup is logged rather than fatal (the pool is
    retried lazily by the job endpoints and the readiness probe).
    """
    try:
        pool = await create_redis_pool(settings)
    except (TimeoutError, RedisError, OSError) as exc:
        logger.warning("Redis unavailable at startup; job queue not connected: %s", exc)
        return None
    logger.info("Redis job queue pool initialised (queue=%s)", settings.job_queue_name)
    return pool


async def _ensure_metadata_schema(engine: AsyncEngine) -> None:
    """Best-effort, additive metadata-schema bootstrap.

    Postgres is the durable metadata store, but the store is optional in this
    phase (ingestion is not yet wired to write to it) and the API can serve every
    endpoint without it. An unreachable database is therefore logged, not fatal:
    the engine stays lazy and readiness reports Postgres unavailable. The
    bootstrap is idempotent and only ever creates *missing* tables, so an
    existing database is never altered or emptied.
    """
    try:
        await init_models(engine)
    except (SQLAlchemyError, OSError) as exc:
        logger.warning("Postgres unavailable at startup; metadata schema not ensured: %s", exc)
        return
    logger.info("Metadata schema ensured (documents, ingestion_jobs)")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Create app-scoped resources on startup and release them on shutdown.

    The shared HTTP client lives for the whole application lifetime so its
    connection pool is reused across requests — shared by the Ollama service,
    the Qdrant client and the health checks. Closing it on shutdown releases the
    pool for both services (the Qdrant client borrows the same client and has no
    separate connection of its own).

    A second, dedicated client handles untrusted URL fetches: it is pinned to
    validated IPs and deliberately not keep-alive pooled, so it is kept separate
    from the shared pool.

    The ARQ Redis pool backs the background job queue. Redis being down does not
    stop the API from starting (the synchronous endpoints keep working and
    readiness reports it), so its creation is best-effort.

    The PostgreSQL engine backs the durable metadata store (documents + ingestion
    jobs). It is optional: without ``database_url`` it is ``None`` and nothing
    changes. When configured, an unreachable database does not stop startup
    either — the engine connects lazily and readiness reports Postgres
    unavailable — so synchronous and asynchronous ingestion keep working.
    """
    settings = get_settings()
    app.state.http_client = create_http_client(settings)
    logger.info("Shared HTTP client initialised (ollama_host=%s)", settings.ollama_host)

    app.state.fetch_client = create_fetch_client(settings)

    app.state.qdrant_client = create_qdrant_client(settings, app.state.http_client)
    logger.info("Qdrant client initialised (qdrant_url=%s)", settings.qdrant_url)
    await _ensure_vector_collection(app.state.qdrant_client)

    app.state.redis_pool = await _try_create_redis_pool(settings)

    # PostgreSQL metadata store (Task 019). Optional: without ``database_url`` no
    # engine is created and the API runs exactly as before. When configured, the
    # engine (and its session factory) live for the whole application lifetime,
    # mirroring the other clients, and the schema is bootstrapped additively.
    app.state.db_engine = create_db_engine(settings)
    if app.state.db_engine is not None:
        app.state.db_session_factory = create_session_factory(app.state.db_engine)
        logger.info("Metadata database engine initialised")
        await _ensure_metadata_schema(app.state.db_engine)
    else:
        app.state.db_session_factory = None
        logger.info("Metadata database not configured; running without Postgres metadata")

    # Best-effort catalogue writer (Task 020). Disabled - a no-op - when Postgres
    # is unconfigured, so request handlers and the ingestion service can record
    # document/job metadata without ever branching on (or requiring) a database.
    app.state.metadata_recorder = build_metadata_recorder(app.state.db_session_factory)

    try:
        yield
    finally:
        engine = getattr(app.state, "db_engine", None)
        if engine is not None:
            await engine.dispose()
            logger.info("Metadata database engine disposed")
        pool = getattr(app.state, "redis_pool", None)
        if pool is not None:
            await pool.aclose()
            logger.info("Redis job queue pool closed")
        await app.state.fetch_client.aclose()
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

    @app.exception_handler(QdrantError)
    async def _qdrant_error_handler(_: Request, exc: QdrantError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @app.exception_handler(OllamaError)
    async def _ollama_error_handler(_: Request, exc: OllamaError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @app.exception_handler(UploadError)
    async def _upload_error_handler(_: Request, exc: UploadError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})

    @app.exception_handler(FetchError)
    async def _fetch_error_handler(_: Request, exc: FetchError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})

    @app.exception_handler(GitHubError)
    async def _github_error_handler(_: Request, exc: GitHubError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})

    @app.exception_handler(QueueError)
    async def _queue_error_handler(_: Request, exc: QueueError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    app.include_router(health.router)
    app.include_router(vector.router)
    app.include_router(documents.router)
    app.include_router(jobs.router)
    app.include_router(chat.router)
    return app


app = create_app()
