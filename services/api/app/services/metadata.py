"""Metadata repository: durable document + ingestion-job operations (Task 019).

A thin async repository over the PostgreSQL metadata schema
(:mod:`app.models`). Each method is a single unit of work: it opens a session,
runs inside **one transaction** and commits on success, rolling back on any
error. Callers therefore get atomic operations and never manage sessions or
transactions themselves; a failed statement cannot leave a half-written row.

:class:`MetadataStore` is the strict repository. :class:`MetadataRecorder`
(Task 020) is the **best-effort** facade the ingestion path and the ARQ worker
use: it wraps an *optional* store, is a no-op when PostgreSQL is not configured,
and swallows :class:`~app.db.DatabaseError` so a missing or unreachable database
can never fail an ingestion, a job or a request. PostgreSQL, Qdrant and Redis
share no distributed transaction, so the catalogue is written *after* the
authoritative store has changed and is allowed to lag or miss entirely (eventual
consistency, never claimed as atomic). See ``docs/TASK_020_REPORT.md`` for the
documented failure strategy.
"""

from __future__ import annotations

import logging

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import DatabaseError, get_session_factory
from app.models import Document, IngestionJob

logger = logging.getLogger(__name__)


class MetadataStore:
    """Transactional operations over the document + ingestion-job tables.

    Every method wraps its SQLAlchemy calls so a driver/constraint failure
    surfaces as :class:`app.db.DatabaseError` rather than leaking a raw
    ``sqlalchemy.exc`` exception to callers.
    """

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def upsert_document(
        self,
        document_id: str,
        *,
        source_type: str,
        source_uri: str | None = None,
        status: str = "ready",
        chunk_count: int = 0,
        ingestion_job_id: str | None = None,
    ) -> Document:
        """Insert or update the metadata row for ``document_id``; return it.

        Idempotent by primary key: re-ingesting a document (same id) updates the
        existing row instead of creating a duplicate, matching the
        deterministic-id replacement used by the vector store.
        """
        async with self._session_factory() as session:
            try:
                async with session.begin():
                    document = await session.get(Document, document_id)
                    if document is None:
                        document = Document(id=document_id)
                        session.add(document)
                    document.source_type = source_type
                    document.source_uri = source_uri
                    document.status = status
                    document.chunk_count = chunk_count
                    document.ingestion_job_id = ingestion_job_id
            except SQLAlchemyError as exc:
                raise DatabaseError("failed to upsert document") from exc
        return document

    async def get_document(self, document_id: str) -> Document | None:
        """Return the document row for ``document_id``, or ``None``."""
        async with self._session_factory() as session:
            try:
                return await session.get(Document, document_id)
            except SQLAlchemyError as exc:
                raise DatabaseError("failed to read document") from exc

    async def list_documents(
        self,
        *,
        source_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Document]:
        """Return documents, newest first, optionally filtered by ``source_type``."""
        stmt = (
            select(Document)
            .order_by(Document.created_at.desc(), Document.id)
            .limit(limit)
            .offset(offset)
        )
        if source_type is not None:
            stmt = stmt.where(Document.source_type == source_type)
        async with self._session_factory() as session:
            try:
                result = await session.execute(stmt)
                return list(result.scalars().all())
            except SQLAlchemyError as exc:
                raise DatabaseError("failed to list documents") from exc

    async def count_documents(self, *, source_type: str | None = None) -> int:
        """Return the number of documents, optionally filtered by ``source_type``."""
        stmt = select(func.count()).select_from(Document)
        if source_type is not None:
            stmt = stmt.where(Document.source_type == source_type)
        async with self._session_factory() as session:
            try:
                return int((await session.execute(stmt)).scalar_one())
            except SQLAlchemyError as exc:
                raise DatabaseError("failed to count documents") from exc

    async def delete_document(self, document_id: str) -> bool:
        """Delete the document row; return ``True`` if a row was removed."""
        async with self._session_factory() as session:
            try:
                async with session.begin():
                    document = await session.get(Document, document_id)
                    if document is None:
                        return False
                    await session.delete(document)
            except SQLAlchemyError as exc:
                raise DatabaseError("failed to delete document") from exc
        return True

    async def upsert_job(
        self,
        job_id: str,
        *,
        function: str,
        source_type: str | None = None,
        source_uri: str | None = None,
        status: str = "queued",
    ) -> IngestionJob:
        """Insert or update the row for ingestion job ``job_id``; return it."""
        async with self._session_factory() as session:
            try:
                async with session.begin():
                    job = await session.get(IngestionJob, job_id)
                    if job is None:
                        job = IngestionJob(id=job_id)
                        session.add(job)
                    job.function = function
                    job.source_type = source_type
                    job.source_uri = source_uri
                    job.status = status
            except SQLAlchemyError as exc:
                raise DatabaseError("failed to upsert job") from exc
        return job

    async def set_job_status(
        self, job_id: str, *, status: str, error: str | None = None
    ) -> IngestionJob | None:
        """Update a job's status (and optional failure reason); ``None`` if absent."""
        async with self._session_factory() as session:
            try:
                async with session.begin():
                    job = await session.get(IngestionJob, job_id)
                    if job is None:
                        return None
                    job.status = status
                    job.error = error
            except SQLAlchemyError as exc:
                raise DatabaseError("failed to update job status") from exc
        return job

    async def get_job(self, job_id: str) -> IngestionJob | None:
        """Return the ingestion job row for ``job_id``, or ``None``."""
        async with self._session_factory() as session:
            try:
                return await session.get(IngestionJob, job_id)
            except SQLAlchemyError as exc:
                raise DatabaseError("failed to read job") from exc


