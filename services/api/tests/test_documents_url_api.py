"""API tests for ``POST /documents/url`` (Phase 2, Task 012).

The ingestion-service dependency is replaced with an in-memory stub and the HTTP
client dependency is replaced with a ``MockTransport`` client, while DNS is faked
by swapping ``app.services.url_fetch.resolve_host``. This exercises routing, the
SSRF guard, extraction, status mapping and the "no ingestion after rejection"
guarantee without any live network, DNS, Qdrant or Ollama.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

import httpx
from httpx import ASGITransport

from app.clients import get_fetch_client
from app.config import Settings
from app.main import app
from app.routers.documents import get_ingestion_service
from app.services import url_fetch
from app.services.ingestion import IngestionResult


class _StubService:
    """Minimal stand-in for :class:`IngestionService`."""

    def __init__(self, *, settings: Settings | None = None) -> None:
        self._settings = settings or Settings(_env_file=None)  # type: ignore[call-arg]
        self.ingested: list[dict] = []

    @property
    def settings(self) -> Settings:
        return self._settings

    async def ingest(
        self,
        *,
        text,
        document_id=None,
        metadata=None,
        source_type=None,
        source_uri=None,
    ) -> IngestionResult:
        self.ingested.append(
            {
                "text": text,
                "document_id": document_id,
                "metadata": metadata,
                "source_type": source_type,
                "source_uri": source_uri,
            }
        )
        return IngestionResult(
            document_id=document_id or "generated-id", chunks=1, point_ids=["p0"]
        )

    async def delete_document(self, document_id: str) -> int:  # pragma: no cover
        return 0


def _resolver(*addresses: str):
    async def resolve(host: str, port: int) -> list[str]:
        return list(addresses)

    return resolve


def _client_for(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@asynccontextmanager
async def _api_client(service: _StubService, fetch_client: httpx.AsyncClient, *, resolver=None):
    app.dependency_overrides[get_ingestion_service] = lambda: service
    app.dependency_overrides[get_fetch_client] = lambda: fetch_client
    original = url_fetch.resolve_host
    if resolver is not None:
        url_fetch.resolve_host = resolver
    try:
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
    finally:
        app.dependency_overrides.clear()
        url_fetch.resolve_host = original


def _html_handler(body: bytes, *, content_type: str = "text/html; charset=utf-8"):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": content_type}, content=body)

    return handler


# --- happy path ---------------------------------------------------------------


async def test_url_ingests_html_page_and_sets_source_url() -> None:
    service = _StubService()
    fetch = _client_for(
        _html_handler(
            b"<html><body><h1>Guide</h1><script>x()</script>"
            b"<p>Install and run AgentForge.</p></body></html>"
        )
    )
    async with _api_client(service, fetch, resolver=_resolver("93.184.216.34")) as client:
        resp = await client.post(
            "/documents/url",
            json={
                "url": "http://docs.example.com/guide",
                "document_id": "doc-url-1",
                "metadata": {"topic": "docs"},
            },
        )

    assert resp.status_code == 201
    assert resp.json() == {"document_id": "doc-url-1", "chunks": 1, "point_ids": ["p0"]}
    ingested = service.ingested[0]
    assert "Install and run AgentForge." in ingested["text"]
    assert "x()" not in ingested["text"]
    assert ingested["document_id"] == "doc-url-1"
    assert ingested["metadata"]["topic"] == "docs"
    assert ingested["metadata"]["source_url"] == "http://docs.example.com/guide"


async def test_url_ingests_plain_text() -> None:
    service = _StubService()
    fetch = _client_for(_html_handler(b"plain body", content_type="text/plain"))
    async with _api_client(service, fetch, resolver=_resolver("8.8.8.8")) as client:
        resp = await client.post("/documents/url", json={"url": "http://example.com/a.txt"})

    assert resp.status_code == 201
    assert service.ingested[0]["text"] == "plain body"


# --- rejections: no ingestion, no Qdrant writes -------------------------------


async def test_url_rejects_invalid_scheme() -> None:
    service = _StubService()
    fetch = _client_for(_html_handler(b"x", content_type="text/plain"))
    async with _api_client(service, fetch, resolver=_resolver("8.8.8.8")) as client:
        resp = await client.post("/documents/url", json={"url": "ftp://example.com/x"})

    assert resp.status_code == 400
    assert service.ingested == []


async def test_url_rejects_private_ip_without_requesting() -> None:
    service = _StubService()
    called = False

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        nonlocal called
        called = True
        return httpx.Response(200, headers={"content-type": "text/plain"}, content=b"no")

    async with _api_client(service, _client_for(handler)) as client:
        resp = await client.post("/documents/url", json={"url": "http://10.0.0.1/secret"})

    assert resp.status_code == 400
    assert service.ingested == []
    assert called is False


async def test_url_rejects_host_resolving_to_private() -> None:
    service = _StubService()
    fetch = _client_for(_html_handler(b"x", content_type="text/plain"))
    async with _api_client(
        service, fetch, resolver=_resolver("192.168.0.10")
    ) as client:
        resp = await client.post(
            "/documents/url", json={"url": "http://intranet.example.com/"}
        )

    assert resp.status_code == 400
    assert service.ingested == []


async def test_url_rejects_redirect_to_prohibited_address() -> None:
    service = _StubService()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://169.254.169.254/meta"})

    async with _api_client(service, _client_for(handler), resolver=_resolver("8.8.8.8")) as client:
        resp = await client.post(
            "/documents/url", json={"url": "http://example.com/redir"}
        )

    assert resp.status_code == 400
    assert service.ingested == []


async def test_url_rejects_oversize_response() -> None:
    service = _StubService(settings=Settings(_env_file=None, fetch_max_bytes=50))  # type: ignore[call-arg]
    fetch = _client_for(_html_handler(b"y" * 500, content_type="text/plain"))
    async with _api_client(service, fetch, resolver=_resolver("8.8.8.8")) as client:
        resp = await client.post("/documents/url", json={"url": "http://example.com/big"})

    assert resp.status_code == 413
    assert service.ingested == []


async def test_url_rejects_unsupported_content_type() -> None:
    service = _StubService()
    fetch = _client_for(_html_handler(b"%PDF-1.7", content_type="application/pdf"))
    async with _api_client(service, fetch, resolver=_resolver("8.8.8.8")) as client:
        resp = await client.post("/documents/url", json={"url": "http://example.com/f.pdf"})

    assert resp.status_code == 415
    assert service.ingested == []


async def test_url_rejects_empty_response() -> None:
    service = _StubService()
    fetch = _client_for(_html_handler(b"", content_type="text/plain"))
    async with _api_client(service, fetch, resolver=_resolver("8.8.8.8")) as client:
        resp = await client.post("/documents/url", json={"url": "http://example.com/empty"})

    assert resp.status_code == 422
    assert service.ingested == []


async def test_url_maps_fetch_failure_to_502() -> None:
    service = _StubService()

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    async with _api_client(service, _client_for(handler), resolver=_resolver("8.8.8.8")) as client:
        resp = await client.post("/documents/url", json={"url": "http://example.com/down"})

    assert resp.status_code == 502
    assert service.ingested == []


async def test_url_rejects_missing_url() -> None:
    service = _StubService()
    fetch = _client_for(_html_handler(b"x", content_type="text/plain"))
    async with _api_client(service, fetch) as client:
        resp = await client.post("/documents/url", json={"document_id": "d"})

    assert resp.status_code == 422
    assert service.ingested == []


async def test_url_rejects_whitespace_only_url() -> None:
    service = _StubService()
    fetch = _client_for(_html_handler(b"x", content_type="text/plain"))
    async with _api_client(service, fetch) as client:
        resp = await client.post("/documents/url", json={"url": "   "})

    assert resp.status_code == 422
    assert service.ingested == []


# --- DNS-rebinding pinning regression ----------------------------------------


async def test_url_connection_is_pinned_to_the_validated_address() -> None:
    """A host that resolves public first and private later must still connect to
    the validated public IP, never the rebound private one.

    The resolver returns a public address on the validation lookup and a
    loopback address on any subsequent lookup. Because the fetch connects to the
    pinned IP literal, the request must reach the public address only.
    """
    service = _StubService()
    seen_hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_hosts.append(request.url.host)
        return httpx.Response(
            200, headers={"content-type": "text/plain"}, content=b"pinned"
        )

    answers = ["93.184.216.34", "127.0.0.1"]

    async def rebinding_resolver(host: str, port: int) -> list[str]:
        return [answers.pop(0)] if answers else ["127.0.0.1"]

    async with _api_client(
        service, _client_for(handler), resolver=rebinding_resolver
    ) as client:
        resp = await client.post(
            "/documents/url", json={"url": "http://rebind.example.com/page"}
        )

    assert resp.status_code == 201
    assert service.ingested[0]["text"] == "pinned"
    assert seen_hosts == ["93.184.216.34"]
    assert "127.0.0.1" not in seen_hosts
