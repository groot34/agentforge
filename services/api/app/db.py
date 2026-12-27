"""PostgreSQL metadata database: async engine and session lifecycle (Task 019).

PostgreSQL is the durable metadata store (documents + ingestion jobs); Qdrant
stays the vector store. This module owns the SQLAlchemy async engine and the
session factory, created once during FastAPI startup and disposed on shutdown
(see ``app.main.lifespan``), mirroring how the HTTP, Qdrant and Redis clients are
managed.

The whole layer is **optional**: when ``Settings.database_url`` is unset (the
default) no engine is created, ingestion and retrieval are unaffected, and
readiness does not probe Postgres. When it *is* set, an unreachable database
never stops the API from starting - the failure is logged and readiness reports
it - so the synchronous endpoints keep working.
"""

from __future__ import annotations

import logging

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import Settings, get_settings
from app.models import Base

logger = logging.getLogger(__name__)


class DatabaseError(RuntimeError):
    """The metadata database is unavailable or a metadata operation failed."""


def create_db_engine(settings: Settings | None = None) -> AsyncEngine | None:
    """Build the async engine, or ``None`` when no ``database_url`` is configured.

    No connection is opened here - the engine connects lazily on first use - so
    a misconfigured or down database cannot fail startup just by constructing it.
    """
    settings = settings or get_settings()
    url = (settings.database_url or "").strip()
    if not url:
        return None
    return create_async_engine(
        url,
        pool_pre_ping=True,
        connect_args={"timeout": settings.db_connect_timeout_seconds},
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Build the async session factory bound to ``engine``."""
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_db_engine(request: Request) -> AsyncEngine | None:
    """FastAPI dependency returning the lifespan-managed engine.

    Mirrors :func:`app.clients.get_http_client`: when the lifespan did not run
    (tests) the engine is created lazily and cached on ``app.state``. Returns
    ``None`` when Postgres is not configured, so callers can skip it cleanly.
    """
    engine = getattr(request.app.state, "db_engine", None)
    if engine is None:
        engine = create_db_engine()
        request.app.state.db_engine = engine
    return engine


async def get_session_factory(
    request: Request,
) -> async_sessionmaker[AsyncSession] | None:
    """FastAPI dependency returning the session factory, or ``None`` if unconfigured."""
    factory = getattr(request.app.state, "db_session_factory", None)
    if factory is None:
        engine = await get_db_engine(request)
        factory = create_session_factory(engine) if engine is not None else None
        request.app.state.db_session_factory = factory
    return factory


async def init_models(engine: AsyncEngine) -> None:
    """Create any **missing** tables (idempotent, additive; never drops data).

    On a fresh database this creates the entire schema; on an existing one it
    only creates tables that are absent - it does **not** alter the columns of a
    table that already exists. It is deliberately not a destructive migration;
    evolving an already-populated schema is future Alembic work (see
    ``docs/TASK_019_REPORT.md`` and ``docs/DECISIONS.md``).
    """
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def ping_database(engine: AsyncEngine) -> None:
    """Open a connection and run a trivial query, raising on any failure.

    Used by the readiness probe: it answers "is the metadata database
    reachable?" without touching the schema. Any driver/connection error
    propagates to the caller, which decides how to report it.
    """
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
