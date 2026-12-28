r"""ARQ worker entry point for background ingestion jobs (Phase 2, Task 015).

Start the worker from ``services/api`` with::

    .\.venv\Scripts\python.exe -m arq app.worker.WorkerSettings

The worker registers the ingestion jobs on the same Redis queue the API
enqueues to, and reuses the **same** ``IngestionService`` and fetch helpers as
the synchronous routes (through ``app.services.ingest_tasks``), so a source
ingested in the background behaves identically to one ingested inline.

Failure semantics:

* A **permanent validation failure** (invalid URL, unsupported/oversize content,
  repository/ref not found) returns a controlled ``{"status": "failed", ...}``
  result and is **not** retried — retrying bad input can never succeed.
* A **transient failure** (dependent service down, upstream 5xx) raises
  :class:`arq.Retry`, so ARQ re-runs the job after ``job_retry_defer_seconds``
  up to ``job_max_tries`` times; only after that is the job marked failed.
* An **unexpected** exception is left to propagate — ARQ records the job as
  failed without retrying, and the status endpoint reports it with a generic
  message so no traceback reaches a client.

Durable job metadata (Task 020): when PostgreSQL is configured the worker also
mirrors each job's lifecycle (``running`` -> ``complete`` / ``failed``) into the
metadata catalogue, best-effort and *after* the authoritative store has changed.
Redis/ARQ stays the queue and the source of truth for a job's live state; the
catalogue is an eventually consistent index that a Redis flush cannot erase.

Retry-exhaustion handling (Task 020 corrective): ARQ 0.28.0 bypasses the job
coroutine entirely when ``job_try > max_tries``, so a row left at ``running``
would otherwise stay there permanently after the retry budget is spent.
``_recorded_job`` detects the last permitted coroutine invocation
(``ctx["job_try"] >= max_tries``) and records ``failed`` before re-raising
:class:`arq.Retry`, ensuring the catalogue always reaches a terminal state.
See ``docs/TASK_020_REPORT.md`` §2a for the corrected consistency table.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any, ClassVar

import httpx
from arq import Retry, func

from app.clients import (
    build_redis_settings,
    create_fetch_client,
    create_http_client,
    create_qdrant_client,
)
from app.config import Settings, get_settings
from app.db import create_db_engine, create_session_factory
from app.services.github_fetch import GitHubError
from app.services.ingest_tasks import ingest_github_source, ingest_url_source
from app.services.ingestion import IngestionService, build_ingestion_service
from app.services.metadata import MetadataRecorder, build_metadata_recorder
from app.services.ollama import OllamaError
from app.services.qdrant import QdrantError
from app.services.queue import JOB_INGEST_GITHUB, JOB_INGEST_URL
from app.services.url_fetch import FetchError
from app.services.vector_store import build_vector_store

logger = logging.getLogger(__name__)


def _failed(source: str, reason: str) -> dict[str, Any]:
    """A controlled, non-sensitive failure result (never a traceback)."""
    return {"status": "failed", "source": source, "reason": reason}


def _fetch_failure(
    source: str, exc: FetchError | GitHubError, settings: Settings
) -> dict[str, Any]:
    """Retry a transient upstream failure, otherwise report a permanent one."""
    if exc.status_code >= 500:
        raise Retry(defer=settings.job_retry_defer_seconds) from exc
    return _failed(source, str(exc))


def _recorder(ctx: dict[str, Any]) -> MetadataRecorder | None:
    """The worker's metadata recorder, or ``None`` when the job has no context."""
    recorder = ctx.get("metadata_recorder")
    return recorder if isinstance(recorder, MetadataRecorder) else None