class MetadataRecorder:
    """Best-effort, non-fatal writer over an **optional** :class:`MetadataStore`.

    Every method is a no-op when no store is configured and swallows
    :class:`DatabaseError` (logging a warning), so a missing or unreachable
    PostgreSQL can never fail an ingestion, a background job or a request. The
    vector store (Qdrant) stays authoritative for retrieval; this recorder keeps
    the PostgreSQL catalogue as a durable, *eventually consistent* index over it.
    """

    def __init__(self, store: MetadataStore | None) -> None:
        self._store = store

    @property
    def enabled(self) -> bool:
        """True when a store is configured, i.e. metadata is actually recorded."""
        return self._store is not None

    async def record_document(
        self,
        document_id: str,
        *,
        source_type: str,
        source_uri: str | None = None,
        chunk_count: int = 0,
        status: str = "ready",
    ) -> None:
        """Upsert a document row after its chunks are safely in the vector store."""
        if self._store is None:
            return
        try:
            await self._store.upsert_document(
                document_id,
                source_type=source_type,
                source_uri=source_uri,
                status=status,
                chunk_count=chunk_count,
            )
        except DatabaseError as exc:
            logger.warning(
                "Metadata write failed for document %s (vectors retained): %s",
                document_id,
                exc,
            )

    async def forget_document(self, document_id: str) -> None:
        """Delete a document row after its vectors are gone (best effort)."""
        if self._store is None:
            return
        try:
            await self._store.delete_document(document_id)
        except DatabaseError as exc:
            logger.warning(
                "Metadata delete failed for document %s (row may be stale): %s",
                document_id,
                exc,
            )

    async def record_job(
        self,
        job_id: str,
        *,
        function: str,
        source_type: str | None = None,
        source_uri: str | None = None,
        status: str = "queued",
    ) -> None:
        """Insert or update a job row; used at enqueue and at job start."""
        if self._store is None:
            return
        try:
            await self._store.upsert_job(
                job_id,
                function=function,
                source_type=source_type,
                source_uri=source_uri,
                status=status,
            )
        except DatabaseError as exc:
            logger.warning("Metadata write failed for job %s: %s", job_id, exc)

    async def record_job_status(
        self, job_id: str, *, status: str, error: str | None = None
    ) -> None:
        """Update a job's status (and optional failure reason); no-op if no row."""
        if self._store is None:
            return
        try:
            await self._store.set_job_status(job_id, status=status, error=error)
        except DatabaseError as exc:
            logger.warning("Metadata status update failed for job %s: %s", job_id, exc)


def build_metadata_store(
    session_factory: async_sessionmaker[AsyncSession],
) -> MetadataStore:
    """Assemble a :class:`MetadataStore` from a session factory."""
    return MetadataStore(session_factory)


def build_metadata_recorder(
    session_factory: async_sessionmaker[AsyncSession] | None,
) -> MetadataRecorder:
    """Build a recorder over ``session_factory``, or a disabled one when it is ``None``."""
    store = MetadataStore(session_factory) if session_factory is not None else None
    return MetadataRecorder(store)


async def get_metadata_recorder(request: Request) -> MetadataRecorder:
    """FastAPI dependency returning the lifespan-managed metadata recorder.

    Mirrors :func:`app.clients.get_http_client`: created lazily and cached on
    ``app.state`` when the lifespan did not run (tests). Always returns a
    recorder - a *disabled* one when PostgreSQL is not configured - so callers
    never branch on ``None``.
    """
    recorder = getattr(request.app.state, "metadata_recorder", None)
    if recorder is None:
        factory = await get_session_factory(request)
        recorder = build_metadata_recorder(factory)
        request.app.state.metadata_recorder = recorder
    return recorder
