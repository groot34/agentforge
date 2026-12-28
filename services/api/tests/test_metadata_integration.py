"""Tests for the PostgreSQL metadata integration (Phase 2, Task 020).

Two halves, mirroring ``tests/test_metadata.py``:

* **Fake-store unit tests** — the best-effort :class:`MetadataRecorder`, the
  ingestion service and the ARQ worker jobs are driven against an in-memory
  stand-in for :class:`MetadataStore`, so document/job catalogue writes and the
  cross-store failure strategy are exercised without a database, Redis, Qdrant or
  Ollama. These always run.
* **Live-Postgres integration tests** — the same flows against a real database,
  skipped (honestly: the database is absent) unless ``AGENTFORGE_TEST_DATABASE_URL``
  is set. Point it at a throwaway database; every row this suite creates is
  id-prefixed and removed afterwards.

Embeddings live only in Qdrant; nothing here stores or asserts on a vector.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
import pytest
from arq import Retry
from httpx import ASGITransport
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app import worker
from app.config import Settings
from app.db import DatabaseError, create_session_factory, init_models, ping_database
from app.main import app
from app.routers.jobs import get_metadata_recorder
from app.services import github_fetch, url_fetch
from app.services.ingestion import IngestionService
from app.services.metadata import (
    MetadataRecorder,
    MetadataStore,
    build_metadata_recorder,
)
from app.services.ollama import OllamaError
from app.services.qdrant import QdrantClient
from app.services.vector_store import VectorStore
from tests.test_github_fetch import PUBLIC_IP, _github_handler, _resolver
from tests.test_jobs_api import _FakeArqRedis, _redis
from tests.test_worker import _fetch_client, _StubService, _text_handler

TEST_DB_URL_ENV = "AGENTFORGE_TEST_DATABASE_URL"
TEST_ID_PREFIX = "task020-test:"
EMBEDDING = [0.5] * 768
_LONG_TEXT = " ".join(f"token{i}" for i in range(40))


# --------------------------------------------------------------------------- #
# Fakes
# --------------------------------------------------------------------------- #


class _FakeMetadataStore:
    """In-memory stand-in for :class:`MetadataStore` (documents + jobs).

    When ``fail_writes`` is set every write raises :class:`DatabaseError`, so a
    best-effort recorder facing an unreachable PostgreSQL can be exercised.
    """

    def __init__(self, *, fail_writes: bool = False) -> None:
        self.fail_writes = fail_writes
        self.documents: dict[str, dict] = {}
        self.jobs: dict[str, dict] = {}
        self.document_writes: list[str] = []
        self.job_writes: list[str] = []

    async def upsert_document(
        self,
        document_id: str,
        *,
        source_type: str,
        source_uri: str | None = None,
        status: str = "ready",
        chunk_count: int = 0,
        ingestion_job_id: str | None = None,
    ) -> object:
        if self.fail_writes:
            raise DatabaseError("database unavailable")
        self.document_writes.append(document_id)
        self.documents[document_id] = {
            "source_type": source_type,
            "source_uri": source_uri,
            "status": status,
            "chunk_count": chunk_count,
            "ingestion_job_id": ingestion_job_id,
        }
        return object()

    async def delete_document(self, document_id: str) -> bool:
        if self.fail_writes:
            raise DatabaseError("database unavailable")
        return self.documents.pop(document_id, None) is not None

    async def upsert_job(
        self,
        job_id: str,
        *,
        function: str,
        source_type: str | None = None,
        source_uri: str | None = None,
        status: str = "queued",
    ) -> object:
        if self.fail_writes:
            raise DatabaseError("database unavailable")
        self.job_writes.append(job_id)
        self.jobs[job_id] = {
            "function": function,
            "source_type": source_type,
            "source_uri": source_uri,
            "status": status,
            "error": None,
        }
        return object()

    async def set_job_status(
        self, job_id: str, *, status: str, error: str | None = None
    ) -> object | None:
        if self.fail_writes:
            raise DatabaseError("database unavailable")
        job = self.jobs.get(job_id)
        if job is None:
            return None
        job["status"] = status
        job["error"] = error
        return object()


# --------------------------------------------------------------------------- #
# Ingestion service over a MockTransport vector store
# --------------------------------------------------------------------------- #


def _qdrant_handler():
    """Serve the embedding + Qdrant endpoints the ingestion service calls."""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [EMBEDDING]})
        if path == "/collections/test/points/scroll":
            return httpx.Response(
                200, json={"result": {"points": [], "next_page_offset": None}}
            )
        if path == "/collections/test/points/count":
            return httpx.Response(200, json={"result": {"count": 2}})
        return httpx.Response(200, json={"result": {"status": "completed"}})

    return handler


@asynccontextmanager
async def _ingestion_service(
    recorder: MetadataRecorder | None,
) -> AsyncIterator[IngestionService]:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None, chunk_size=20, chunk_overlap=5
    )
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(_qdrant_handler())
    ) as http:
        qdrant = QdrantClient(
            base_url="http://qdrant.test",
            collection="test",
            vector_size=settings.ollama_embed_dim,
            http_client=http,
        )
        store = VectorStore(settings=settings, qdrant=qdrant, http_client=http)
        yield IngestionService(
            settings=settings, vector_store=store, metadata_recorder=recorder
        )


# --------------------------------------------------------------------------- #
# MetadataRecorder — best-effort, non-fatal facade
# --------------------------------------------------------------------------- #


def test_build_metadata_recorder_is_disabled_without_a_factory() -> None:
    assert build_metadata_recorder(None).enabled is False


def test_build_metadata_recorder_is_enabled_with_a_factory() -> None:
    assert build_metadata_recorder(object()).enabled is True  # type: ignore[arg-type]


async def test_disabled_recorder_is_a_noop() -> None:
    recorder = build_metadata_recorder(None)
    # Every operation is a silent no-op: no store, no exception.
    await recorder.record_document("doc", source_type="text")
    await recorder.forget_document("doc")
    await recorder.record_job("job", function="ingest_url", source_type="url")
    await recorder.record_job_status("job", status="complete")
    assert recorder.enabled is False


async def test_recorder_swallows_a_failed_document_write() -> None:
    """Qdrant succeeded but PostgreSQL is down: the write is dropped, not raised."""
    recorder = MetadataRecorder(_FakeMetadataStore(fail_writes=True))
    await recorder.record_document("doc", source_type="url", chunk_count=3)


async def test_recorder_swallows_a_failed_job_write_and_status_update() -> None:
    recorder = MetadataRecorder(_FakeMetadataStore(fail_writes=True))
    await recorder.record_job("job", function="ingest_url")
    await recorder.record_job_status("job", status="failed", error="x")


# --------------------------------------------------------------------------- #
# Goal A — document metadata follows the ingestion lifecycle
# --------------------------------------------------------------------------- #


async def test_ingest_records_document_metadata() -> None:
    fake = _FakeMetadataStore()
    async with _ingestion_service(MetadataRecorder(fake)) as service:
        result = await service.ingest(
            text=_LONG_TEXT,
            document_id="doc-meta-1",
            source_type="url",
            source_uri="https://example.com/a",
        )

    row = fake.documents["doc-meta-1"]
    assert row["source_type"] == "url"
    assert row["source_uri"] == "https://example.com/a"
    assert row["status"] == "ready"
    assert row["chunk_count"] == result.chunks


async def test_replacement_updates_metadata_without_duplicating() -> None:
    fake = _FakeMetadataStore()
    async with _ingestion_service(MetadataRecorder(fake)) as service:
        first = await service.replace_document(
            text=_LONG_TEXT,
            document_id="doc-rep",
            source_type="github",
            source_uri="https://github.com/o/r",
        )
        assert fake.documents["doc-rep"]["chunk_count"] == first.chunks
        second = await service.replace_document(
            text="short replacement",
            document_id="doc-rep",
            source_type="github",
            source_uri="https://github.com/o/r",
        )

    assert list(fake.documents) == ["doc-rep"]
    assert fake.documents["doc-rep"]["chunk_count"] == second.chunks
    assert second.chunks != first.chunks


async def test_delete_removes_the_metadata_row() -> None:
    fake = _FakeMetadataStore()
    async with _ingestion_service(MetadataRecorder(fake)) as service:
        await service.ingest(text=_LONG_TEXT, document_id="doc-del")
        assert "doc-del" in fake.documents
        deleted = await service.delete_document("doc-del")

    assert deleted == 2
    assert "doc-del" not in fake.documents


async def test_ingest_survives_a_metadata_write_failure() -> None:
    """Ingestion must never regress when the catalogue write fails (Qdrant-first)."""
    fake = _FakeMetadataStore(fail_writes=True)
    async with _ingestion_service(MetadataRecorder(fake)) as service:
        result = await service.ingest(
            text=_LONG_TEXT, document_id="doc-nometa", source_type="text"
        )

    assert result.document_id == "doc-nometa"
    assert result.chunks >= 1
    assert fake.documents == {}


async def test_delete_survives_a_metadata_delete_failure() -> None:
    """Vectors are already gone, so a failed row delete is logged, never raised."""
    fake = _FakeMetadataStore(fail_writes=True)
    async with _ingestion_service(MetadataRecorder(fake)) as service:
        deleted = await service.delete_document("doc-orphan")

    assert deleted == 2


async def test_ingestion_without_a_recorder_still_works() -> None:
    """PostgreSQL-disabled mode: no database is required for ingestion."""
    async with _ingestion_service(None) as service:
        result = await service.ingest(text=_LONG_TEXT, document_id="doc-none")

    assert result.document_id == "doc-none"
    assert result.chunks >= 1


# --------------------------------------------------------------------------- #
# Goal B — job metadata follows the ARQ job lifecycle (worker)
# --------------------------------------------------------------------------- #


def _worker_ctx(
    service: _StubService,
    fetch_client: httpx.AsyncClient,
    *,
    job_id: str | None = None,
    recorder: MetadataRecorder | None = None,
) -> dict:
    ctx: dict = {
        "settings": service.settings,
        "ingestion_service": service,
        "fetch_client": fetch_client,
    }
    if job_id is not None:
        ctx["job_id"] = job_id
    if recorder is not None:
        ctx["metadata_recorder"] = recorder
    return ctx


async def test_worker_url_success_records_complete(monkeypatch) -> None:
    fake = _FakeMetadataStore()
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_text_handler(b"Hello from the docs")) as fetch:
        ctx = _worker_ctx(
            _StubService(), fetch, job_id="job-ok", recorder=MetadataRecorder(fake)
        )
        result = await worker.ingest_url(
            ctx, url="https://docs.example.com/guide", document_id="doc-9"
        )

    assert result["status"] == "complete"
    job = fake.jobs["job-ok"]
    assert job["status"] == "complete"
    assert job["function"] == "ingest_url"
    assert job["source_type"] == "url"
    assert job["source_uri"] == "https://docs.example.com/guide"


async def test_worker_url_permanent_failure_records_failed(monkeypatch) -> None:
    fake = _FakeMetadataStore()
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_text_handler(b"nope")) as fetch:
        ctx = _worker_ctx(
            _StubService(), fetch, job_id="job-bad", recorder=MetadataRecorder(fake)
        )
        result = await worker.ingest_url(ctx, url="ftp://example.com/x")

    assert result["status"] == "failed"
    job = fake.jobs["job-bad"]
    assert job["status"] == "failed"
    assert job["error"] == result["reason"]


async def test_worker_transient_failure_leaves_the_job_running(monkeypatch) -> None:
    """A retried job stays ``running``; the retry (or terminal failure) resolves it."""
    fake = _FakeMetadataStore()
    service = _StubService(ingest_error=OllamaError("embedding service down"))
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_text_handler(b"page body")) as fetch:
        ctx = _worker_ctx(
            service, fetch, job_id="job-retry", recorder=MetadataRecorder(fake)
        )
        with pytest.raises(Retry):
            await worker.ingest_url(ctx, url="https://docs.example.com/guide")

    assert fake.jobs["job-retry"]["status"] == "running"


async def test_worker_unexpected_exception_records_failed_and_reraises(monkeypatch) -> None:
    """An unexpected error is recorded by class name only, then re-raised for ARQ."""
    fake = _FakeMetadataStore()
    service = _StubService(ingest_error=RuntimeError("secret internal detail"))
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_text_handler(b"page body")) as fetch:
        ctx = _worker_ctx(
            service, fetch, job_id="job-boom", recorder=MetadataRecorder(fake)
        )
        with pytest.raises(RuntimeError):
            await worker.ingest_url(ctx, url="https://docs.example.com/guide")

    job = fake.jobs["job-boom"]
    assert job["status"] == "failed"
    assert job["error"] == "RuntimeError"
    assert "secret internal detail" not in (job["error"] or "")


async def test_worker_github_success_records_complete(monkeypatch) -> None:
    fake = _FakeMetadataStore()
    monkeypatch.setattr(github_fetch, "resolve_host", _resolver(PUBLIC_IP))
    handler = _github_handler(files={"README.md": b"# Title\n\nBody."})
    async with _fetch_client(handler) as fetch:
        ctx = _worker_ctx(
            _StubService(), fetch, job_id="job-gh", recorder=MetadataRecorder(fake)
        )
        result = await worker.ingest_github(
            ctx, repository_url="https://github.com/owner/repo"
        )

    assert result["status"] == "complete"
    job = fake.jobs["job-gh"]
    assert job["status"] == "complete"
    assert job["function"] == "ingest_github"
    assert job["source_type"] == "github"


async def test_worker_without_a_recorder_is_unchanged(monkeypatch) -> None:
    """No recorder in the context: the job runs exactly as before (disabled mode)."""
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_text_handler(b"Hello")) as fetch:
        ctx = _worker_ctx(_StubService(), fetch)
        result = await worker.ingest_url(
            ctx, url="https://docs.example.com/guide", document_id="doc-9"
        )

    assert result == {
        "status": "complete",
        "source": "url",
        "document_id": "doc-9",
        "chunks": 2,
    }


# --------------------------------------------------------------------------- #
# Goal B — job metadata at enqueue (jobs API), Redis/ARQ contract preserved
# --------------------------------------------------------------------------- #


@asynccontextmanager
async def _recorder_override(recorder: MetadataRecorder) -> AsyncIterator[None]:
    app.dependency_overrides[get_metadata_recorder] = lambda: recorder
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_metadata_recorder, None)


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_submit_url_job_records_queued_metadata(client: httpx.AsyncClient) -> None:
    fake = _FakeMetadataStore()
    pool = _FakeArqRedis()
    async with _recorder_override(MetadataRecorder(fake)), _redis(pool):
        resp = await client.post(
            "/jobs/ingest/url", json={"url": "https://docs.example.com/guide"}
        )

    assert resp.status_code == 202
    job_id = resp.json()["job_id"]
    job = fake.jobs[job_id]
    assert job["status"] == "queued"
    assert job["function"] == "ingest_url"
    assert job["source_uri"] == "https://docs.example.com/guide"


async def test_deduplicated_submission_does_not_rewrite_metadata(
    client: httpx.AsyncClient,
) -> None:
    fake = _FakeMetadataStore()
    pool = _FakeArqRedis()
    payload = {"url": "https://docs.example.com/guide"}
    async with _recorder_override(MetadataRecorder(fake)), _redis(pool):
        first = await client.post("/jobs/ingest/url", json=payload)
        second = await client.post("/jobs/ingest/url", json=payload)

    assert first.json()["job_id"] == second.json()["job_id"]
    # The second submission reused the job, so no second catalogue write happened.
    assert fake.job_writes == [first.json()["job_id"]]
    assert len(fake.jobs) == 1


async def test_submission_is_unchanged_when_metadata_write_fails(
    client: httpx.AsyncClient,
) -> None:
    """A down catalogue never changes the job API contract (still a clean 202)."""
    pool = _FakeArqRedis()
    recorder = MetadataRecorder(_FakeMetadataStore(fail_writes=True))
    async with _recorder_override(recorder), _redis(pool):
        resp = await client.post(
            "/jobs/ingest/url", json={"url": "https://docs.example.com/guide"}
        )

    assert resp.status_code == 202
    assert resp.json()["status"] == "queued"
    assert len(pool.enqueued) == 1


# --------------------------------------------------------------------------- #
# Live-Postgres integration (skipped unless AGENTFORGE_TEST_DATABASE_URL is set)
# --------------------------------------------------------------------------- #


async def _live_engine() -> AsyncEngine:
    url = os.environ.get(TEST_DB_URL_ENV)
    if not url:
        pytest.skip(f"{TEST_DB_URL_ENV} is not set (no live Postgres for Task 020 tests)")
    engine = create_async_engine(url, pool_pre_ping=True)
    try:
        await ping_database(engine)
    except (SQLAlchemyError, OSError) as exc:
        await engine.dispose()
        pytest.skip(f"Postgres not reachable: {exc}")
    await init_models(engine)
    return engine


@pytest.fixture
async def live_db() -> AsyncIterator[tuple[MetadataStore, MetadataRecorder]]:
    """A real store + recorder over a live database, cleaned up afterwards."""
    engine = await _live_engine()
    store = MetadataStore(create_session_factory(engine))
    try:
        yield store, MetadataRecorder(store)
    finally:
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


async def test_live_ingestion_persists_and_updates_document_metadata(
    live_db: tuple[MetadataStore, MetadataRecorder],
) -> None:
    store, recorder = live_db
    doc_id = f"{TEST_ID_PREFIX}doc:{uuid4().hex}"
    async with _ingestion_service(recorder) as service:
        result = await service.ingest(
            text=_LONG_TEXT,
            document_id=doc_id,
            source_type="url",
            source_uri="https://example.com/a",
        )
        persisted = await store.get_document(doc_id)
        assert persisted is not None
        assert persisted.source_type == "url"
        assert persisted.source_uri == "https://example.com/a"
        assert persisted.status == "ready"
        assert persisted.chunk_count == result.chunks

        replaced = await service.replace_document(
            text="short replacement text",
            document_id=doc_id,
            source_type="url",
            source_uri="https://example.com/a",
        )
        updated = await store.get_document(doc_id)
        assert updated is not None
        assert updated.chunk_count == replaced.chunks

        deleted = await service.delete_document(doc_id)

    assert deleted == 2
    assert await store.get_document(doc_id) is None


async def test_live_worker_records_job_lifecycle(
    live_db: tuple[MetadataStore, MetadataRecorder], monkeypatch
) -> None:
    store, recorder = live_db
    job_id = f"{TEST_ID_PREFIX}job:{uuid4().hex}"
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_text_handler(b"Hello from the docs")) as fetch:
        ctx = _worker_ctx(_StubService(), fetch, job_id=job_id, recorder=recorder)
        result = await worker.ingest_url(
            ctx, url="https://docs.example.com/guide", document_id=f"{TEST_ID_PREFIX}d"
        )

    assert result["status"] == "complete"
    job = await store.get_job(job_id)
    assert job is not None
    assert job.status == "complete"
    assert job.function == "ingest_url"
    assert job.source_type == "url"

# --------------------------------------------------------------------------- #
# Goal B (corrective) — ARQ retry-exhaustion records failed, not running
#
# ARQ 0.28.0 injects ctx["job_try"] (the INCR'd attempt counter, starting at 1)
# and short-circuits the coroutine when job_try > max_tries, so the last
# invocation of _recorded_job where the coroutine actually runs is
# job_try == max_tries.  The fix records 'failed' on that final Retry rather
# than leaving the row permanently at 'running'.
# --------------------------------------------------------------------------- #


def _worker_ctx_with_try(
    service: _StubService,
    fetch_client: httpx.AsyncClient,
    *,
    job_id: str,
    job_try: int,
    recorder: MetadataRecorder,
) -> dict:
    """Build a worker context that includes ARQ's ``job_try`` counter."""
    ctx = _worker_ctx(service, fetch_client, job_id=job_id, recorder=recorder)
    ctx["job_try"] = job_try
    return ctx


