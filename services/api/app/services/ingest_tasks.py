"""Reusable ingestion compositions shared by the API and the ARQ worker (Task 015).

Both the synchronous ``POST /documents/url`` / ``POST /documents/github`` routes
and the asynchronous ``ingest_url`` / ``ingest_github`` background jobs need the
same "fetch behind the SSRF guard, then ingest through ``IngestionService``"
composition. Keeping it in one module means the fetching, per-file accounting,
deterministic document identity and failure-safe replacement are defined once
rather than duplicated between the request path and the worker.

Nothing here performs I/O of its own beyond calling the existing services: the
fetch helpers (``app.services.url_fetch`` / ``app.services.github_fetch``) and
the ingestion service are the same ones the synchronous endpoints use, so
behaviour is identical whether a source is ingested inline or in the background.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.services.github_fetch import (
    GitHubError,
    RepoRef,
    fetch_file_text,
    list_repository_files,
    parse_repository,
    resolve_ref,
)
from app.services.ingestion import IngestionResult, IngestionService
from app.services.ollama import OllamaError
from app.services.qdrant import QdrantError
from app.services.url_fetch import FetchError, fetch_text

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FileOutcome:
    """One repository file's ingestion outcome (path plus id/chunks or reason)."""

    path: str
    document_id: str | None = None
    chunks: int = 0
    reason: str | None = None


@dataclass(frozen=True)
class GitHubIngestSummary:
    """Summary of a repository ingestion with processed/skipped/failed counts."""

    repository_url: str
    owner: str
    repository: str
    ref: str
    commit_sha: str
    files_selected: int
    files_processed: int
    files_skipped: int
    files_failed: int
    files_excluded: int
    total_chunks: int
    limit_reached: bool
    documents: list[FileOutcome] = field(default_factory=list)
    skipped: list[FileOutcome] = field(default_factory=list)
    failed: list[FileOutcome] = field(default_factory=list)


