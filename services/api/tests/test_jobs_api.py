"""API tests for the asynchronous ingestion job endpoints (Phase 2, Task 015).

No Redis, ARQ worker, Qdrant or Ollama is needed: the ARQ Redis pool is replaced
on ``app.state`` with an in-memory fake that mimics the small ARQ surface the job
endpoints use — ``enqueue_job`` (with the deterministic ``_job_id``), ARQ's
``Job`` status/result reads (a watched ``pipeline`` plus ``get``) and ``ping``.
This exercises submission, deduplication, request validation, the status mapping
(queued / running / complete / failed / not_found), the Redis-unavailable path
and the guarantee that no sensitive detail (URL, metadata or a traceback) leaks.
"""

from __future__ import annotations

import asyncio
import contextlib
import pickle
import time
from collections.abc import AsyncIterator
from typing import Self

import httpx
import pytest
from arq.constants import in_progress_key_prefix, result_key_prefix
from httpx import ASGITransport

from app.main import app

# --- an in-memory stand-in for the ARQ Redis pool -----------------------------


def _result_bytes(
    *,
    success: bool,
    result: object,
    job_id: str = "job",
    queue_name: str = "agentforge:jobs",
    job_try: int = 1,
) -> bytes:
    """Encode an ARQ job result the same way :func:`arq.jobs.deserialize_result` reads it."""
    now = int(time.time() * 1000)
    data = {
        "t": job_try,
        "f": "ingest_url",
        "a": (),
        "k": {},
        "et": now,
        "s": success,
        "r": result,
        "st": now,
        "ft": now,
        "q": queue_name,
        "id": job_id,
    }
    return pickle.dumps(data)


class _FakePipeline:
    """A no-op Redis pipeline: queues commands and returns canned replies."""

    def __init__(self, redis: _FakeArqRedis) -> None:
        self._redis = redis
        self._commands: list[tuple] = []

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False

    def exists(self, key: str) -> None:
        self._commands.append(("exists", key))

    def zscore(self, name: str, key: str) -> None:
        self._commands.append(("zscore", key))

    def zadd(self, name: str, mapping: dict) -> None:
        self._commands.append(("zadd", name, mapping))

    def zrem(self, name: str, key: str) -> None:
        self._commands.append(("zrem", name, key))

    def get(self, key: str) -> None:
        self._commands.append(("get", key))

    async def execute(self) -> list:
        commands, self._commands = self._commands, []
        if self._redis.fail_commands:
            raise ConnectionError("redis down")
        out: list = []
        for command in commands:
            if command[0] == "exists":
                out.append(1 if self._redis._exists(command[1]) else 0)
            elif command[0] == "zscore":
                out.append(self._redis.queued.get(command[1]))
            elif command[0] == "get":
                out.append(self._redis.results.get(command[1]))
            else:
                out.append(1)
        return out


class _FakeArqRedis:
    """The subset of :class:`arq.connections.ArqRedis` the job code touches."""

    def __init__(self, *, default_queue_name: str = "agentforge:jobs") -> None:
        self.default_queue_name = default_queue_name
        self.results: dict[str, bytes] = {}
        self.in_progress: set[str] = set()
        self.queued: dict[str, int] = {}
        self.enqueued: list[tuple[str, dict]] = []
        self.seen_ids: set[str] = set()
        self.fail_enqueue = False
        self.fail_commands = False
        self.fail_ping = False
        self.ping_calls = 0
        self.ping_delay = 0.0

    def _exists(self, key: str) -> bool:
        if key.startswith(result_key_prefix):
            return key in self.results
        if key.startswith(in_progress_key_prefix):
            return key[len(in_progress_key_prefix) :] in self.in_progress
        return False

    async def enqueue_job(self, function: str, *, _job_id: str | None = None, **kwargs):
        if self.fail_enqueue:
            raise ConnectionError("redis down")
        # ARQ returns ``None`` when a job with this id already exists.
        if _job_id is not None and _job_id in self.seen_ids:
            return None
        if _job_id is not None:
            self.seen_ids.add(_job_id)
        self.enqueued.append((function, {"_job_id": _job_id, **kwargs}))
        return object()

    def pipeline(self, transaction: bool = True) -> _FakePipeline:
        return _FakePipeline(self)

    async def get(self, key: str) -> bytes | None:
        if self.fail_commands:
            raise ConnectionError("redis down")
        return self.results.get(key)

    async def ping(self):
        self.ping_calls += 1
        if self.ping_delay:
            await asyncio.sleep(self.ping_delay)
        if self.fail_ping:
            raise ConnectionError("redis down")
        return True


# --- test app wiring ----------------------------------------------------------


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@contextlib.asynccontextmanager
async def _redis(pool: _FakeArqRedis) -> AsyncIterator[_FakeArqRedis]:
    """Install ``pool`` as the app's lifespan-managed Redis pool for one test."""
    previous = getattr(app.state, "redis_pool", None)
    app.state.redis_pool = pool
    try:
        yield pool
    finally:
        app.state.redis_pool = previous