async def _recorded_job(
    ctx: dict[str, Any],
    *,
    function: str,
    source_type: str,
    source_uri: str,
    run: Callable[[], Awaitable[dict[str, Any]]],
) -> dict[str, Any]:
    """Run a job body, persisting its ``running`` -> ``complete``/``failed`` states.

    Best-effort and non-fatal: the recorder never raises, so the PostgreSQL
    catalogue can only *lag* the authoritative stores, never fail a job.

    State transitions:

    * **Normal run** — records ``running`` on entry, then ``complete`` or
      ``failed`` depending on the outcome dict.
    * **Unexpected exception** — records ``failed`` (class name only, never a
      message or traceback) and re-raises so ARQ retains its own failure policy.
    * **Transient** :class:`~arq.Retry` **with retries remaining** — leaves the
      row at ``running`` and re-raises; the next attempt will re-record
      ``running`` and eventually reach a terminal state.
    * **Transient** :class:`~arq.Retry` **on the last permitted attempt** —
      ARQ 0.28.0 bypasses the coroutine on the following attempt
      (``job_try > max_tries`` check in ``Worker.run_job``), so the row would
      otherwise stay permanently at ``running``.  When ``ctx["job_try"] >=
      max_tries`` the recorder writes ``failed`` with reason
      ``"max retries exhausted"`` **before** re-raising, so the terminal state
      is captured even though the coroutine will not run again.  The
      ``record_job_status`` call is best-effort and never raises.
    * **Cancellation** — not intercepted.  A non-abort cancellation is
      re-queued by ARQ, so ``running`` is the correct transient state; an abort
      cancellation (``job_id in aborting_tasks``) is handled by ARQ directly
      (``finish_failed_job``) and is a documented known limitation.

    When PostgreSQL is not configured the recorder is ``None`` and the job runs
    exactly as before Task 020.
    """
    recorder = _recorder(ctx)
    job_id = ctx.get("job_id")
    if recorder is None or not isinstance(job_id, str):
        return await run()
    await recorder.record_job(
        job_id,
        function=function,
        source_type=source_type,
        source_uri=source_uri,
        status="running",
    )
    try:
        outcome = await run()
    except Retry:
        # Transient failure — ARQ will re-schedule the job.  Normally the row
        # stays at 'running' and the next attempt records the terminal state.
        # However, ARQ 0.28.0 short-circuits the coroutine when
        # ``job_try > max_tries``, so the next invocation after this one will
        # bypass ``_recorded_job`` entirely.  Detect that case now: if the
        # current attempt is the last one the coroutine will ever run
        # (``job_try >= max_tries``), record 'failed' immediately — best-effort,
        # never raised — before re-raising Retry so ARQ retains full ownership
        # of the Redis job state.
        job_try = ctx.get("job_try", 1)
        max_tries = _settings.job_max_tries
        if isinstance(job_try, int) and job_try >= max_tries:
            await recorder.record_job_status(
                job_id,
                status="failed",
                error="max retries exhausted",
            )
        raise
    except Exception as exc:
        await recorder.record_job_status(
            job_id, status="failed", error=type(exc).__name__
        )
        raise
    if outcome.get("status") == "complete":
        await recorder.record_job_status(job_id, status="complete")
    else:
        reason = outcome.get("reason")
        await recorder.record_job_status(
            job_id,
            status="failed",
            error=reason if isinstance(reason, str) else "job failed",
        )
    return outcome


