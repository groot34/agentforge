"""Deterministic retrieval-quality evaluation (Task 018).

A small, synthetic, fully deterministic evaluation of the RAG retrieval
pipeline. It replaces only two collaborators that would otherwise need a live
stack:

* a :class:`_FakeStore` stands in for :class:`VectorStore`/Qdrant and returns a
  **controlled** list of scored hits per known question (honouring ``limit`` and
  the ``document_id`` filter), so "similarity" is fixed input rather than a
  model call; and
* an ``httpx.MockTransport`` serves the Ollama chat endpoint, so the RAG
  generation step is exercised without a live model.

The **real** ``RetrievalService`` and ``RagService`` run on top of those fakes,
so the audit's concerns — relevance handling, ``top_k``, the ``document_id``
filter, context assembly, citation correctness and the insufficient-context
decision — are evaluated on the actual pipeline code.

The evaluation covers the six dimensions the Task 018 brief lists (relevant
retrieval, irrelevant-query rejection, multi-document retrieval, document
filtering, citation correctness, insufficient-context behaviour) and contrasts
the pre-Task-018 behaviour (``rag_min_score == 0.0``, the baseline) with the
shipped relevance floor (``rag_min_score > 0.0``).

No live service, model download or paid API is used.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest

from app.config import Settings
from app.services.qdrant import ScoredPoint
from app.services.rag import NO_CONTEXT_ANSWER, RagService
from app.services.retrieval import RetrievalService

Handler = Callable[[httpx.Request], httpx.Response]

CATS_ID = "doc-cats"
PLANETS_ID = "doc-planets"
PYTHON_ID = "doc-python"
CATS_TEXT = "Cats are small domesticated felines kept as pets."
PLANETS_TEXT = "Jupiter is the largest planet in the solar system."


def _hit(
    point_id: str,
    score: float,
    document_id: str,
    chunk_index: int,
    text: str,
    **metadata: Any,
) -> dict[str, Any]:
    """A controlled search hit: point id, similarity score and payload."""
    payload = {
        "document_id": document_id,
        "chunk_index": chunk_index,
        "text": text,
        **metadata,
    }
    return {"id": point_id, "score": score, "payload": payload}


# -- The deterministic evaluation dataset ----------------------------------
# Synthetic documents (cats, planets, python) with known questions and the
# scored hits a dense retriever would return for each. Scores are fixed so the
# evaluation is reproducible and needs no embedding model.

Q_CATS = "What are cats?"          # answer present -> relevant retrieval
Q_MIXED = "Tell me about cats and planets"  # two documents -> multi-doc
Q_UNRELATED = "How do I bake sourdough bread?"  # not in KB -> reject

_CORPUS: dict[str, list[dict[str, Any]]] = {
    Q_CATS: [
        _hit("cats-0", 0.83, CATS_ID, 0, CATS_TEXT, source="cats.txt"),
        _hit("cats-1", 0.71, CATS_ID, 1, "Domestic cats are popular companion animals."),
    ],
    Q_MIXED: [
        _hit("cats-0", 0.77, CATS_ID, 0, CATS_TEXT, source="cats.txt"),
        _hit("planets-0", 0.72, PLANETS_ID, 0, PLANETS_TEXT),
        _hit("cats-1", 0.54, CATS_ID, 1, "Domestic cats are popular companion animals."),
    ],
    Q_UNRELATED: [
        _hit("cats-0", 0.14, CATS_ID, 0, CATS_TEXT),
        _hit("planets-0", 0.09, PLANETS_ID, 0, PLANETS_TEXT),
        _hit("python-0", 0.05, PYTHON_ID, 0, "Python is a high-level programming language."),
    ],
}


class _FakeStore:
    """A stand-in vector store returning controlled hits per question."""

    def __init__(self, corpus: dict[str, list[dict[str, Any]]]) -> None:
        self._corpus = corpus
        self.calls: list[dict[str, Any]] = []

    async def search(
        self, text: str, *, limit: int = 5, document_id: str | None = None
    ) -> list[ScoredPoint]:
        self.calls.append({"text": text, "limit": limit, "document_id": document_id})
        hits = list(self._corpus.get(text, []))
        if document_id is not None:
            hits = [
                h for h in hits if (h["payload"] or {}).get("document_id") == document_id
            ]
        return [
            ScoredPoint(id=h["id"], score=h["score"], payload=h["payload"])
            for h in hits[:limit]
        ]


@dataclass
class _Stack:
    settings: Settings
    store: _FakeStore
    retrieval: RetrievalService
    rag: RagService
    chat_paths: list[str] = field(default_factory=list)


def _settings(*, top_k: int = 4, min_score: float = 0.3) -> Settings:
    return Settings(_env_file=None, rag_top_k=top_k, rag_min_score=min_score)  # type: ignore[call-arg]


@asynccontextmanager
async def _stack(*, top_k: int = 4, min_score: float = 0.3, reply: str = "Grounded answer."):
    settings = _settings(top_k=top_k, min_score=min_score)
    chat_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/chat":
            chat_paths.append(request.url.path)
            return httpx.Response(
                200,
                json={
                    "model": settings.ollama_chat_model,
                    "message": {"role": "assistant", "content": reply},
                },
            )
        return httpx.Response(404, json={"error": "unexpected path"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        store = _FakeStore(_CORPUS)
        retrieval = RetrievalService(settings=settings, vector_store=store)
        rag = RagService(settings=settings, retrieval=retrieval, http_client=http)
        yield _Stack(
            settings=settings, store=store, retrieval=retrieval, rag=rag, chat_paths=chat_paths
        )


# -- 1. Relevant document retrieval ----------------------------------------


async def test_relevant_question_retrieves_its_document() -> None:
    async with _stack() as stack:
        chunks = await stack.retrieval.retrieve(Q_CATS)

    assert [c.point_id for c in chunks] == ["cats-0", "cats-1"]
    assert {c.document_id for c in chunks} == {CATS_ID}
    assert chunks[0].score == pytest.approx(0.83)
    # The relevance floor keeps genuinely relevant hits.
    assert all(c.score >= stack.settings.rag_min_score for c in chunks)


# -- 2. Irrelevant-query rejection (baseline vs shipped floor) -------------


async def test_baseline_without_floor_admits_irrelevant_chunks() -> None:
    # Baseline (pre-Task-018): with the floor disabled, an unrelated question is
    # NOT rejected — every weak hit is returned and can ground an answer.
    async with _stack(min_score=0.0) as stack:
        chunks = await stack.retrieval.retrieve(Q_UNRELATED)
        answer = await stack.rag.answer(Q_UNRELATED)

    assert [c.point_id for c in chunks] == ["cats-0", "planets-0", "python-0"]
    assert all(c.score < 0.2 for c in chunks)  # all weak, yet all admitted
    assert answer.sources  # non-empty: the model was given noise to answer from
    assert stack.chat_paths == ["/api/chat"]  # the model WAS called


async def test_irrelevant_question_is_rejected_by_floor() -> None:
    # Shipped behaviour: the relevance floor drops every weak hit.
    async with _stack(min_score=0.3) as stack:
        chunks = await stack.retrieval.retrieve(Q_UNRELATED)
        answer = await stack.rag.answer(Q_UNRELATED)

    assert chunks == []
    assert answer.sources == []
    assert answer.answer == NO_CONTEXT_ANSWER
    assert stack.chat_paths == []  # the model was NOT called


# -- 3. Multiple-document retrieval ----------------------------------------


async def test_multi_document_question_retrieves_both_documents() -> None:
    async with _stack() as stack:
        chunks = await stack.retrieval.retrieve(Q_MIXED)

    assert {c.document_id for c in chunks} == {CATS_ID, PLANETS_ID}
    assert [c.point_id for c in chunks] == ["cats-0", "planets-0", "cats-1"]


# -- 4. Document-specific filtering ----------------------------------------


async def test_document_filter_restricts_to_one_document() -> None:
    async with _stack() as stack:
        filtered = await stack.retrieval.retrieve(Q_MIXED, document_id=CATS_ID)

    assert {c.document_id for c in filtered} == {CATS_ID}
    assert [c.point_id for c in filtered] == ["cats-0", "cats-1"]
    assert stack.store.calls[-1]["document_id"] == CATS_ID


async def test_document_filter_is_combined_with_the_floor() -> None:
    # Filtering to a document with only weak hits still yields nothing.
    async with _stack(min_score=0.3) as stack:
        filtered = await stack.retrieval.retrieve(Q_UNRELATED, document_id=CATS_ID)

    assert filtered == []


# -- 5. Citation correctness -----------------------------------------------


async def test_citations_match_the_retrieved_chunks_exactly() -> None:
    async with _stack() as stack:
        chunks = await stack.retrieval.retrieve(Q_CATS)
        answer = await stack.rag.answer(Q_CATS)

    assert len(answer.sources) == len(chunks)
    for source, chunk in zip(answer.sources, chunks, strict=True):
        assert source.point_id == chunk.point_id
        assert source.document_id == chunk.document_id
        assert source.chunk_index == chunk.chunk_index
        assert source.score == pytest.approx(chunk.score)
    # Caller metadata survives the round trip; reserved keys do not leak in.
    assert answer.sources[0].metadata == {"source": "cats.txt"}
    assert answer.sources[1].metadata == {}


# -- 6. Insufficient-context behaviour -------------------------------------


async def test_insufficient_context_answer_is_honest_and_skips_model() -> None:
    async with _stack() as stack:
        answer = await stack.rag.answer(Q_UNRELATED)

    assert answer.answer == NO_CONTEXT_ANSWER
    assert answer.sources == []
    assert stack.chat_paths == []


async def test_relevant_question_still_calls_the_model() -> None:
    # Positive control for the short-circuit test above.
    async with _stack() as stack:
        answer = await stack.rag.answer(Q_CATS)

    assert answer.answer == "Grounded answer."
    assert stack.chat_paths == ["/api/chat"]
    assert answer.sources
