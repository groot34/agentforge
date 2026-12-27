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


# --- failure-safe replacement (Task 013 review) -------------------------------


def _scroll_response(ids: list[str], *, next_offset: object = None) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "result": {
                "points": [{"id": point_id} for point_id in ids],
                "next_page_offset": next_offset,
            }
        },
    )


def _replacement_handler(
    *,
    existing_ids: list[str],
    deletes: list[httpx.Request],
    embed_status: int = 200,
) -> Handler:
    """A MockTransport handler for a replace: scroll, embed, upsert, delete."""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/collections/test/points/scroll":
            return _scroll_response(existing_ids)
        if path == "/api/embed":
            if embed_status != 200:
                return httpx.Response(embed_status, text="embeddings unavailable")
            return httpx.Response(200, json={"embeddings": [EMBEDDING]})
        if path == "/collections/test/points/delete":
            deletes.append(request)
            return httpx.Response(200, json={"result": {"status": "completed"}})
        assert path == "/collections/test/points"
        return httpx.Response(200, json={"result": {"status": "completed"}})

    return handler


async def test_replace_document_removes_only_superseded_chunks() -> None:
    deletes: list[httpx.Request] = []
    handler = _replacement_handler(existing_ids=["old-0", "old-1"], deletes=deletes)

    async with _service(handler) as service:
        result = await service.replace_document(text="short new text", document_id="doc-r")

    # The new content is written under the same document id and only the earlier
    # chunks are removed, so a re-ingest updates content without duplicates.
    assert result.document_id == "doc-r"
    assert result.chunks == 1
    assert len(deletes) == 1
    removed = json.loads(deletes[0].content)["points"]
    assert set(removed) == {"old-0", "old-1"}
    assert set(removed).isdisjoint(result.point_ids)


async def test_replace_document_keeps_existing_content_when_embedding_fails() -> None:
    deletes: list[httpx.Request] = []
    handler = _replacement_handler(
        existing_ids=["old-0", "old-1"], deletes=deletes, embed_status=500
    )

    async with _service(handler) as service:
        with pytest.raises(OllamaError):
            await service.replace_document(text=_LONG_TEXT, document_id="doc-keep")

    # A failed replacement must never delete the previously valid document.
    assert deletes == []


async def test_replace_document_without_existing_chunks_deletes_nothing() -> None:
    deletes: list[httpx.Request] = []
    handler = _replacement_handler(existing_ids=[], deletes=deletes)

    async with _service(handler) as service:
        await service.replace_document(text=_LONG_TEXT, document_id="doc-new")

    assert deletes == []


async def test_replace_document_follows_scroll_pagination() -> None:
    """Superseded ids beyond the first scroll page are still deleted."""
    deletes: list[httpx.Request] = []
    scroll_pages = [
        _scroll_response(["old-0"], next_offset="cursor-1"),
        _scroll_response(["old-1"]),
    ]
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/collections/test/points/scroll":
            page = scroll_pages[calls["n"]]
            calls["n"] += 1
            return page
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [EMBEDDING]})
        if request.url.path == "/collections/test/points/delete":
            deletes.append(request)
            return httpx.Response(200, json={"result": {"status": "completed"}})
        assert request.url.path == "/collections/test/points"
        return httpx.Response(200, json={"result": {"status": "completed"}})

    async with _service(handler) as service:
        await service.replace_document(text="new text", document_id="doc-page")

    assert calls["n"] == 2
    assert len(deletes) == 1
    assert set(json.loads(deletes[0].content)["points"]) == {"old-0", "old-1"}


# --- stale-document pruning (Task 013 versioning review) ----------------------


def _payload_scroll_response(points: list[dict], *, next_offset: object = None):
    return httpx.Response(
        200,
        json={"result": {"points": points, "next_page_offset": next_offset}},
    )


