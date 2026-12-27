"""Document ingestion endpoints (Phase 2, Task 009).

Thin HTTP layer over :class:`app.services.ingestion.IngestionService`. As with
the vector router, all logic lives in the service; these handlers validate
input, delegate and shape the response. Ollama/Qdrant failures become 503 via
the application-level handlers in ``app.main``; invalid input is a 422.
"""

from __future__ import annotations

import json
import logging
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, Field, StringConstraints

from app.clients import get_fetch_client, get_http_client, get_qdrant_client
from app.services.github_fetch import (
    GitHubError,
    RepoRef,
    fetch_file_text,
    list_repository_files,
    parse_repository,
    resolve_ref,
)
from app.services.ingestion import IngestionService, build_ingestion_service
from app.services.ollama import OllamaError
from app.services.qdrant import QdrantError
from app.services.uploads import extract_text, read_bounded
from app.services.url_fetch import FetchError, fetch_text
from app.services.vector_store import build_vector_store

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/documents", tags=["documents"])

# Strips surrounding whitespace and rejects an empty result, so a
# whitespace-only document is a 422 rather than a silent no-op.
NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


async def get_ingestion_service(request: Request) -> IngestionService:
    """FastAPI dependency assembling the ingestion service from shared clients."""
    qdrant = await get_qdrant_client(request)
    http_client = await get_http_client(request)
    store = build_vector_store(qdrant=qdrant, http_client=http_client)
    return build_ingestion_service(vector_store=store)


ServiceDep = Annotated[IngestionService, Depends(get_ingestion_service)]

# The dedicated, lifespan-managed HTTP client for untrusted URL fetches. It is
# pinned to validated IPs and not keep-alive pooled (see ``app.clients``), so it
# is separate from the shared pool; injecting it also lets tests supply a mock
# transport.
FetchClientDep = Annotated[httpx.AsyncClient, Depends(get_fetch_client)]


class IngestRequest(BaseModel):
    """Ingest one document: text plus optional id and metadata."""

    text: NonEmptyText = Field(description="Document text to chunk, embed and store.")
    document_id: str | None = Field(
        default=None, description="Optional document id (a UUID is generated if omitted)."
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Metadata copied onto every stored chunk."
    )


class IngestResponse(BaseModel):
    document_id: str
    chunks: int
    point_ids: list[str]


class UrlIngestRequest(BaseModel):
    """Ingest a documentation URL: the URL plus optional id and metadata."""

    url: NonEmptyText = Field(description="Public http(s) URL to fetch and ingest.")
    document_id: str | None = Field(
        default=None, description="Optional document id (a UUID is generated if omitted)."
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Metadata copied onto every stored chunk."
    )


class DeleteDocumentResponse(BaseModel):
    document_id: str
    deleted: int


@router.post(
    "/ingest", response_model=IngestResponse, status_code=status.HTTP_201_CREATED
)
async def ingest_document(payload: IngestRequest, service: ServiceDep) -> IngestResponse:
    """Chunk, embed and store a document; returns the id and stored chunk ids."""
    result = await service.ingest(
        text=payload.text,
        document_id=payload.document_id,
        metadata=payload.metadata,
    )
    return IngestResponse(
        document_id=result.document_id,
        chunks=result.chunks,
        point_ids=result.point_ids,
    )


@router.delete("/{document_id}", response_model=DeleteDocumentResponse)
async def delete_document(
    document_id: str, service: ServiceDep
) -> DeleteDocumentResponse:
    """Delete every stored chunk belonging to ``document_id``."""
    deleted = await service.delete_document(document_id)
    return DeleteDocumentResponse(document_id=document_id, deleted=deleted)


def _build_metadata(
    raw: str | None, *, filename: str | None
) -> dict[str, Any]:
    """Merge caller metadata (a JSON object string) with basic file provenance."""
    metadata: dict[str, Any] = {}
    if raw is not None and raw.strip():
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise HTTPException(
                status_code=422, detail=f"metadata must be valid JSON: {exc}"
            ) from exc
        if not isinstance(parsed, dict):
            raise HTTPException(status_code=422, detail="metadata must be a JSON object")
        metadata.update(parsed)
    if filename:
        metadata["filename"] = filename
    return metadata


