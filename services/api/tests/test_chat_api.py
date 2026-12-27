"""Tests for the RAG chat endpoint (Task 010).

The RAG-service dependency is replaced with an in-memory stub so routing,
validation and error mapping are exercised without a live Qdrant or Ollama.
``ASGITransport`` does not run the app lifespan, and the override replaces the
lifespan-managed service entirely.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

import httpx
from httpx import ASGITransport

from app.main import app
from app.routers.chat import get_rag_service
from app.services.qdrant import QdrantError
from app.services.rag import Citation, RagAnswer


class _StubService:
    """Minimal stand-in for :class:`RagService`."""

    def __init__(
        self,
        *,
        answer: str = "Cats are felines.",
        sources: list[Citation] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._answer = answer
        self._sources = sources if sources is not None else []
        self._error = error
        self.calls: list[dict] = []

    async def answer(self, question, *, top_k=None, document_id=None) -> RagAnswer:
        if self._error is not None:
            raise self._error
        self.calls.append({"question": question, "top_k": top_k, "document_id": document_id})
        return RagAnswer(answer=self._answer, sources=self._sources, model="stub-model")


@asynccontextmanager
async def _api_client(service: _StubService):
    app.dependency_overrides[get_rag_service] = lambda: service
    try:
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
    finally:
        app.dependency_overrides.clear()


async def test_ask_returns_answer_and_sources() -> None:
    source = Citation(
        document_id="doc-1", chunk_index=2, score=0.88, point_id="p9", metadata={"source": "unit"}
    )
    service = _StubService(sources=[source])
    async with _api_client(service) as client:
        resp = await client.post(
            "/chat/ask", json={"question": "What is a cat?", "top_k": 3, "document_id": "doc-1"}
        )

    assert resp.status_code == 200
    assert resp.json() == {
        "answer": "Cats are felines.",
        "model": "stub-model",
        "sources": [
            {
                "document_id": "doc-1",
                "chunk_index": 2,
                "score": 0.88,
                "point_id": "p9",
                "metadata": {"source": "unit"},
            }
        ],
    }
    assert service.calls == [{"question": "What is a cat?", "top_k": 3, "document_id": "doc-1"}]


async def test_ask_accepts_minimal_body() -> None:
    async with _api_client(_StubService()) as client:
        resp = await client.post("/chat/ask", json={"question": "hi"})

    assert resp.status_code == 200
    assert resp.json()["sources"] == []


async def test_ask_rejects_empty_question() -> None:
    async with _api_client(_StubService()) as client:
        resp = await client.post("/chat/ask", json={"question": ""})

    assert resp.status_code == 422


async def test_ask_rejects_whitespace_only_question() -> None:
    async with _api_client(_StubService()) as client:
        resp = await client.post("/chat/ask", json={"question": "   \n\t "})

    assert resp.status_code == 422


async def test_ask_rejects_out_of_range_top_k() -> None:
    async with _api_client(_StubService()) as client:
        too_small = await client.post("/chat/ask", json={"question": "hi", "top_k": 0})
        too_large = await client.post("/chat/ask", json={"question": "hi", "top_k": 21})

    assert too_small.status_code == 422
    assert too_large.status_code == 422


async def test_ask_backend_failure_maps_to_503() -> None:
    async with _api_client(_StubService(error=QdrantError("down"))) as client:
        resp = await client.post("/chat/ask", json={"question": "hi"})

    assert resp.status_code == 503
    assert "detail" in resp.json()