async def test_retry_mid_run_leaves_job_running(monkeypatch) -> None:
    """A Retry on attempt 1 of 3 leaves the row at 'running' (more retries remain)."""
    fake = _FakeMetadataStore()
    max_tries = 3
    service = _StubService(ingest_error=OllamaError("service down"))
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_text_handler(b"page body")) as fetch:
        ctx = _worker_ctx_with_try(
            service,
            fetch,
            job_id="job-mid",
            job_try=1,  # first of three: retries remain
            recorder=MetadataRecorder(fake),
        )
        ctx["settings"] = Settings(_env_file=None, job_max_tries=max_tries)  # type: ignore[call-arg]
        with pytest.raises(Retry):
            await worker.ingest_url(ctx, url="https://docs.example.com/guide")

    assert fake.jobs["job-mid"]["status"] == "running"


async def test_retry_one_before_exhaustion_leaves_job_running(monkeypatch) -> None:
    """A Retry on attempt max_tries-1 still has one attempt remaining: stays running."""
    fake = _FakeMetadataStore()
    max_tries = 3
    service = _StubService(ingest_error=OllamaError("service down"))
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_text_handler(b"page body")) as fetch:
        ctx = _worker_ctx_with_try(
            service,
            fetch,
            job_id="job-penultimate",
            job_try=max_tries - 1,  # attempt 2 of 3: one retry still permitted
            recorder=MetadataRecorder(fake),
        )
        ctx["settings"] = Settings(_env_file=None, job_max_tries=max_tries)  # type: ignore[call-arg]
        with pytest.raises(Retry):
            await worker.ingest_url(ctx, url="https://docs.example.com/guide")

    assert fake.jobs["job-penultimate"]["status"] == "running"


