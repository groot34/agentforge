"""Asynchronous ingestion job endpoints (Phase 2, Task 015).

Thin HTTP layer over :mod:`app.services.queue`. Submitting a job validates the
request and enqueues it on Redis, returning ``202`` with a job id the client can
poll; nothing is fetched or embedded during the request. The synchronous
``/documents/*`` endpoints are unchanged — this is an additional path over the
same ingestion services.

Supported sources are the two whose fetching is safe to run detached from the
request: **URL** and **GitHub repository**. Direct text and uploaded-file bytes
are intentionally *not* queued (uploads stay synchronous) so Redis job arguments
stay small — see the README "Known limitations".
"""

from __future__ import annotations

from typing import Annotated, Any

from arq.connections import ArqRedis
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, StringConstraints

from app.clients import get_redis_pool
from app.services.metadata import MetadataRecorder, get_metadata_recorder
from app.services.queue import (
    JOB_INGEST_GITHUB,
    JOB_INGEST_URL,
    enqueue_github_ingest,
    enqueue_url_ingest,
    get_job_status,
)

router = APIRouter(prefix="/jobs", tags=["jobs"])

# Strips surrounding whitespace and rejects an empty result (mirrors the
# documents router), so a whitespace-only source is a 422 rather than a no-op.
NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

RedisDep = Annotated[ArqRedis, Depends(get_redis_pool)]
RecorderDep = Annotated[MetadataRecorder, Depends(get_metadata_recorder)]


class UrlJobRequest(BaseModel):
    """Queue a URL ingestion: the URL plus optional id and metadata."""

    url: NonEmptyText = Field(description="Public http(s) URL to fetch and ingest.")
    document_id: str | None = Field(
        default=None, description="Optional document id (a UUID is generated if omitted)."
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Metadata copied onto every stored chunk."
    )


class GitHubJobRequest(BaseModel):
    """Queue a GitHub repository ingestion: the reference plus optional overrides."""

    repository_url: NonEmptyText = Field(
        description=(
            "Public GitHub repository URL (https://github.com/<owner>/<repo>, "
            "optionally /tree/<ref>[/subpath]) or the '<owner>/<repo>' shorthand."
        )
    )
    document_id: str | None = Field(
        default=None,
        description="Optional per-file document id prefix (deterministic when omitted).",
    )
    ref: str | None = Field(
        default=None,
        description="Optional branch, tag or commit SHA (overrides any ref in the URL).",
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Metadata copied onto every stored chunk."
    )


class JobSubmissionResponse(BaseModel):
    """Returned by ``202`` on submission: the id to poll and its initial state."""

    job_id: str
    status: str = "queued"
    deduplicated: bool = Field(
        default=False,
        description=(
            "True when an identical job was already queued or its result is still "
            "retained, so this submission reused the existing job instead of a new one."
        ),
    )


class JobStatusResponse(BaseModel):
    """The current state of a job; ``result`` is set when complete, ``error`` when failed."""

    job_id: str
    status: str = Field(
        description="One of: queued, running, complete, failed, not_found."
    )
    result: dict[str, Any] | None = None
    error: str | None = None


@router.post(
    "/ingest/url",
    response_model=JobSubmissionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def submit_url_ingest(
    payload: UrlJobRequest, redis: RedisDep, recorder: RecorderDep
) -> JobSubmissionResponse:
    """Queue a URL ingestion job; returns ``202`` with the job id.

    When a *new* job is created it is also recorded in the metadata catalogue as
    ``queued`` (best-effort; a deduplicated submission reuses the existing job
    and its recorded state is left untouched).
    """
    submission = await enqueue_url_ingest(
        redis,
        url=payload.url,
        document_id=payload.document_id,
        metadata=payload.metadata,
    )
    if submission.created:
        await recorder.record_job(
            submission.job_id,
            function=JOB_INGEST_URL,
            source_type="url",
            source_uri=payload.url,
            status="queued",
        )
    return JobSubmissionResponse(
        job_id=submission.job_id, deduplicated=not submission.created
    )


@router.post(
    "/ingest/github",
    response_model=JobSubmissionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def submit_github_ingest(
    payload: GitHubJobRequest, redis: RedisDep, recorder: RecorderDep
) -> JobSubmissionResponse:
    """Queue a GitHub repository ingestion job; returns ``202`` with the job id."""
    submission = await enqueue_github_ingest(
        redis,
        repository_url=payload.repository_url,
        ref=payload.ref,
        document_id=payload.document_id,
        metadata=payload.metadata,
    )
    if submission.created:
        await recorder.record_job(
            submission.job_id,
            function=JOB_INGEST_GITHUB,
            source_type="github",
            source_uri=payload.repository_url,
            status="queued",
        )
    return JobSubmissionResponse(
        job_id=submission.job_id, deduplicated=not submission.created
    )


@router.get("/{job_id}", response_model=JobStatusResponse)
async def job_status(job_id: str, redis: RedisDep) -> JobStatusResponse:
    """Return a job's status, result summary or a safe failure reason.

    An unknown or expired job id is a clean ``404``. Failures never expose a
    traceback or upstream detail — only a controlled message (see
    :func:`app.services.queue.get_job_status`).
    """
    view = await get_job_status(redis, job_id)
    if view.status == "not_found":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="job not found or result expired",
        )
    return JobStatusResponse(
        job_id=view.job_id,
        status=view.status,
        result=view.result,
        error=view.error,
    )
