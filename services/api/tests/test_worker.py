"""Tests for the ARQ worker job functions (Phase 2, Task 015).

The worker coroutines are driven directly with a hand-built ARQ ``ctx`` (the same
keys ``on_startup`` installs), so no worker process, Redis, Qdrant or Ollama is
needed. HTTP is faked with ``httpx.MockTransport`` and DNS with an injected
resolver, reusing the Task 012/013 SSRF-guarded fetchers through the shared
``app.services.ingest_tasks`` compositions — proving the worker reuses the same
ingestion path as the synchronous endpoints rather than duplicating it.

Covered: a successful run, permanent validation failures (invalid URL, private
address, bad repository reference), transient upstream failures (retried),
client/service failure handling, per-file failures not failing the job, the
worker lifecycle (clients created once and closed) and the ``WorkerSettings``
contract.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import pytest
from arq import Retry
from arq.worker import create_worker

from app import worker
from app.config import Settings
from app.services import github_fetch, url_fetch
from app.services.ingestion import IngestionResult
from app.services.ollama import OllamaError
from app.services.qdrant import QdrantError
from tests.test_github_fetch import PUBLIC_IP, _github_handler, _resolver


class _StubService:
    """Minimal stand-in for :class:`IngestionService` used by the worker jobs."""

    def __init__(
        self,
        *,
        settings=None,
        ingest_error=None,
        replace_error=None,
        replace_error_paths: set[str] | None = None,
    ) -> None:
        self._settings = settings or Settings(_env_file=None)  # type: ignore[call-arg]
        self._ingest_error = ingest_error
        self._replace_error = replace_error
        # When set, ``replace_error`` is raised only for these file paths, so a
        # test can fail a subset of a repository's files (partial failure).
        self._replace_error_paths = replace_error_paths
        self.ingested: list[dict] = []
        self.replaced: list[dict] = []
        self.pruned: list[dict] = []

    @property
    def settings(self) -> Settings:
        return self._settings

    async def ingest(
        self,
        *,
        text,
        document_id=None,
        metadata=None,
        source_type=None,
        source_uri=None,
    ) -> IngestionResult:
        if self._ingest_error is not None:
            raise self._ingest_error
        self.ingested.append(
            {
                "text": text,
                "document_id": document_id,
                "metadata": metadata,
                "source_type": source_type,
                "source_uri": source_uri,
            }
        )
        return IngestionResult(
            document_id=document_id or "generated-id", chunks=2, point_ids=["p0", "p1"]
        )

    async def replace_document(
        self,
        *,
        text,
        document_id=None,
        metadata=None,
        source_type=None,
        source_uri=None,
    ) -> IngestionResult:
        path = (metadata or {}).get("file_path")
        if self._replace_error is not None and (
            self._replace_error_paths is None or path in self._replace_error_paths
        ):
            raise self._replace_error
        self.replaced.append(
            {
                "text": text,
                "document_id": document_id,
                "metadata": metadata,
                "source_type": source_type,
                "source_uri": source_uri,
            }
        )
        return IngestionResult(
            document_id=document_id or "generated-id", chunks=1, point_ids=["p0"]
        )

    async def prune_stale_documents(
        self, *, match_key, match_value, path_key, keep_paths, scope_prefix=""
    ) -> int:
        self.pruned.append(
            {
                "match_key": match_key,
                "match_value": match_value,
                "path_key": path_key,
                "keep_paths": keep_paths,
                "scope_prefix": scope_prefix,
            }
        )
        return 0


def _ctx(service: _StubService, fetch_client: httpx.AsyncClient) -> dict:
    """Build the ARQ job context the worker jobs read (mirrors ``on_startup``)."""
    return {
        "settings": service.settings,
        "ingestion_service": service,
        "fetch_client": fetch_client,
    }


@asynccontextmanager
async def _fetch_client(handler) -> AsyncIterator[httpx.AsyncClient]:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        yield client
    finally:
        await client.aclose()


def _text_handler(body: bytes, *, content_type: str = "text/plain"):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": content_type}, content=body)

    return handler


# --- URL jobs -----------------------------------------------------------------


async def test_ingest_url_success_uses_shared_composition(monkeypatch) -> None:
    service = _StubService()
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_text_handler(b"Hello from the docs page")) as fetch:
        result = await worker.ingest_url(
            _ctx(service, fetch),
            url="https://docs.example.com/guide",
            document_id="doc-9",
        )

    assert result == {
        "status": "complete",
        "source": "url",
        "document_id": "doc-9",
        "chunks": 2,
    }
    assert service.ingested[0]["metadata"]["source_url"] == "https://docs.example.com/guide"


async def test_ingest_url_invalid_scheme_is_a_permanent_failure(monkeypatch) -> None:
    service = _StubService()
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_text_handler(b"nope")) as fetch:
        result = await worker.ingest_url(_ctx(service, fetch), url="ftp://example.com/x")

    assert result["status"] == "failed"
    assert result["source"] == "url"
    assert result["reason"]
    assert service.ingested == []


async def test_ingest_url_private_address_is_a_permanent_failure(monkeypatch) -> None:
    service = _StubService()
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver("10.0.0.5"))
    async with _fetch_client(_text_handler(b"nope")) as fetch:
        result = await worker.ingest_url(
            _ctx(service, fetch), url="https://internal.example.com/x"
        )

    assert result["status"] == "failed"
    assert service.ingested == []


async def test_ingest_url_upstream_5xx_is_retried(monkeypatch) -> None:
    service = _StubService()
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver(PUBLIC_IP))

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    async with _fetch_client(handler) as fetch:
        with pytest.raises(Retry) as excinfo:
            await worker.ingest_url(
                _ctx(service, fetch), url="https://docs.example.com/down"
            )

    assert excinfo.value.defer_score == 5000  # 5s backoff
    assert service.ingested == []


async def test_ingest_url_embedding_failure_is_retried(monkeypatch) -> None:
    service = _StubService(ingest_error=OllamaError("embedding service down"))
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_text_handler(b"page body")) as fetch:
        with pytest.raises(Retry):
            await worker.ingest_url(
                _ctx(service, fetch), url="https://docs.example.com/guide"
            )


async def test_ingest_url_storage_failure_is_retried(monkeypatch) -> None:
    service = _StubService(ingest_error=QdrantError("qdrant down"))
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_text_handler(b"page body")) as fetch:
        with pytest.raises(Retry):
            await worker.ingest_url(
                _ctx(service, fetch), url="https://docs.example.com/guide"
            )


async def test_ingest_url_value_error_is_a_permanent_failure(monkeypatch) -> None:
    service = _StubService(ingest_error=ValueError("no usable content"))
    monkeypatch.setattr(url_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_text_handler(b"page body")) as fetch:
        result = await worker.ingest_url(
            _ctx(service, fetch), url="https://docs.example.com/guide"
        )

    assert result["status"] == "failed"
    assert result["reason"] == "no usable content"


# --- GitHub jobs --------------------------------------------------------------


async def test_ingest_github_success_uses_shared_composition(monkeypatch) -> None:
    service = _StubService()
    monkeypatch.setattr(github_fetch, "resolve_host", _resolver(PUBLIC_IP))
    handler = _github_handler(files={"README.md": b"# Title\n\nBody text."})
    async with _fetch_client(handler) as fetch:
        result = await worker.ingest_github(
            _ctx(service, fetch), repository_url="https://github.com/owner/repo"
        )

    assert result["status"] == "complete"
    assert result["source"] == "github"
    assert result["repository_url"] == "https://github.com/owner/repo"
    assert result["files_processed"] == 1
    assert result["total_chunks"] == 1
    assert service.replaced[0]["document_id"] == "github:owner/repo:README.md"


async def test_ingest_github_invalid_reference_is_a_permanent_failure(monkeypatch) -> None:
    service = _StubService()
    monkeypatch.setattr(github_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_github_handler()) as fetch:
        result = await worker.ingest_github(
            _ctx(service, fetch), repository_url="not-a-repository-reference"
        )

    assert result["status"] == "failed"
    assert result["source"] == "github"
    assert service.replaced == []


async def test_ingest_github_upstream_5xx_is_retried(monkeypatch) -> None:
    service = _StubService()
    monkeypatch.setattr(github_fetch, "resolve_host", _resolver(PUBLIC_IP))
    async with _fetch_client(_github_handler(repo_status=500)) as fetch:
        with pytest.raises(Retry):
            await worker.ingest_github(
                _ctx(service, fetch), repository_url="https://github.com/owner/repo"
            )


async def test_ingest_github_partial_failure_still_completes(monkeypatch) -> None:
    """One file failing to embed does not fail the job while another succeeds."""
    service = _StubService(
        replace_error=OllamaError("embedding service down"),
        replace_error_paths={"BROKEN.md"},
    )
    monkeypatch.setattr(github_fetch, "resolve_host", _resolver(PUBLIC_IP))
    handler = _github_handler(
        files={"README.md": b"# Title\n\nBody text.", "BROKEN.md": b"# Broken\n\nBody."}
    )
    async with _fetch_client(handler) as fetch:
        result = await worker.ingest_github(
            _ctx(service, fetch), repository_url="https://github.com/owner/repo"
        )

    assert result["status"] == "complete"
    assert result["files_processed"] == 1
    assert result["files_failed"] == 1


async def test_ingest_github_no_progress_is_retried(monkeypatch) -> None:
    """Zero files ingested while at least one failed is transient: retry the job.

    Per-file embed/store failures are swallowed into the summary by the shared
    composition, so a total Ollama/Qdrant outage would otherwise report a false
    ``complete`` with nothing ingested. Retrying the whole job is safe because
    ingestion is idempotent; the retry stays bounded by ``max_tries``.
    """
    service = _StubService(replace_error=OllamaError("embedding service down"))
    monkeypatch.setattr(github_fetch, "resolve_host", _resolver(PUBLIC_IP))
    handler = _github_handler(files={"README.md": b"# Title\n\nBody text."})
    async with _fetch_client(handler) as fetch:
        with pytest.raises(Retry) as excinfo:
            await worker.ingest_github(
                _ctx(service, fetch), repository_url="https://github.com/owner/repo"
            )

    assert excinfo.value.defer_score == 5000  # 5s backoff


# --- lifecycle and worker configuration --------------------------------------


async def test_startup_wires_clients_and_shutdown_closes_them() -> None:
    ctx: dict = {}
    await worker._startup(ctx)
    try:
        assert isinstance(ctx["settings"], Settings)
        assert isinstance(ctx["http_client"], httpx.AsyncClient)
        assert isinstance(ctx["fetch_client"], httpx.AsyncClient)
        assert ctx["ingestion_service"].settings is ctx["settings"]
        assert ctx["qdrant_client"] is not None
    finally:
        await worker._shutdown(ctx)

    assert ctx["http_client"].is_closed
    assert ctx["fetch_client"].is_closed


async def test_worker_settings_register_both_jobs_with_configured_limits() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    instance = create_worker(worker.WorkerSettings)

    assert set(instance.functions) == {"ingest_url", "ingest_github"}
    assert instance.queue_name == settings.job_queue_name
    assert instance.max_jobs == settings.job_max_concurrency
    assert instance.job_timeout_s == settings.job_timeout_seconds
    assert instance.keep_result_s == settings.job_result_retention_seconds
    assert instance.max_tries == settings.job_max_tries
    assert instance.retry_jobs is True
    assert instance.functions["ingest_url"].max_tries == settings.job_max_tries