async def ingest_url(
    ctx: dict[str, Any],
    *,
    url: str,
    document_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Background job: fetch a URL and ingest its text through the shared service."""
    return await _recorded_job(
        ctx,
        function=JOB_INGEST_URL,
        source_type="url",
        source_uri=url,
        run=lambda: _run_url_ingest(
            ctx, url=url, document_id=document_id, metadata=metadata
        ),
    )


async def _run_url_ingest(
    ctx: dict[str, Any],
    *,
    url: str,
    document_id: str | None,
    metadata: dict[str, Any] | None,
) -> dict[str, Any]:
    settings: Settings = ctx["settings"]
    service: IngestionService = ctx["ingestion_service"]
    fetch_client: httpx.AsyncClient = ctx["fetch_client"]
    try:
        result = await ingest_url_source(
            service,
            fetch_client,
            url=url,
            document_id=document_id,
            metadata=metadata,
        )
    except (FetchError, GitHubError) as exc:
        return _fetch_failure("url", exc, settings)
    except (OllamaError, QdrantError) as exc:
        raise Retry(defer=settings.job_retry_defer_seconds) from exc
    except ValueError as exc:
        return _failed("url", str(exc))

    logger.info(
        "Background URL ingestion complete: %s (%d chunks)",
        result.document_id,
        result.chunks,
    )
    return {
        "status": "complete",
        "source": "url",
        "document_id": result.document_id,
        "chunks": result.chunks,
    }


async def ingest_github(
    ctx: dict[str, Any],
    *,
    repository_url: str,
    ref: str | None = None,
    document_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Background job: ingest a public GitHub repository's selected text files.

    A fetch that succeeds for **at least one file** reports ``complete`` and its
    per-file counts, mirroring the synchronous ``POST /documents/github``
    response — a single bad file is not fatal. However, a run that ingested
    **no** file while at least one failed made no progress and is treated as a
    transient, whole-job failure: the per-file ingest failures here are
    swallowed inside the shared composition (so an outage of the embedding or
    vector service can never surface), and retrying the whole job is safe
    because ingestion is idempotent (deterministic ids, failure-safe
    replacement). The retry is bounded by ``max_tries``.
    """
    return await _recorded_job(
        ctx,
        function=JOB_INGEST_GITHUB,
        source_type="github",
        source_uri=repository_url,
        run=lambda: _run_github_ingest(
            ctx,
            repository_url=repository_url,
            ref=ref,
            document_id=document_id,
            metadata=metadata,
        ),
    )


async def _run_github_ingest(
    ctx: dict[str, Any],
    *,
    repository_url: str,
    ref: str | None,
    document_id: str | None,
    metadata: dict[str, Any] | None,
) -> dict[str, Any]:
    settings: Settings = ctx["settings"]
    service: IngestionService = ctx["ingestion_service"]
    fetch_client: httpx.AsyncClient = ctx["fetch_client"]
    try:
        summary = await ingest_github_source(
            service,
            fetch_client,
            repository_url=repository_url,
            ref=ref,
            document_id=document_id,
            metadata=metadata,
        )
    except (FetchError, GitHubError) as exc:
        return _fetch_failure("github", exc, settings)
    except (OllamaError, QdrantError) as exc:
        raise Retry(defer=settings.job_retry_defer_seconds) from exc
    except ValueError as exc:
        return _failed("github", str(exc))

    if summary.files_processed == 0 and summary.files_failed > 0:
        # Zero files ingested yet some failed: a systemic dependent-service
        # (Ollama/Qdrant) or repeated upstream (5xx) problem, not a per-file
        # content problem. Retry the whole job; ingestion is idempotent, so the
        # retry converges on the same documents. Bounded by ``max_tries``.
        logger.warning(
            "Background GitHub ingestion made no progress (%d file(s) failed); retrying",
            summary.files_failed,
        )
        raise Retry(defer=settings.job_retry_defer_seconds)

    logger.info(
        "Background GitHub ingestion complete: %s (%d/%d files, %d chunks)",
        summary.repository_url,
        summary.files_processed,
        summary.files_selected,
        summary.total_chunks,
    )
    return {
        "status": "complete",
        "source": "github",
        "repository_url": summary.repository_url,
        "files_selected": summary.files_selected,
        "files_processed": summary.files_processed,
        "files_skipped": summary.files_skipped,
        "files_failed": summary.files_failed,
        "total_chunks": summary.total_chunks,
    }


async def _startup(ctx: dict[str, Any]) -> None:
    """Create the worker's shared clients and ingestion service once at start.

    The HTTP clients are app-scoped and reused by every job (so the worker does
    not build a fresh connection pool per job); ARQ itself sets ``ctx["redis"]``
    to the pool it created, so this only wires the ingestion dependencies.

    The PostgreSQL metadata catalogue (Task 020) is wired here too. It is
    **optional**: without ``database_url`` no engine is built and the recorder is
    disabled, so the worker behaves exactly as before. The engine connects
    lazily, so an unreachable database does not stop the worker from starting -
    every catalogue write is best-effort and never fails a job.
    """
    settings = get_settings()
    http_client = create_http_client(settings)
    fetch_client = create_fetch_client(settings)
    qdrant = create_qdrant_client(settings, http_client)
    store = build_vector_store(settings=settings, qdrant=qdrant, http_client=http_client)
    db_engine = create_db_engine(settings)
    session_factory = (
        create_session_factory(db_engine) if db_engine is not None else None
    )
    recorder = build_metadata_recorder(session_factory)
    ctx["settings"] = settings
    ctx["http_client"] = http_client
    ctx["fetch_client"] = fetch_client
    ctx["qdrant_client"] = qdrant
    ctx["db_engine"] = db_engine
    ctx["metadata_recorder"] = recorder
    ctx["ingestion_service"] = build_ingestion_service(
        settings=settings, vector_store=store, metadata_recorder=recorder
    )
    logger.info(
        "Worker clients initialised (qdrant_url=%s, queue=%s, metadata=%s)",
        settings.qdrant_url,
        settings.job_queue_name,
        "enabled" if recorder.enabled else "disabled",
    )


async def _shutdown(ctx: dict[str, Any]) -> None:
    """Close the worker's HTTP clients and dispose the metadata engine."""
    fetch_client = ctx.get("fetch_client")
    if fetch_client is not None:
        await fetch_client.aclose()
    http_client = ctx.get("http_client")
    if http_client is not None:
        await http_client.aclose()
    db_engine = ctx.get("db_engine")
    if db_engine is not None:
        await db_engine.dispose()
    logger.info("Worker clients closed")


_settings = get_settings()


class WorkerSettings:
    """ARQ worker configuration (a plain class, per ARQ's settings contract).

    Concurrency stays small because embedding is CPU/GPU bound on the dev
    machine (see ``AGENTS.md`` §4); the job timeout, result retention, retry
    count and queue name come from the same settings the API uses, so an
    enqueued job and this worker always agree. ``retry_jobs`` lets a job raise
    :class:`arq.Retry` to request another attempt.
    """

    functions: ClassVar[list] = [
        func(ingest_url, name=JOB_INGEST_URL, max_tries=_settings.job_max_tries),
        func(ingest_github, name=JOB_INGEST_GITHUB, max_tries=_settings.job_max_tries),
    ]
    on_startup = _startup
    on_shutdown = _shutdown
    redis_settings = build_redis_settings(_settings)
    queue_name = _settings.job_queue_name
    max_jobs = _settings.job_max_concurrency
    job_timeout = _settings.job_timeout_seconds
    keep_result = _settings.job_result_retention_seconds
    max_tries = _settings.job_max_tries
    retry_jobs = True