# --- submission ---------------------------------------------------------------


async def test_submit_url_job_returns_202_and_job_id(client: httpx.AsyncClient) -> None:
    pool = _FakeArqRedis()
    async with _redis(pool):
        resp = await client.post(
            "/jobs/ingest/url",
            json={
                "url": "https://docs.example.com/guide",
                "document_id": "doc-1",
                "metadata": {"topic": "docs"},
            },
        )

    assert resp.status_code == 202
    body = resp.json()
    assert body["status"] == "queued"
    assert body["deduplicated"] is False
    assert body["job_id"]
    function, kwargs = pool.enqueued[0]
    assert function == "ingest_url"
    assert kwargs["url"] == "https://docs.example.com/guide"
    assert kwargs["document_id"] == "doc-1"
    assert kwargs["metadata"] == {"topic": "docs"}


async def test_submit_github_job_returns_202_and_job_id(
    client: httpx.AsyncClient,
) -> None:
    pool = _FakeArqRedis()
    async with _redis(pool):
        resp = await client.post(
            "/jobs/ingest/github",
            json={"repository_url": "https://github.com/owner/repo", "ref": "main"},
        )

    assert resp.status_code == 202
    function, kwargs = pool.enqueued[0]
    assert function == "ingest_github"
    assert kwargs["repository_url"] == "https://github.com/owner/repo"
    assert kwargs["ref"] == "main"


async def test_resubmitting_identical_job_is_deduplicated(
    client: httpx.AsyncClient,
) -> None:
    """The same source twice yields one job: the same id and ``deduplicated``."""
    pool = _FakeArqRedis()
    payload = {"url": "https://docs.example.com/guide"}
    async with _redis(pool):
        first = await client.post("/jobs/ingest/url", json=payload)
        second = await client.post("/jobs/ingest/url", json=payload)

    assert first.status_code == second.status_code == 202
    assert first.json()["job_id"] == second.json()["job_id"]
    assert first.json()["deduplicated"] is False
    assert second.json()["deduplicated"] is True
    # Only one job actually reached the queue.
    assert len(pool.enqueued) == 1


async def test_job_id_is_deterministic_and_hides_the_source(
    client: httpx.AsyncClient,
) -> None:
    pool = _FakeArqRedis()
    async with _redis(pool):
        resp = await client.post(
            "/jobs/ingest/url", json={"url": "https://secret.example.com/private"}
        )
    assert resp.json()["job_id"].startswith("ingest_url:")
    assert "secret.example.com" not in resp.text
    assert "secret.example.com" not in resp.json()["job_id"]


async def test_concurrent_identical_submissions_create_one_job(
    client: httpx.AsyncClient,
) -> None:
    """Two simultaneous identical submissions yield a single queued job.

    ARQ refuses a job whose deterministic id already exists (its ``WATCH``/
    ``MULTI`` enqueue makes the check-and-set atomic), so the second submission
    is deduplicated rather than queued twice.
    """
    pool = _FakeArqRedis()
    payload = {"url": "https://docs.example.com/guide"}
    async with _redis(pool):
        first, second = await asyncio.gather(
            client.post("/jobs/ingest/url", json=payload),
            client.post("/jobs/ingest/url", json=payload),
        )

    assert first.status_code == second.status_code == 202
    assert first.json()["job_id"] == second.json()["job_id"]
    # Exactly one created the job; the other reused it.
    assert {first.json()["deduplicated"], second.json()["deduplicated"]} == {False, True}
    assert len(pool.enqueued) == 1


async def test_different_sources_are_not_deduplicated(
    client: httpx.AsyncClient,
) -> None:
    """Semantically distinct requests get distinct ids and both queue."""
    pool = _FakeArqRedis()
    async with _redis(pool):
        a = await client.post(
            "/jobs/ingest/url", json={"url": "https://a.example.com/doc"}
        )
        b = await client.post(
            "/jobs/ingest/url", json={"url": "https://b.example.com/doc"}
        )

    assert a.json()["job_id"] != b.json()["job_id"]
    assert a.json()["deduplicated"] is False
    assert b.json()["deduplicated"] is False
    assert len(pool.enqueued) == 2


async def test_resubmit_after_result_expiry_creates_a_new_job(
    client: httpx.AsyncClient,
) -> None:
    """Once ARQ frees the id (result key expired), the same request queues afresh."""
    pool = _FakeArqRedis()
    payload = {"url": "https://docs.example.com/guide"}
    async with _redis(pool):
        first = await client.post("/jobs/ingest/url", json=payload)
        # Simulate ARQ dropping the job/result keys after the retention window.
        pool.seen_ids.clear()
        pool.results.clear()
        again = await client.post("/jobs/ingest/url", json=payload)

    assert first.json()["job_id"] == again.json()["job_id"]
    assert first.json()["deduplicated"] is False
    assert again.json()["deduplicated"] is False
    assert len(pool.enqueued) == 2