async def test_retry_on_final_attempt_records_failed(monkeypatch) -> None:
    """A Retry on attempt max_tries records 'failed': the next invocation is bypassed.

    ARQ 0.28.0 short-circuits the coroutine when job_try > max_tries.  This is
    the boundary that the fix targets: when job_try == max_tries (the last
    permitted coroutine invocation) and Retry is raised, the row must become
    'failed', not stay 'running'.
    """
    fake = _FakeMetadataStore()
    max_tries = 3
    service = _StubService(ingest_error=OllamaError("service still down"))
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_text_handler(b"page body")) as fetch:
        ctx = _worker_ctx_with_try(
            service,
            fetch,
            job_id="job-exhausted",
            job_try=max_tries,  # exact boundary: ARQ will bypass on attempt 4
            recorder=MetadataRecorder(fake),
        )
        ctx["settings"] = Settings(_env_file=None, job_max_tries=max_tries)  # type: ignore[call-arg]
        with pytest.raises(Retry):
            await worker.ingest_url(ctx, url="https://docs.example.com/guide")

    job = fake.jobs["job-exhausted"]
    assert job["status"] == "failed"
    assert job["error"] == "max retries exhausted"


async def test_retry_beyond_max_tries_also_records_failed(monkeypatch) -> None:
    """job_try > max_tries (hypothetical over-run) is also treated as exhausted."""
    fake = _FakeMetadataStore()
    max_tries = 3
    service = _StubService(ingest_error=OllamaError("service still down"))
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_text_handler(b"page body")) as fetch:
        ctx = _worker_ctx_with_try(
            service,
            fetch,
            job_id="job-over",
            job_try=max_tries + 1,  # over boundary (defensive)
            recorder=MetadataRecorder(fake),
        )
        ctx["settings"] = Settings(_env_file=None, job_max_tries=max_tries)  # type: ignore[call-arg]
        with pytest.raises(Retry):
            await worker.ingest_url(ctx, url="https://docs.example.com/guide")

    job = fake.jobs["job-over"]
    assert job["status"] == "failed"
    assert job["error"] == "max retries exhausted"


