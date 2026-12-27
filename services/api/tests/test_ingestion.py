"""Unit tests for the ingestion service.

A single ``httpx.MockTransport`` serves both the Ollama embedding endpoint and
the Qdrant point endpoints, so chunking -> embedding -> storage (and rollback /
document deletion) are exercised end to end without a live service.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import asynccontextmanager

import httpx
import pytest

from app.config import Settings
from app.services.ingestion import IngestionService
from app.services.ollama import OllamaError
from app.services.qdrant import QdrantClient, QdrantError
from app.services.vector_store import VectorStore

Handler = Callable[[httpx.Request], httpx.Response]
EMBEDDING = [0.5] * 768


def _settings(*, chunk_size: int = 20, overlap: int = 5) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None, chunk_size=chunk_size, chunk_overlap=overlap
    )


@asynccontextmanager
async def _service(handler: Handler, *, chunk_size: int = 20, overlap: int = 5):
    settings = _settings(chunk_size=chunk_size, overlap=overlap)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        qdrant = QdrantClient(
            base_url="http://qdrant.test",
            collection="test",
            vector_size=settings.ollama_embed_dim,
            http_client=http,
        )
        store = VectorStore(settings=settings, qdrant=qdrant, http_client=http)
        yield IngestionService(settings=settings, vector_store=store)


_LONG_TEXT = " ".join(f"token{i}" for i in range(40))


def _points(requests: list[httpx.Request]) -> list[dict]:
    return [json.loads(r.content) for r in requests]


async def test_ingest_chunks_embeds_and_stores_multi_chunk_document() -> None:
    upserts: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"model": "m", "embeddings": [EMBEDDING]})
        assert request.url.path == "/collections/test/points"
        upserts.append(request)
        return httpx.Response(200, json={"result": {"status": "completed"}})

    async with _service(handler) as service:
        result = await service.ingest(
            text=_LONG_TEXT, document_id="doc-1", metadata={"source": "unit"}
        )

    assert result.document_id == "doc-1"
    assert result.chunks > 1
    assert len(result.point_ids) == result.chunks
    assert len(upserts) == result.chunks

    for index, point in enumerate(_points(upserts)):
        payload = point["points"][0]["payload"]
        assert point["points"][0]["vector"] == EMBEDDING
        assert payload["document_id"] == "doc-1"
        assert payload["chunk_index"] == index
        assert payload["chunk_count"] == result.chunks
        assert payload["source"] == "unit"
        assert payload["text"]


async def test_ingest_generates_document_id_when_omitted() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [EMBEDDING]})
        return httpx.Response(200, json={"result": {"status": "completed"}})

    async with _service(handler) as service:
        result = await service.ingest(text=_LONG_TEXT)

    assert result.document_id
    assert result.point_ids


async def test_ingest_reserved_metadata_cannot_be_overridden() -> None:
    upserts: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [EMBEDDING]})
        upserts.append(request)
        return httpx.Response(200, json={"result": {"status": "completed"}})

    async with _service(handler) as service:
        result = await service.ingest(
            text=_LONG_TEXT,
            document_id="doc-2",
            metadata={"document_id": "hacked", "chunk_index": 99},
        )

    first_payload = _points(upserts)[0]["points"][0]["payload"]
    assert first_payload["document_id"] == "doc-2"
    assert first_payload["chunk_index"] == 0
    assert result.document_id == "doc-2"


async def test_ingest_rejects_empty_text() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("no request expected")

    async with _service(handler) as service:
        with pytest.raises(ValueError):
            await service.ingest(text="   ")


async def test_ingest_rolls_back_when_embedding_fails_midway() -> None:
    embed_calls = 0
    deletes: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal embed_calls
        if request.url.path == "/api/embed":
            embed_calls += 1
            if embed_calls == 1:
                return httpx.Response(200, json={"embeddings": [EMBEDDING]})
            return httpx.Response(200, json={"embeddings": [[0.1, 0.2]]})  # wrong dim
        if request.url.path == "/collections/test/points/delete":
            deletes.append(request)
            return httpx.Response(200, json={"result": {"status": "completed"}})
        assert request.url.path == "/collections/test/points"
        return httpx.Response(200, json={"result": {"status": "completed"}})

    async with _service(handler) as service:
        with pytest.raises(OllamaError):
            await service.ingest(text=_LONG_TEXT, document_id="doc-3")

    assert deletes, "expected a rollback delete for the chunk stored before the failure"
    assert len(json.loads(deletes[0].content)["points"]) == 1


async def test_ingest_propagates_qdrant_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [EMBEDDING]})
        return httpx.Response(500, text="qdrant boom")

    async with _service(handler) as service:
        with pytest.raises(QdrantError):
            await service.ingest(text=_LONG_TEXT, document_id="doc-4")


async def test_delete_document_counts_then_deletes_by_filter() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/collections/test/points/count":
            return httpx.Response(200, json={"result": {"count": 3}})
        assert request.url.path == "/collections/test/points/delete"
        return httpx.Response(200, json={"result": {"status": "completed"}})

    async with _service(handler) as service:
        deleted = await service.delete_document("doc-1")

    assert deleted == 3
    count_req, delete_req = seen
    expected_filter = {"must": [{"key": "document_id", "match": {"value": "doc-1"}}]}
    assert json.loads(count_req.content)["filter"] == expected_filter
    assert json.loads(delete_req.content)["filter"] == expected_filter
