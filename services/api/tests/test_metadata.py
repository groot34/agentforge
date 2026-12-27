"""Tests for the PostgreSQL metadata layer (Phase 2, Task 019).

Two halves:

* **Schema/model unit tests** — pure metadata assertions on the SQLAlchemy
  models (table names, keys, constraints, indexes and the fact that **no**
  embedding column exists). These need no database and always run.
* **Repository integration tests** — exercised against a **live** PostgreSQL
  through :class:`app.services.metadata.MetadataStore`. They are skipped (for the
  honest reason only: the database is absent) unless a test DSN is supplied via
  the ``AGENTFORGE_TEST_DATABASE_URL`` environment variable. Point it at a
  throwaway database — the suite creates the schema and removes the rows it
  creates (they are id-prefixed), but it is not meant to run against data you
  care about.

Embeddings live only in Qdrant; nothing here stores or asserts on a vector.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.db import DatabaseError, create_session_factory, init_models, ping_database
from app.models import (
    DOCUMENT_STATUSES,
    JOB_STATUSES,
    Base,
    Document,
    IngestionJob,
)
from app.services.metadata import MetadataStore, build_metadata_store

TEST_DB_URL_ENV = "AGENTFORGE_TEST_DATABASE_URL"
# Every row this suite creates carries this prefix so teardown can remove
# exactly those rows and never touch unrelated data.
TEST_ID_PREFIX = "task019-test:"


# --------------------------------------------------------------------------- #
# Schema / model unit tests (no database)
# --------------------------------------------------------------------------- #


def test_declared_statuses_match_the_check_constraints() -> None:
    assert DOCUMENT_STATUSES == ("pending", "ingesting", "ready", "failed")
    assert JOB_STATUSES == ("queued", "running", "complete", "failed")


def test_table_names() -> None:
    assert Document.__tablename__ == "documents"
    assert IngestionJob.__tablename__ == "ingestion_jobs"
    assert set(Base.metadata.tables) == {"documents", "ingestion_jobs"}


def test_metadata_tables_store_no_embedding() -> None:
    """The relational store holds metadata only — never a vector."""
    for table in Base.metadata.tables.values():
        column_names = {column.name for column in table.columns}
        assert "embedding" not in column_names
        assert "vector" not in column_names


def test_document_columns_and_primary_key() -> None:
    table = Document.__table__
    assert [column.name for column in table.primary_key.columns] == ["id"]
    assert {column.name for column in table.columns} == {
        "id",
        "source_type",
        "source_uri",
        "status",
        "chunk_count",
        "ingestion_job_id",
        "created_at",
        "updated_at",
    }


def test_document_constraints_and_indexes() -> None:
    table = Document.__table__
    constraint_names = {constraint.name for constraint in table.constraints}
    assert {"ck_documents_status", "ck_documents_chunk_count"} <= constraint_names
    assert {
        "ix_documents_source_type",
        "ix_documents_status",
        "ix_documents_ingestion_job_id",
    } <= {index.name for index in table.indexes}


def test_ingestion_job_constraints_and_indexes() -> None:
    table = IngestionJob.__table__
    assert {constraint.name for constraint in table.constraints} >= {
        "ck_ingestion_jobs_status"
    }
    assert "ix_ingestion_jobs_status" in {index.name for index in table.indexes}


def test_document_foreign_key_to_ingestion_job_is_set_null() -> None:
    foreign_keys = list(Document.__table__.foreign_keys)
    assert len(foreign_keys) == 1
    assert foreign_keys[0].target_fullname == "ingestion_jobs.id"
    assert foreign_keys[0].ondelete == "SET NULL"


# --------------------------------------------------------------------------- #
# Repository integration tests (live PostgreSQL, else skipped)
# --------------------------------------------------------------------------- #


async def _make_engine() -> AsyncEngine:
    """Build an engine against the configured test DSN, or skip honestly."""
    url = os.environ.get(TEST_DB_URL_ENV)
    if not url:
        pytest.skip(f"{TEST_DB_URL_ENV} is not set (no live Postgres for metadata tests)")
    engine = create_async_engine(url, pool_pre_ping=True)
    try:
        await ping_database(engine)
    except (SQLAlchemyError, OSError) as exc:
        await engine.dispose()
        pytest.skip(f"Postgres not reachable: {exc}")
    await init_models(engine)
    return engine


@pytest.fixture
async def store() -> AsyncIterator[MetadataStore]:
    """A MetadataStore bound to a live database, cleaned up after the test."""
    engine = await _make_engine()
    try:
        yield build_metadata_store(create_session_factory(engine))
    finally:
        # Remove only this suite's id-prefixed rows (documents first: the FK
        # from documents to jobs uses ON DELETE SET NULL, but tidying in this
        # order keeps the intent obvious).
        async with engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM documents WHERE id LIKE :prefix"),
                {"prefix": f"{TEST_ID_PREFIX}%"},
            )
            await conn.execute(
                text("DELETE FROM ingestion_jobs WHERE id LIKE :prefix"),
                {"prefix": f"{TEST_ID_PREFIX}%"},
            )
        await engine.dispose()


def _doc_id() -> str:
    return f"{TEST_ID_PREFIX}doc:{uuid4().hex}"


def _job_id() -> str:
    return f"{TEST_ID_PREFIX}job:{uuid4().hex}"


async def test_upsert_document_inserts_then_updates(store: MetadataStore) -> None:
    doc_id = _doc_id()
    created = await store.upsert_document(
        doc_id, source_type="url", source_uri="https://example.com/a", chunk_count=3
    )
    assert created.id == doc_id
    assert created.source_type == "url"
    assert created.source_uri == "https://example.com/a"
    assert created.status == "ready"
    assert created.chunk_count == 3

    # Re-ingesting the same id updates in place instead of duplicating.
    updated = await store.upsert_document(
        doc_id,
        source_type="url",
        source_uri="https://example.com/a",
        status="ingesting",
        chunk_count=7,
    )
    assert updated.id == doc_id
    assert updated.status == "ingesting"
    assert updated.chunk_count == 7
    assert await store.count_documents(source_type="url") == 1


async def test_get_document_missing_returns_none(store: MetadataStore) -> None:
    assert await store.get_document(_doc_id()) is None


async def test_delete_document(store: MetadataStore) -> None:
    doc_id = _doc_id()
    await store.upsert_document(doc_id, source_type="text")
    assert await store.delete_document(doc_id) is True
    assert await store.get_document(doc_id) is None
    assert await store.delete_document(doc_id) is False


async def test_list_documents_filters_by_source_type(store: MetadataStore) -> None:
    github_ids = {_doc_id(), _doc_id()}
    text_id = _doc_id()
    for doc_id in github_ids:
        await store.upsert_document(doc_id, source_type="github")
    await store.upsert_document(text_id, source_type="text")

    listed = {doc.id for doc in await store.list_documents(source_type="github", limit=50)}
    assert github_ids <= listed
    assert text_id not in listed


async def test_document_links_to_ingestion_job(store: MetadataStore) -> None:
    job_id = _job_id()
    await store.upsert_job(
        job_id, function="ingest_url", source_type="url", source_uri="https://example.com"
    )
    document = await store.upsert_document(
        _doc_id(), source_type="url", ingestion_job_id=job_id
    )
    assert document.ingestion_job_id == job_id


async def test_upsert_job_and_status_transitions(store: MetadataStore) -> None:
    job_id = _job_id()
    job = await store.upsert_job(
        job_id,
        function="ingest_github",
        source_type="github",
        source_uri="https://github.com/owner/repo",
    )
    assert job.status == "queued"

    completed = await store.set_job_status(job_id, status="complete")
    assert completed is not None
    assert completed.status == "complete"

    failed = await store.set_job_status(job_id, status="failed", error="rate limited")
    assert failed is not None
    assert failed.status == "failed"
    assert failed.error == "rate limited"

    fetched = await store.get_job(job_id)
    assert fetched is not None
    assert fetched.status == "failed"


async def test_set_job_status_missing_returns_none(store: MetadataStore) -> None:
    assert await store.set_job_status(_job_id(), status="complete") is None


async def test_invalid_status_is_rejected_and_writes_nothing(
    store: MetadataStore,
) -> None:
    """A CHECK violation surfaces as DatabaseError and persists no row."""
    doc_id = _doc_id()
    with pytest.raises(DatabaseError):
        await store.upsert_document(doc_id, source_type="text", status="bogus")
    assert await store.get_document(doc_id) is None
