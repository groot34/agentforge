"""Background job queue helpers (Phase 2, Task 015).

A thin, testable wrapper around ARQ's enqueue/status API. It owns three things
and nothing else:

* the **job names** shared by the API (which enqueues) and the worker (which
  registers the functions), so the two can never drift apart;
* a **deduplicated enqueue** that derives a deterministic job id from the source
  plus its arguments, so re-submitting the same ingestion does not create a
  second job while the first is still tracked by Redis;
* a **sanitised status view** that maps ARQ's internal job states onto a small
  documented set (``queued`` / ``running`` / ``complete`` / ``failed`` /
  ``not_found``) and never exposes a raw traceback or exception string.

Job arguments stay small: only the source reference (URL / repository) and
optional metadata travel through Redis. Uploaded file bytes are never enqueued
(they are handled by the synchronous upload endpoint).
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from typing import Any

from arq.connections import ArqRedis
from arq.constants import default_queue_name as _DEFAULT_QUEUE
from arq.jobs import Job, JobStatus
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

# Job function names. These must match the names under which the coroutines are
# registered in ``app.worker`` (passed explicitly to ``arq.worker.func``), so the
# API and the worker share one definition.
JOB_INGEST_URL = "ingest_url"
JOB_INGEST_GITHUB = "ingest_github"

# Number of hex characters of the sha256 digest kept in a derived job id. Short
# enough to stay readable, long enough that a collision is not a practical risk.
_JOB_ID_DIGEST_CHARS = 32


class QueueError(RuntimeError):
    """The job queue (Redis) is unavailable, or a job could not be queued."""


@dataclass(frozen=True)
class JobSubmission:
    """Outcome of an enqueue: the job id plus whether a new job was created."""

    job_id: str
    created: bool


@dataclass(frozen=True)
class JobStatusView:
    """A safe, external view of a job's state.

    ``status`` is one of ``queued``, ``running``, ``complete``, ``failed`` or
    ``not_found``. ``result`` is a small summary dict on success; ``error`` is a
    controlled, non-sensitive message on failure.
    """

    job_id: str
    status: str
    result: dict[str, Any] | None = None
    error: str | None = None


def _dedupe_job_id(function: str, payload: dict[str, Any]) -> str:
    """Derive a deterministic job id from the function name and its arguments.

    Re-submitting the *same* request produces the same id; ARQ refuses to enqueue
    a job whose id (or stored result) already exists, so the duplicate is dropped
    instead of ingesting the same source twice. The id is a hash, so no URL,
    token or metadata value is exposed in the id itself.
    """
    canonical = json.dumps(
        {"function": function, "payload": payload}, sort_keys=True, default=str
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:_JOB_ID_DIGEST_CHARS]
    return f"{function}:{digest}"


async def _enqueue(
    redis: ArqRedis, function: str, payload: dict[str, Any]
) -> JobSubmission:
    """Enqueue ``function`` with a deterministic id; map Redis failures to 503."""
    job_id = _dedupe_job_id(function, payload)
    try:
        job = await redis.enqueue_job(function, _job_id=job_id, **payload)
    except (RedisError, OSError) as exc:
        raise QueueError("job queue unavailable") from exc
    # ``enqueue_job`` returns ``None`` when a job with this id already exists.
    return JobSubmission(job_id=job_id, created=job is not None)


async def enqueue_url_ingest(
    redis: ArqRedis,
    *,
    url: str,
    document_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> JobSubmission:
    """Queue a URL ingestion job (fetch behind the SSRF guard, then ingest)."""
    payload: dict[str, Any] = {
        "url": url,
        "document_id": document_id,
        "metadata": dict(metadata or {}),
    }
    return await _enqueue(redis, JOB_INGEST_URL, payload)


async def enqueue_github_ingest(
    redis: ArqRedis,
    *,
    repository_url: str,
    ref: str | None = None,
    document_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> JobSubmission:
    """Queue a GitHub repository ingestion job (fetch selected files, then ingest each)."""
    payload: dict[str, Any] = {
        "repository_url": repository_url,
        "ref": ref,
        "document_id": document_id,
        "metadata": dict(metadata or {}),
    }
    return await _enqueue(redis, JOB_INGEST_GITHUB, payload)


def _queue_name(redis: ArqRedis) -> str:
    """The queue a pool is bound to (falls back to ARQ's default)."""
    return getattr(redis, "default_queue_name", _DEFAULT_QUEUE)


async def get_job_status(redis: ArqRedis, job_id: str) -> JobStatusView:
    """Return a sanitised status view for ``job_id``.

    A job that the worker completed with a structured ``{"status": "failed"}``
    result is reported as ``failed`` with the worker's own reason; a job that
    raised an unexpected exception is reported as ``failed`` with a generic
    message, so a traceback or upstream detail is never leaked to a client.
    """
    job = Job(job_id, redis, _queue_name=_queue_name(redis))
    try:
        status = await job.status()
    except (RedisError, OSError) as exc:
        raise QueueError("job queue unavailable") from exc

    if status is JobStatus.not_found:
        return JobStatusView(job_id=job_id, status="not_found")
    if status is JobStatus.in_progress:
        return JobStatusView(job_id=job_id, status="running")
    if status in (JobStatus.queued, JobStatus.deferred):
        return JobStatusView(job_id=job_id, status="queued")

    # status is complete: the result key exists.
    try:
        info = await job.result_info()
    except (RedisError, OSError) as exc:
        raise QueueError("job queue unavailable") from exc
    if info is None:
        # The result expired between the two reads; treat it as still pending.
        return JobStatusView(job_id=job_id, status="queued")
    if not info.success:
        return JobStatusView(job_id=job_id, status="failed", error="job failed")
    payload = info.result if isinstance(info.result, dict) else None
    if payload is not None and payload.get("status") == "failed":
        reason = payload.get("reason")
        return JobStatusView(
            job_id=job_id,
            status="failed",
            error=reason if isinstance(reason, str) else "job failed",
        )
    return JobStatusView(job_id=job_id, status="complete", result=payload)