async def test_retry_exhaustion_catalogue_failure_does_not_suppress_retry(
    monkeypatch,
) -> None:
    """A DatabaseError during exhaustion recording must not swallow the Retry.

    The recorder is best-effort: even if the 'failed' write fails, ARQ still
    receives the Retry and can manage the Redis job state correctly.
    """
    fake = _FakeMetadataStore(fail_writes=True)
    max_tries = 3
    service = _StubService(ingest_error=OllamaError("service down"))
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_text_handler(b"page body")) as fetch:
        ctx = _worker_ctx_with_try(
            service,
            fetch,
            job_id="job-db-fail",
            job_try=max_tries,
            recorder=MetadataRecorder(fake),
        )
        ctx["settings"] = Settings(_env_file=None, job_max_tries=max_tries)  # type: ignore[call-arg]
        # The recorder swallows DatabaseError; Retry must still propagate.
        with pytest.raises(Retry):
            await worker.ingest_url(ctx, url="https://docs.example.com/guide")

    # The write was attempted but DatabaseError was swallowed; job row was never
    # created because fail_writes=True blocks upsert_job too.
    assert "job-db-fail" not in fake.jobs


async def test_retry_without_job_try_in_context_leaves_job_running(monkeypatch) -> None:
    """When ctx has no 'job_try' key the fix defaults to 1 (retries remain)."""
    fake = _FakeMetadataStore()
    service = _StubService(ingest_error=OllamaError("service down"))
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_text_handler(b"page body")) as fetch:
        # No 'job_try' key — simulates a context built without ARQ's counter.
        ctx = _worker_ctx(
            service, fetch, job_id="job-notry", recorder=MetadataRecorder(fake)
        )
        with pytest.raises(Retry):
            await worker.ingest_url(ctx, url="https://docs.example.com/guide")

    # Default job_try=1 < max_tries=3, so row stays running.
    assert fake.jobs["job-notry"]["status"] == "running"
