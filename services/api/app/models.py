"""Relational metadata models (Phase 2, Task 019).

PostgreSQL is the durable source of truth for **document metadata** and the
**ingestion lifecycle**; Qdrant stays the vector store. These tables hold only
relational metadata - identity, provenance, status, counts and timestamps -
never embeddings, which live exclusively in Qdrant.

Two tables:

* :class:`Document` - one row per logical document, keyed by the same id that
  groups a document's chunks in the Qdrant payload, so the relational and vector
  stores can be reconciled by ``document_id``.
* :class:`IngestionJob` - one row per asynchronous ingestion job (the ARQ job
  id), so job history can survive a Redis flush instead of living only in Redis.

A document optionally references the ingestion job that produced it
(``documents.ingestion_job_id``). A job produces one document (a URL job) or
many (a GitHub job ingests one document per file), so the relationship is
many-to-one; synchronous ingestion creates documents with no job row at all.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# Allowed lifecycle values. Plain string columns with CHECK constraints (rather
# than a PostgreSQL ``ENUM`` type) keep the set evolvable with a plain additive
# change and keep the models portable for tests.
DOCUMENT_STATUSES: tuple[str, ...] = ("pending", "ingesting", "ready", "failed")
JOB_STATUSES: tuple[str, ...] = ("queued", "running", "complete", "failed")


class Base(DeclarativeBase):
    """Declarative base for the PostgreSQL metadata schema."""


class IngestionJob(Base):
    """One asynchronous ingestion job, keyed by the ARQ job id."""

    __tablename__ = "ingestion_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'complete', 'failed')",
            name="ck_ingestion_jobs_status",
        ),
        Index("ix_ingestion_jobs_status", "status"),
    )

    # The ARQ job id (``<function>:<sha256>``) - shared with the queue wrapper.
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    # ``ingest_url`` / ``ingest_github`` - the registered job function name.
    function: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="queued", server_default="queued"
    )
    source_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Source reference (URL or repository URL); never carries a credential.
    source_uri: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Sanitised failure reason - never a traceback or upstream detail.
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    documents: Mapped[list[Document]] = relationship(
        back_populates="job", passive_deletes=True
    )


class Document(Base):
    """One logical document: identity, provenance, status and chunk count."""

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'ingesting', 'ready', 'failed')",
            name="ck_documents_status",
        ),
        CheckConstraint("chunk_count >= 0", name="ck_documents_chunk_count"),
        Index("ix_documents_source_type", "source_type"),
        Index("ix_documents_status", "status"),
        Index("ix_documents_ingestion_job_id", "ingestion_job_id"),
    )

    # Primary key = the Qdrant payload ``document_id``. A ``String`` (not a UUID)
    # because GitHub ids are ``<prefix>:<owner>/<repo>:<path>`` and can be long.
    id: Mapped[str] = mapped_column(String(512), primary_key=True)
    # ``text`` / ``upload`` / ``url`` / ``github`` (route/source provenance).
    source_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="text", server_default="text"
    )
    # Source URL, repository URL or filename; optional and deliberately not unique.
    source_uri: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="ready", server_default="ready"
    )
    chunk_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    ingestion_job_id: Mapped[str | None] = mapped_column(
        ForeignKey("ingestion_jobs.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    job: Mapped[IngestionJob | None] = relationship(back_populates="documents")
