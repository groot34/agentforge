"""Vector storage endpoints (Phase 2, Task 008).

Thin HTTP layer over :class:`app.services.vector_store.VectorStore`. All storage
logic lives in the service; these handlers only validate input, delegate, and
shape the response. Errors from Ollama/Qdrant are converted to 503 by the
application-level handlers in ``app.main``; invalid input is rejected by
Pydantic as 422.
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.clients import get_http_client, get_qdrant_client
from app.services.vector_store import VectorStore, build_vector_store

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/vector", tags=["vector"])


async def get_vector_store(request: Request) -> VectorStore:
    """FastAPI dependency assembling the vector store from shared clients."""
    qdrant = await get_qdrant_client(request)
    http_client = await get_http_client(request)
    return build_vector_store(qdrant=qdrant, http_client=http_client)


StoreDep = Annotated[VectorStore, Depends(get_vector_store)]


class UpsertRequest(BaseModel):
    """Store one text chunk with optional metadata."""

    text: str = Field(min_length=1, description="Text to embed and store.")
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Arbitrary payload stored alongside the vector."
    )
    point_id: str | None = Field(
        default=None, description="Optional explicit point id (UUID generated if omitted)."
    )


class UpsertResponse(BaseModel):
    point_id: str


class SearchRequest(BaseModel):
    """Semantic search over stored chunks."""

    query: str = Field(min_length=1, description="Query text to embed and search with.")
    limit: int = Field(default=5, ge=1, le=100, description="Maximum number of hits.")


class SearchHit(BaseModel):
    id: str | int
    score: float
    payload: dict[str, Any]


class SearchResponse(BaseModel):
    hits: list[SearchHit]


class RetrieveResponse(BaseModel):
    id: str | int
    payload: dict[str, Any]


class DeleteResponse(BaseModel):
    deleted: int


@router.post("/points", response_model=UpsertResponse, status_code=status.HTTP_201_CREATED)
async def upsert_point(payload: UpsertRequest, store: StoreDep) -> UpsertResponse:
    """Embed and store a text chunk; returns the point id."""
    point_id = await store.upsert_text(
        payload.text, metadata=payload.metadata, point_id=payload.point_id
    )
    return UpsertResponse(point_id=point_id)


@router.post("/search", response_model=SearchResponse)
async def search_points(payload: SearchRequest, store: StoreDep) -> SearchResponse:
    """Return the stored chunks most similar to the query text."""
    hits = await store.search(payload.query, limit=payload.limit)
    return SearchResponse(
        hits=[SearchHit(id=h.id, score=h.score, payload=h.payload) for h in hits]
    )


@router.get("/points/{point_id}", response_model=RetrieveResponse)
async def get_point(point_id: str, store: StoreDep) -> RetrieveResponse:
    """Fetch a stored point's metadata by id."""
    points = await store.retrieve([point_id])
    if not points:
        raise HTTPException(status_code=404, detail=f"point not found: {point_id}")
    point = points[0]
    return RetrieveResponse(id=point["id"], payload=point.get("payload") or {})


@router.delete("/points/{point_id}", response_model=DeleteResponse)
async def delete_point(point_id: str, store: StoreDep) -> DeleteResponse:
    """Delete a stored point by id."""
    deleted = await store.delete([point_id])
    return DeleteResponse(deleted=deleted)
