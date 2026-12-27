"""RAG question-answering endpoint (Task 010).

Thin HTTP layer over :class:`app.services.rag.RagService`. Retrieval and
generation both live in the services; this handler validates input, delegates,
and shapes the response. Ollama/Qdrant failures become 503 via the
application-level handlers in ``app.main``; invalid input is a 422.
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, StringConstraints

from app.clients import get_http_client, get_qdrant_client
from app.services.rag import RagService, build_rag_service
from app.services.retrieval import build_retrieval_service
from app.services.vector_store import build_vector_store

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/chat", tags=["chat"])

# Strips surrounding whitespace and rejects an empty result, so a
# whitespace-only question is a 422 rather than being sent to the model.
NonEmptyQuestion = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


async def get_rag_service(request: Request) -> RagService:
    """FastAPI dependency assembling the RAG service from shared clients."""
    qdrant = await get_qdrant_client(request)
    http_client = await get_http_client(request)
    store = build_vector_store(qdrant=qdrant, http_client=http_client)
    retrieval = build_retrieval_service(vector_store=store)
    return build_rag_service(retrieval=retrieval, http_client=http_client)


ServiceDep = Annotated[RagService, Depends(get_rag_service)]


class AskRequest(BaseModel):
    """Ask a question against the ingested knowledge base."""

    question: NonEmptyQuestion = Field(description="Natural-language question.")
    top_k: int | None = Field(
        default=None, ge=1, le=20, description="Chunks to retrieve (default from settings)."
    )
    document_id: str | None = Field(
        default=None, description="Restrict retrieval to one document id."
    )


class SourceModel(BaseModel):
    """A citation for one supporting chunk."""

    document_id: str | None
    chunk_index: int | None
    score: float
    point_id: str | int
    metadata: dict[str, Any]


class AskResponse(BaseModel):
    answer: str
    sources: list[SourceModel]
    model: str


@router.post("/ask", response_model=AskResponse)
async def ask(payload: AskRequest, service: ServiceDep) -> AskResponse:
    """Answer ``question`` from retrieved context; returns the answer and sources."""
    result = await service.answer(
        payload.question, top_k=payload.top_k, document_id=payload.document_id
    )
    return AskResponse(
        answer=result.answer,
        sources=[
            SourceModel(
                document_id=s.document_id,
                chunk_index=s.chunk_index,
                score=s.score,
                point_id=s.point_id,
                metadata=s.metadata,
            )
            for s in result.sources
        ],
        model=result.model,
    )