@router.post("/upload", response_model=IngestResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    service: ServiceDep,
    file: Annotated[UploadFile, File(description="A text-like file (txt/markdown/csv).")],
    document_id: Annotated[str | None, Form(description="Optional document id.")] = None,
    metadata: Annotated[
        str | None, Form(description="Optional JSON object of metadata.")
    ] = None,
) -> IngestResponse:
    """Validate, decode and ingest an uploaded text-like file.

    The body is read in **bounded chunks** (``read_bounded``) so an oversized
    upload is rejected with 413 as soon as the limit is exceeded, without buffering
    the whole file in memory. The upload policy (size + MIME allowlist) is enforced
    before any embedding, so a rejected file never reaches Qdrant. Oversize → 413,
    disallowed/missing type → 415, empty/undecodable → 422.
    """
    data = await read_bounded(file, max_bytes=service.settings.upload_max_bytes)
    text = extract_text(
        data=data, content_type=file.content_type, settings=service.settings
    )
    result = await service.ingest(
        text=text,
        document_id=document_id,
        metadata=_build_metadata(metadata, filename=file.filename),
    )
    return IngestResponse(
        document_id=result.document_id,
        chunks=result.chunks,
        point_ids=result.point_ids,
    )


@router.post("/url", response_model=IngestResponse, status_code=status.HTTP_201_CREATED)
async def ingest_url(
    payload: UrlIngestRequest,
    service: ServiceDep,
    fetch_client: FetchClientDep,
) -> IngestResponse:
    """Fetch a public documentation URL, extract its text and ingest it.

    The URL is treated as untrusted: :func:`app.services.url_fetch.fetch_text`
    applies the SSRF guard (scheme allowlist, per-address validation for every
    resolved IPv4/IPv6 address, manually re-validated redirects) and a streaming
    size cap **before** any text reaches the ingestion service, so a rejected URL
    writes nothing to Qdrant. The connection is pinned to the validated address
    (original hostname kept as ``Host``/SNI) so DNS cannot be rebound between
    validation and connect. Invalid/disallowed URL → 400, oversize → 413,
    unsupported content type → 415, empty/undecodable → 422, upstream failure or
    timeout → 502. The extracted text flows through the same `IngestionService`.
    """
    document = await fetch_text(
        payload.url, settings=service.settings, client=fetch_client
    )
    metadata = dict(payload.metadata)
    metadata.setdefault("source_url", payload.url)
    result = await service.ingest(
        text=document.text,
        document_id=payload.document_id,
        metadata=metadata,
    )
    return IngestResponse(
        document_id=result.document_id,
        chunks=result.chunks,
        point_ids=result.point_ids,
    )


class GitHubIngestRequest(BaseModel):
    """Ingest a public GitHub repository's source/documentation files."""

    repository_url: NonEmptyText = Field(
        description=(
            "Public GitHub repository URL (https://github.com/<owner>/<repo>, "
            "optionally /tree/<ref>[/subpath]) or the '<owner>/<repo>' shorthand."
        )
    )
    document_id: str | None = Field(
        default=None,
        description=(
            "Optional prefix for each file's document id; a deterministic "
            "'github:<owner>/<repo>' prefix (commit-free, latest-state) is used "
            "when omitted."
        ),
    )
    ref: str | None = Field(
        default=None,
        description="Optional branch, tag or commit SHA (overrides any ref in the URL).",
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Metadata copied onto every stored chunk."
    )


class GitHubFileResult(BaseModel):
    """One repository file's ingestion outcome (path plus id/chunks or reason)."""

    path: str
    document_id: str | None = None
    chunks: int = 0
    reason: str | None = None


class GitHubIngestResponse(BaseModel):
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
    documents: list[GitHubFileResult]
    skipped: list[GitHubFileResult]
    failed: list[GitHubFileResult]


