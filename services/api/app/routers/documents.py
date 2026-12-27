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
from app.services.ingestion import IngestionService, build_ingestion_service
from app.services.uploads import extract_text, read_bounded
from app.services.url_fetch import fetch_text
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