def _prune_handler(
    *,
    points: list[dict],
    deletes: list[httpx.Request],
    scrolls: list[httpx.Request] | None = None,
) -> Handler:
    """A MockTransport handler for a prune: scroll (with payloads) then delete."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/collections/test/points/scroll":
            if scrolls is not None:
                scrolls.append(request)
            return _payload_scroll_response(points)
        if request.url.path == "/collections/test/points/delete":
            deletes.append(request)
            return httpx.Response(200, json={"result": {"status": "completed"}})
        raise AssertionError(f"unexpected request: {request.url.path}")

    return handler


async def test_prune_stale_documents_removes_removed_and_renamed_files() -> None:
    """Files no longer present in the repository listing are pruned."""
    deletes: list[httpx.Request] = []
    scrolls: list[httpx.Request] = []
    points = [
        {"id": "p-readme", "payload": {"file_path": "README.md"}},
        {"id": "p-old", "payload": {"file_path": "src/old_name.py"}},
        {"id": "p-gone", "payload": {"file_path": "docs/deleted.md"}},
    ]
    handler = _prune_handler(points=points, deletes=deletes, scrolls=scrolls)

    async with _service(handler) as service:
        removed = await service.prune_stale_documents(
            match_key="repository_url",
            match_value="https://github.com/octocat/Hello-World",
            path_key="file_path",
            keep_paths={"README.md", "src/renamed.py"},
        )

    # ``src/old_name.py`` (renamed) and ``docs/deleted.md`` (removed) are stale;
    # the still-present ``README.md`` is left untouched.
    assert removed == 2
    assert len(deletes) == 1
    assert set(json.loads(deletes[0].content)["points"]) == {"p-old", "p-gone"}
    # The prune is scoped to the current repository only.
    assert scrolls[0].url.path == "/collections/test/points/scroll"
    assert json.loads(scrolls[0].content)["filter"] == {
        "must": [
            {"key": "repository_url", "match": {"value": "https://github.com/octocat/Hello-World"}}
        ]
    }


async def test_prune_stale_documents_is_a_noop_when_all_files_present() -> None:
    """A complete re-ingest with no removals deletes nothing."""
    deletes: list[httpx.Request] = []
    points = [
        {"id": "p-a", "payload": {"file_path": "a.py"}},
        {"id": "p-b", "payload": {"file_path": "b.py"}},
    ]
    handler = _prune_handler(points=points, deletes=deletes)

    async with _service(handler) as service:
        removed = await service.prune_stale_documents(
            match_key="repository_url",
            match_value="https://github.com/o/r",
            path_key="file_path",
            keep_paths={"a.py", "b.py"},
        )

    assert removed == 0
    assert deletes == []


async def test_prune_stale_documents_respects_scope_prefix() -> None:
    """Only paths under the ingested subpath are candidates for pruning."""
    deletes: list[httpx.Request] = []
    points = [
        {"id": "p-in", "payload": {"file_path": "src/removed.py"}},
        {"id": "p-out", "payload": {"file_path": "README.md"}},
    ]
    handler = _prune_handler(points=points, deletes=deletes)

    async with _service(handler) as service:
        removed = await service.prune_stale_documents(
            match_key="repository_url",
            match_value="https://github.com/o/r",
            path_key="file_path",
            keep_paths={"src/kept.py"},
            scope_prefix="src/",
        )

    # ``README.md`` is outside ``src/`` and must never be pruned by a scoped ingest.
    assert removed == 1
    assert len(deletes) == 1
    assert set(json.loads(deletes[0].content)["points"]) == {"p-in"}


async def test_prune_stale_documents_ignores_points_without_a_path() -> None:
    """Malformed points (missing/non-string path) are skipped, never deleted."""
    deletes: list[httpx.Request] = []
    points = [
        {"id": "p-ok", "payload": {"file_path": "gone.py"}},
        {"id": "p-nopath", "payload": {}},
        {"id": "p-badtype", "payload": {"file_path": 123}},
    ]
    handler = _prune_handler(points=points, deletes=deletes)

    async with _service(handler) as service:
        removed = await service.prune_stale_documents(
            match_key="repository_url",
            match_value="https://github.com/o/r",
            path_key="file_path",
            keep_paths=set(),
        )

    assert removed == 1
    assert set(json.loads(deletes[0].content)["points"]) == {"p-ok"}


async def test_prune_stale_documents_follows_scroll_pagination() -> None:
    """Stale points beyond the first scroll page are still pruned."""
    deletes: list[httpx.Request] = []
    scroll_pages = [
        _payload_scroll_response([{"id": "p-1", "payload": {"file_path": "gone1.py"}}], next_offset="c1"),
        _payload_scroll_response([{"id": "p-2", "payload": {"file_path": "gone2.py"}}]),
    ]
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/collections/test/points/scroll":
            page = scroll_pages[calls["n"]]
            calls["n"] += 1
            return page
        if request.url.path == "/collections/test/points/delete":
            deletes.append(request)
            return httpx.Response(200, json={"result": {"status": "completed"}})
        raise AssertionError(f"unexpected request: {request.url.path}")

    async with _service(handler) as service:
        removed = await service.prune_stale_documents(
            match_key="repository_url",
            match_value="https://github.com/o/r",
            path_key="file_path",
            keep_paths=set(),
        )

    assert calls["n"] == 2
    assert removed == 2
    assert set(json.loads(deletes[0].content)["points"]) == {"p-1", "p-2"}
