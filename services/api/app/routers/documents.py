"""Document ingestion endpoints (Phase 2, Task 009).

Thin HTTP layer over :class:`app.services.ingestion.IngestionService`. As with
the vector router, all logic lives in the service; these handlers validate
input, delegate and shape the response. Ollama/Qdrant failures become 503 via
the application-level handlers in ``app.main``; invalid input is a 422.
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field, StringConstraints

from app.clients import get_http_client, get_qdrant_client
from app.services.ingestion import IngestionService, build_ingestion_service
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