async def ingest_url_source(
    service: IngestionService,
    fetch_client: httpx.AsyncClient,
    *,
    url: str,
    document_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> IngestionResult:
    """Fetch a public URL behind the SSRF guard and ingest its extracted text.

    Raises:
        FetchError: from :func:`app.services.url_fetch.fetch_text` (400 invalid
            URL, 413 oversize, 415 unsupported type, 422 empty, 502 upstream).
        OllamaError / QdrantError: if embedding or storage fails.
        ValueError: if the extracted text contains no usable content.
    """
    document = await fetch_text(url, settings=service.settings, client=fetch_client)
    merged = dict(metadata or {})
    merged.setdefault("source_url", url)
    return await service.ingest(
        text=document.text,
        document_id=document_id,
        metadata=merged,
        source_type="url",
        source_uri=url,
    )


def file_document_id(prefix: str, repo_slug: str, path: str) -> str:
    """Stable, repository-scoped per-file document id (latest-state identity).

    The id is ``<prefix>:<owner>/<repo>:<path>`` and deliberately **excludes** the
    commit SHA: a newer commit's version of a file then targets the *same* id and
    **replaces** the earlier content instead of accumulating a second, stale copy.
    The repository identity keeps files of two different repositories isolated
    (even under a shared caller prefix) and the path keeps a repository's files
    from mixing under one id. The commit that produced the current content is
    recorded in metadata (``repository_commit``), not in the id.
    """
    return f"{prefix}:{repo_slug}:{path}"


def github_file_metadata(
    repo: RepoRef, listing_ref: str, commit_sha: str, path: str
) -> dict[str, Any]:
    """Source provenance written onto every chunk (authoritative, not spoofable)."""
    return {
        "source_type": "github",
        "repository_url": f"https://github.com/{repo.slug}",
        "repository_owner": repo.owner,
        "repository_name": repo.repo,
        "repository_ref": listing_ref,
        "repository_commit": commit_sha,
        "file_path": path,
    }


async def ingest_github_source(
    service: IngestionService,
    fetch_client: httpx.AsyncClient,
    *,
    repository_url: str,
    ref: str | None = None,
    document_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> GitHubIngestSummary:
    """Fetch a public GitHub repository's text files and ingest each one.

    The repository reference is untrusted: :func:`parse_repository` accepts only
    ``github.com`` URLs (or the ``owner/repo`` shorthand), and
    :func:`list_repository_files` / :func:`fetch_file_text` contact only the
    configured GitHub REST/raw hosts, validating and IP-pinning every hop through
    the Task 012 SSRF guard. Files are filtered by an extension allowlist, an
    excluded-directory list and a lockfile denylist, and bounded by file-count,
    per-file and total-size caps. Nothing reaches the ingestion service until it
    has passed all of the above.

    Each file becomes its own document with a **stable, repository-scoped** id
    (see :func:`file_document_id`). Replacement is failure-safe (the previous
    chunks are removed only after the new content is written) and, after a
    complete listing, files the commit removed or renamed away are pruned so their
    earlier chunks do not linger as stale search results.

    Raises:
        GitHubError: 400 (invalid reference), 404 (repo/ref not found), 502
            (upstream failure or a truncated file tree) or 503 (rate limit).
            Per-file fetch and embed/store failures are recorded in
            ``skipped``/``failed`` rather than raised, and a stale-document
            cleanup failure is logged and ignored.
    """
    settings = service.settings
    repo = resolve_ref(parse_repository(repository_url), ref)
    listing = await list_repository_files(repo, settings=settings, client=fetch_client)

    base = (document_id or "").strip()
    prefix = base or "github"

    documents: list[FileOutcome] = []
    skipped: list[FileOutcome] = []
    failed: list[FileOutcome] = []
    total_chunks = 0
    total_bytes = 0

    for candidate in listing.candidates:
        file_id = file_document_id(prefix, repo.slug, candidate.path)
        if total_bytes >= settings.github_max_total_bytes:
            skipped.append(
                FileOutcome(path=candidate.path, reason="total size limit reached")
            )
            continue
        try:
            text = await fetch_file_text(
                repo,
                listing.commit_sha,
                candidate.path,
                settings=settings,
                client=fetch_client,
            )
        except FetchError as exc:
            skipped.append(FileOutcome(path=candidate.path, reason=str(exc)))
            continue
        except GitHubError as exc:
            failed.append(FileOutcome(path=candidate.path, reason=str(exc)))
            continue

        size = len(text.encode("utf-8"))
        if total_bytes + size > settings.github_max_total_bytes:
            skipped.append(
                FileOutcome(path=candidate.path, reason="total size limit reached")
            )
            continue
        total_bytes += size

        merged = dict(metadata or {})
        merged.update(github_file_metadata(repo, listing.ref, listing.commit_sha, candidate.path))
        try:
            # Failure-safe replace: the deterministic id means re-ingesting the
            # same repo/file overwrites its earlier chunks, but the old content is
            # only removed after the new content is written, so a failed embed or
            # store leaves the previously ingested document intact.
            result = await service.replace_document(
                text=text,
                document_id=file_id,
                metadata=merged,
                source_type="github",
                source_uri=f"https://github.com/{repo.slug}",
            )
        except (OllamaError, QdrantError) as exc:
            failed.append(FileOutcome(path=candidate.path, reason=str(exc)))
            continue

        documents.append(
            FileOutcome(path=candidate.path, document_id=result.document_id, chunks=result.chunks)
        )
        total_chunks += result.chunks

    # Latest-state identity: a file this commit removed or renamed away would
    # otherwise leave its earlier chunks behind as stale, duplicated results, so
    # prune the repository's documents whose path is no longer selected. Only a
    # complete listing is authoritative about which files still exist, so a capped
    # (limit_reached) listing is never used for pruning. Cleanup is best-effort: it
    # never fails an ingestion whose files were written.
    if not listing.limit_reached:
        try:
            await service.prune_stale_documents(
                match_key="repository_url",
                match_value=f"https://github.com/{repo.slug}",
                path_key="file_path",
                keep_paths={candidate.path for candidate in listing.candidates},
                scope_prefix=f"{repo.subpath}/" if repo.subpath else "",
            )
        except QdrantError as exc:
            logger.warning("Stale document cleanup failed for %s: %s", repo.slug, exc)

    return GitHubIngestSummary(
        repository_url=f"https://github.com/{repo.slug}",
        owner=repo.owner,
        repository=repo.repo,
        ref=listing.ref,
        commit_sha=listing.commit_sha,
        files_selected=len(listing.candidates),
        files_processed=len(documents),
        files_skipped=len(skipped),
        files_failed=len(failed),
        files_excluded=listing.ignored_files,
        total_chunks=total_chunks,
        limit_reached=listing.limit_reached,
        documents=documents,
        skipped=skipped,
        failed=failed,
    )