def _file_document_id(prefix: str, repo_slug: str, path: str) -> str:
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


def _github_metadata(repo: RepoRef, listing_ref: str, commit_sha: str, path: str) -> dict[str, Any]:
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


@router.post(
    "/github", response_model=GitHubIngestResponse, status_code=status.HTTP_201_CREATED
)
async def ingest_github_repository(
    payload: GitHubIngestRequest,
    service: ServiceDep,
    fetch_client: FetchClientDep,
) -> GitHubIngestResponse:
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
    ``<prefix>:<owner>/<repo>:<path>`` (``<prefix>`` = ``document_id`` else
    ``github``). The commit SHA is stored in metadata, **not** in the id, so a
    newer commit's version of a file replaces the previous one instead of
    accumulating a second, stale copy (latest-state identity), while different
    repositories and different paths can never collide. Replacement is
    failure-safe: the previously stored chunks are removed only after the new
    content is written, so a failed embed/store leaves the earlier document
    intact. After a **complete** listing, files the commit removed or renamed away
    are pruned so their earlier chunks do not linger as stale search results; a
    capped (``limit_reached``) listing is never used for pruning. Per-file fetch
    failures are reported in ``skipped``/``failed`` with a reason rather than
    being silently dropped, so partial failures are explicit. Invalid reference →
    400, repo/ref not found → 404, rate limit → 503, upstream failure, a
    disallowed host or a truncated (too-large) file tree → 502, oversize
    individual file → 413 (per-file, skipped).
    """
    settings = service.settings
    repo = resolve_ref(parse_repository(payload.repository_url), payload.ref)
    listing = await list_repository_files(
        repo, settings=settings, client=fetch_client
    )

    base = (payload.document_id or "").strip()
    prefix = base or "github"

    documents: list[GitHubFileResult] = []
    skipped: list[GitHubFileResult] = []
    failed: list[GitHubFileResult] = []
    total_chunks = 0
    total_bytes = 0

    for candidate in listing.candidates:
        document_id = _file_document_id(prefix, repo.slug, candidate.path)
        if total_bytes >= settings.github_max_total_bytes:
            skipped.append(
                GitHubFileResult(path=candidate.path, reason="total size limit reached")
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
            skipped.append(GitHubFileResult(path=candidate.path, reason=str(exc)))
            continue
        except GitHubError as exc:
            failed.append(GitHubFileResult(path=candidate.path, reason=str(exc)))
            continue

        size = len(text.encode("utf-8"))
        if total_bytes + size > settings.github_max_total_bytes:
            skipped.append(
                GitHubFileResult(path=candidate.path, reason="total size limit reached")
            )
            continue
        total_bytes += size

        metadata = dict(payload.metadata)
        metadata.update(_github_metadata(repo, listing.ref, listing.commit_sha, candidate.path))
        try:
            # Failure-safe replace: the deterministic id means re-ingesting the
            # same repo/file overwrites its earlier chunks, but the old content is
            # only removed after the new content is written, so a failed embed or
            # store leaves the previously ingested document intact.
            result = await service.replace_document(
                text=text, document_id=document_id, metadata=metadata
            )
        except (OllamaError, QdrantError) as exc:
            failed.append(GitHubFileResult(path=candidate.path, reason=str(exc)))
            continue

        documents.append(
            GitHubFileResult(
                path=candidate.path, document_id=result.document_id, chunks=result.chunks
            )
        )
        total_chunks += result.chunks

    # Latest-state identity: a file this commit removed or renamed away would
    # otherwise leave its earlier chunks behind as stale, duplicated results, so
    # prune the repository's documents whose path is no longer selected. Only a
    # complete listing is authoritative about which files still exist, so a capped
    # (limit_reached) listing is never used for pruning (a truncated tree already
    # failed above). Present files — including any that failed to re-ingest — keep
    # their previous version, and the repository filter keeps other repositories
    # untouched. Cleanup is best-effort: it never fails a request whose files were
    # ingested.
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

    return GitHubIngestResponse(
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
