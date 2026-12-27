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
"""

from __future__ import annotations

import logging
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
from app.services.github_fetch import GitHubError
from app.services.ingest_tasks import ingest_github_source, ingest_url_source
from app.services.ingestion import IngestionService, build_ingestion_service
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


async def ingest_url(
    ctx: dict[str, Any],
    *,
    url: str,
    document_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Background job: fetch a URL and ingest its text through the shared service."""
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
    """
    settings = get_settings()
    http_client = create_http_client(settings)
    fetch_client = create_fetch_client(settings)
    qdrant = create_qdrant_client(settings, http_client)
    store = build_vector_store(settings=settings, qdrant=qdrant, http_client=http_client)
    ctx["settings"] = settings
    ctx["http_client"] = http_client
    ctx["fetch_client"] = fetch_client
    ctx["qdrant_client"] = qdrant
    ctx["ingestion_service"] = build_ingestion_service(
        settings=settings, vector_store=store
    )
    logger.info(
        "Worker clients initialised (qdrant_url=%s, queue=%s)",
        settings.qdrant_url,
        settings.job_queue_name,
    )


async def _shutdown(ctx: dict[str, Any]) -> None:
    """Close the worker's HTTP clients (the Qdrant client borrows the shared one)."""
    fetch_client = ctx.get("fetch_client")
    if fetch_client is not None:
        await fetch_client.aclose()
    http_client = ctx.get("http_client")
    if http_client is not None:
        await http_client.aclose()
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