# --- validation: rejected before enqueueing ----------------------------------


async def test_submit_rejects_blank_url(client: httpx.AsyncClient) -> None:
    pool = _FakeArqRedis()
    async with _redis(pool):
        resp = await client.post("/jobs/ingest/url", json={"url": "   "})

    assert resp.status_code == 422
    assert pool.enqueued == []


async def test_submit_rejects_missing_url(client: httpx.AsyncClient) -> None:
    pool = _FakeArqRedis()
    async with _redis(pool):
        resp = await client.post("/jobs/ingest/url", json={"document_id": "d"})

    assert resp.status_code == 422
    assert pool.enqueued == []


async def test_submit_rejects_missing_repository_url(client: httpx.AsyncClient) -> None:
    pool = _FakeArqRedis()
    async with _redis(pool):
        resp = await client.post("/jobs/ingest/github", json={"ref": "main"})

    assert resp.status_code == 422
    assert pool.enqueued == []


async def test_submit_returns_503_when_redis_unavailable(
    client: httpx.AsyncClient,
) -> None:
    pool = _FakeArqRedis()
    pool.fail_enqueue = True
    async with _redis(pool):
        resp = await client.post(
            "/jobs/ingest/url", json={"url": "https://docs.example.com/guide"}
        )

    assert resp.status_code == 503
    assert resp.json() == {"detail": "job queue unavailable"}


# --- status -------------------------------------------------------------------


async def test_status_queued(client: httpx.AsyncClient) -> None:
    pool = _FakeArqRedis()
    pool.queued["job-1"] = 1
    async with _redis(pool):
        resp = await client.get("/jobs/job-1")

    assert resp.status_code == 200
    assert resp.json() == {
        "job_id": "job-1",
        "status": "queued",
        "result": None,
        "error": None,
    }


async def test_status_running(client: httpx.AsyncClient) -> None:
    pool = _FakeArqRedis()
    pool.in_progress.add("job-1")
    async with _redis(pool):
        resp = await client.get("/jobs/job-1")

    assert resp.status_code == 200
    assert resp.json()["status"] == "running"


async def test_status_complete_with_result(client: httpx.AsyncClient) -> None:
    pool = _FakeArqRedis()
    pool.results[result_key_prefix + "job-1"] = _result_bytes(
        success=True,
        result={
            "status": "complete",
            "source": "url",
            "document_id": "doc-1",
            "chunks": 3,
        },
        job_id="job-1",
    )
    async with _redis(pool):
        resp = await client.get("/jobs/job-1")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "complete"
    assert body["error"] is None
    assert body["result"] == {
        "status": "complete",
        "source": "url",
        "document_id": "doc-1",
        "chunks": 3,
    }


async def test_status_failed_hides_the_exception(client: httpx.AsyncClient) -> None:
    """A job that raised is reported generically — no traceback reaches the client."""
    pool = _FakeArqRedis()
    pool.results[result_key_prefix + "job-1"] = _result_bytes(
        success=False,
        result=RuntimeError("secret internal detail at /srv/app/x.py:42"),
        job_id="job-1",
    )
    async with _redis(pool):
        resp = await client.get("/jobs/job-1")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "failed"
    assert body["error"] == "job failed"
    assert body["result"] is None
    assert "secret internal detail" not in resp.text


async def test_status_failed_reports_the_worker_reason(
    client: httpx.AsyncClient,
) -> None:
    """A controlled ``{"status": "failed", "reason": ...}`` result is surfaced."""
    pool = _FakeArqRedis()
    pool.results[result_key_prefix + "job-1"] = _result_bytes(
        success=True,
        result={
            "status": "failed",
            "source": "url",
            "reason": "url rejected",
        },
        job_id="job-1",
    )
    async with _redis(pool):
        resp = await client.get("/jobs/job-1")

    body = resp.json()
    assert body["status"] == "failed"
    assert body["error"] == "url rejected"


async def test_status_unknown_job_returns_404(client: httpx.AsyncClient) -> None:
    pool = _FakeArqRedis()
    async with _redis(pool):
        resp = await client.get("/jobs/does-not-exist")

    assert resp.status_code == 404
    assert resp.json() == {"detail": "job not found or result expired"}


async def test_status_returns_503_when_redis_unavailable(
    client: httpx.AsyncClient,
) -> None:
    pool = _FakeArqRedis()
    pool.fail_commands = True
    async with _redis(pool):
        resp = await client.get("/jobs/job-1")

    assert resp.status_code == 503
    assert resp.json() == {"detail": "job queue unavailable"}
