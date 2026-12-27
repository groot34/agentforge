"""Unit tests for the SSRF-guarded URL fetcher (Phase 2, Task 012).

No live network or DNS is touched: HTTP is driven through ``httpx.MockTransport``
and DNS through an injected fake resolver. The tests pin the fail-closed
behaviour of both the guard (:func:`validate_url`) and the fetcher
(:func:`fetch_text`): prohibited schemes/hosts/addresses are 400, oversize bodies
413, unsupported media types 415, empty/undecodable 422 and upstream
failures/timeouts/redirect loops 502.
"""

from __future__ import annotations

import httpx
import pytest

from app.config import Settings
from app.services.url_fetch import (
    FetchError,
    decode_body,
    fetch_text,
    html_to_text,
    is_public_address,
    validate_url,
)


def _settings(**overrides) -> Settings:
    return Settings(_env_file=None, **overrides)  # type: ignore[call-arg]


def _resolver(*addresses: str):
    """A fake async resolver returning ``addresses`` for any host/port."""

    async def resolve(host: str, port: int) -> list[str]:
        return list(addresses)

    return resolve


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _html_handler(body: bytes, *, content_type: str = "text/html; charset=utf-8"):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, headers={"content-type": content_type}, content=body
        )

    return handler


# --- is_public_address --------------------------------------------------------


@pytest.mark.parametrize("address", ["8.8.8.8", "93.184.216.34", "2606:4700:4700::1111"])
def test_is_public_address_accepts_global(address: str) -> None:
    assert is_public_address(address) is True


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",       # IPv4 loopback
        "10.0.0.1",        # private
        "172.16.0.1",      # private
        "192.168.1.1",     # private
        "169.254.169.254", # link-local / cloud metadata
        "100.64.0.1",      # CGNAT (shared)
        "0.0.0.0",         # unspecified
        "224.0.0.1",       # multicast
        "::1",             # IPv6 loopback
        "fe80::1",         # IPv6 link-local
        "fc00::1",         # IPv6 private
        "::ffff:127.0.0.1",  # IPv4-mapped loopback
        "not-an-ip",
    ],
)
def test_is_public_address_rejects_prohibited(address: str) -> None:
    assert is_public_address(address) is False


# --- validate_url: scheme, credentials, host ----------------------------------


async def test_validate_url_accepts_public_http() -> None:
    resolved = await validate_url(
        "http://example.com/docs",
        settings=_settings(),
        resolver=_resolver("93.184.216.34"),
    )
    assert resolved.scheme == "http"
    assert resolved.host == "example.com"
    assert resolved.port == 80
    assert resolved.addresses == ("93.184.216.34",)


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/file",
        "file:///etc/passwd",
        "gopher://example.com/",
        "javascript:alert(1)",
        "data:text/plain,hello",
    ],
)
async def test_validate_url_rejects_non_http_scheme(url: str) -> None:
    with pytest.raises(FetchError) as excinfo:
        await validate_url(url, settings=_settings(), resolver=_resolver("8.8.8.8"))
    assert excinfo.value.status_code == 400


async def test_validate_url_rejects_embedded_credentials() -> None:
    with pytest.raises(FetchError) as excinfo:
        await validate_url(
            "http://user:pass@example.com/",
            settings=_settings(),
            resolver=_resolver("8.8.8.8"),
        )
    assert excinfo.value.status_code == 400


async def test_validate_url_rejects_missing_host() -> None:
    with pytest.raises(FetchError) as excinfo:
        await validate_url("http:///nohost", settings=_settings(), resolver=_resolver())
    assert excinfo.value.status_code == 400


async def test_validate_url_rejects_localhost_hostname() -> None:
    with pytest.raises(FetchError) as excinfo:
        await validate_url("http://localhost:8000/", settings=_settings())
    assert excinfo.value.status_code == 400


async def test_validate_url_rejects_metadata_hostname() -> None:
    with pytest.raises(FetchError) as excinfo:
        await validate_url(
            "http://metadata.google.internal/computeMetadata/v1/",
            settings=_settings(),
        )
    assert excinfo.value.status_code == 400


# --- validate_url: address checks (no string matching) ------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",              # IPv4 loopback literal
        "http://10.0.0.5/",               # private literal
        "http://192.168.1.10/",           # private literal
        "http://169.254.169.254/latest/", # cloud metadata literal
        "http://[::1]/",                  # IPv6 loopback literal
        "http://[fe80::1]/",              # IPv6 link-local literal
    ],
)
async def test_validate_url_rejects_prohibited_literal_addresses(url: str) -> None:
    with pytest.raises(FetchError) as excinfo:
        await validate_url(url, settings=_settings())
    assert excinfo.value.status_code == 400


async def test_validate_url_rejects_hostname_resolving_to_private() -> None:
    with pytest.raises(FetchError) as excinfo:
        await validate_url(
            "http://internal.example.com/",
            settings=_settings(),
            resolver=_resolver("10.1.2.3"),
        )
    assert excinfo.value.status_code == 400


async def test_validate_url_rejects_when_any_resolved_address_is_prohibited() -> None:
    # One public and one private address: the whole host is refused.
    with pytest.raises(FetchError) as excinfo:
        await validate_url(
            "http://mixed.example.com/",
            settings=_settings(),
            resolver=_resolver("93.184.216.34", "127.0.0.1"),
        )
    assert excinfo.value.status_code == 400


async def test_validate_url_rejects_unresolvable_host() -> None:
    with pytest.raises(FetchError) as excinfo:
        await validate_url(
            "http://nope.example.com/", settings=_settings(), resolver=_resolver()
        )
    assert excinfo.value.status_code == 400


# --- HTML extraction ----------------------------------------------------------


def test_html_to_text_drops_scripts_and_styles() -> None:
    html = (
        "<html><head><style>body{color:red}</style>"
        "<script>alert('x')</script></head>"
        "<body><h1>Title</h1><p>Hello &amp; welcome.</p>"
        "<p>Second&nbsp;line.</p><!-- comment --></body></html>"
    )
    text = html_to_text(html)
    assert "Title" in text
    assert "Hello & welcome." in text
    assert "Second line." in text
    assert "alert" not in text
    assert "color:red" not in text
    assert "<" not in text


def test_html_to_text_collapses_whitespace() -> None:
    text = html_to_text("<div>  a\n\n\n   b </div>")
    assert text == "a\nb"


def test_html_to_text_returns_empty_for_markup_only() -> None:
    assert html_to_text("<script>only()</script><style>x{}</style>") == ""


# --- decode_body --------------------------------------------------------------


def test_decode_body_uses_utf8() -> None:
    assert decode_body("caf\u00e9".encode(), "text/plain") == "caf\u00e9"


def test_decode_body_handles_invalid_encoding_safely() -> None:
    # Declared UTF-8 but actually Latin-1: must not raise.
    text = decode_body(b"caf\xe9", "text/html; charset=utf-8")
    assert "caf" in text


def test_decode_body_honours_declared_charset() -> None:
    assert decode_body(b"caf\xe9", "text/plain; charset=latin-1") == "caf\u00e9"


# --- fetch_text: happy paths --------------------------------------------------


async def test_fetch_text_extracts_html() -> None:
    handler = _html_handler(
        b"<html><body><h1>Docs</h1><script>evil()</script>"
        b"<p>Real <b>content</b> here.</p></body></html>"
    )
    async with _client(handler) as client:
        doc = await fetch_text(
            "http://example.com/page",
            settings=_settings(),
            client=client,
            resolver=_resolver("93.184.216.34"),
        )
    assert "Docs" in doc.text
    assert "Real content here." in doc.text
    assert "evil" not in doc.text
    assert doc.content_type == "text/html"


async def test_fetch_text_passes_through_plain_text() -> None:
    handler = _html_handler(b"just plain text", content_type="text/plain")
    async with _client(handler) as client:
        doc = await fetch_text(
            "http://example.com/a.txt",
            settings=_settings(),
            client=client,
            resolver=_resolver("8.8.8.8"),
        )
    assert doc.text == "just plain text"
    assert doc.content_type == "text/plain"


# --- fetch_text: content-type and body rejections -----------------------------


async def test_fetch_text_rejects_unsupported_content_type() -> None:
    handler = _html_handler(b"%PDF-1.7", content_type="application/pdf")
    async with _client(handler) as client:
        with pytest.raises(FetchError) as excinfo:
            await fetch_text(
                "http://example.com/file.pdf",
                settings=_settings(),
                client=client,
                resolver=_resolver("8.8.8.8"),
            )
    assert excinfo.value.status_code == 415


async def test_fetch_text_rejects_missing_content_type() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"body without a type")

    async with _client(handler) as client:
        with pytest.raises(FetchError) as excinfo:
            await fetch_text(
                "http://example.com/",
                settings=_settings(),
                client=client,
                resolver=_resolver("8.8.8.8"),
            )
    assert excinfo.value.status_code == 415


async def test_fetch_text_rejects_empty_body() -> None:
    handler = _html_handler(b"", content_type="text/plain")
    async with _client(handler) as client:
        with pytest.raises(FetchError) as excinfo:
            await fetch_text(
                "http://example.com/empty",
                settings=_settings(),
                client=client,
                resolver=_resolver("8.8.8.8"),
            )
    assert excinfo.value.status_code == 422


async def test_fetch_text_rejects_markup_only_body() -> None:
    handler = _html_handler(b"<html><body>   </body></html>")
    async with _client(handler) as client:
        with pytest.raises(FetchError) as excinfo:
            await fetch_text(
                "http://example.com/blank",
                settings=_settings(),
                client=client,
                resolver=_resolver("8.8.8.8"),
            )
    assert excinfo.value.status_code == 422


async def test_fetch_text_rejects_oversize_body() -> None:
    handler = _html_handler(b"x" * 5000, content_type="text/plain")
    async with _client(handler) as client:
        with pytest.raises(FetchError) as excinfo:
            await fetch_text(
                "http://example.com/big",
                settings=_settings(fetch_max_bytes=100),
                client=client,
                resolver=_resolver("8.8.8.8"),
            )
    assert excinfo.value.status_code == 413


# --- fetch_text: SSRF enforcement before/around the request -------------------


async def test_fetch_text_rejects_private_literal_without_requesting() -> None:
    called = False

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        nonlocal called
        called = True
        return httpx.Response(200, content=b"should not happen")

    async with _client(handler) as client:
        with pytest.raises(FetchError) as excinfo:
            await fetch_text(
                "http://169.254.169.254/latest/meta-data/",
                settings=_settings(),
                client=client,
            )
    assert excinfo.value.status_code == 400
    assert called is False


async def test_fetch_text_rejects_host_resolving_to_private_without_requesting() -> None:
    called = False

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        nonlocal called
        called = True
        return httpx.Response(200, content=b"nope")

    async with _client(handler) as client:
        with pytest.raises(FetchError) as excinfo:
            await fetch_text(
                "http://rebind.example.com/",
                settings=_settings(),
                client=client,
                resolver=_resolver("127.0.0.1"),
            )
    assert excinfo.value.status_code == 400
    assert called is False


# --- fetch_text: redirects ----------------------------------------------------


async def test_fetch_text_follows_redirect_to_allowed_target() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": "/final"})
        return httpx.Response(
            200, headers={"content-type": "text/plain"}, content=b"arrived"
        )

    async with _client(handler) as client:
        doc = await fetch_text(
            "http://example.com/start",
            settings=_settings(),
            client=client,
            resolver=_resolver("8.8.8.8"),
        )
    assert doc.text == "arrived"
    assert doc.url.endswith("/final")


async def test_fetch_text_rejects_redirect_to_prohibited_address() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://10.0.0.1/secret"})

    async with _client(handler) as client:
        with pytest.raises(FetchError) as excinfo:
            await fetch_text(
                "http://example.com/redir",
                settings=_settings(),
                client=client,
                resolver=_resolver("8.8.8.8"),
            )
    assert excinfo.value.status_code == 400


async def test_fetch_text_rejects_redirect_to_metadata() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            302, headers={"location": "http://169.254.169.254/latest/meta-data/"}
        )

    async with _client(handler) as client:
        with pytest.raises(FetchError) as excinfo:
            await fetch_text(
                "http://example.com/redir",
                settings=_settings(),
                client=client,
                resolver=_resolver("8.8.8.8"),
            )
    assert excinfo.value.status_code == 400


async def test_fetch_text_rejects_too_many_redirects() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "/loop"})

    async with _client(handler) as client:
        with pytest.raises(FetchError) as excinfo:
            await fetch_text(
                "http://example.com/loop",
                settings=_settings(fetch_max_redirects=2),
                client=client,
                resolver=_resolver("8.8.8.8"),
            )
    assert excinfo.value.status_code == 502


async def test_fetch_text_rejects_redirect_without_location() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302)

    async with _client(handler) as client:
        with pytest.raises(FetchError) as excinfo:
            await fetch_text(
                "http://example.com/redir",
                settings=_settings(),
                client=client,
                resolver=_resolver("8.8.8.8"),
            )
    assert excinfo.value.status_code == 502


# --- fetch_text: upstream failures -------------------------------------------


async def test_fetch_text_maps_http_error_status_to_502() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404, headers={"content-type": "text/plain"}, content=b"nope"
        )

    async with _client(handler) as client:
        with pytest.raises(FetchError) as excinfo:
            await fetch_text(
                "http://example.com/missing",
                settings=_settings(),
                client=client,
                resolver=_resolver("8.8.8.8"),
            )
    assert excinfo.value.status_code == 502


async def test_fetch_text_maps_connect_error_to_502() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    async with _client(handler) as client:
        with pytest.raises(FetchError) as excinfo:
            await fetch_text(
                "http://example.com/",
                settings=_settings(),
                client=client,
                resolver=_resolver("8.8.8.8"),
            )
    assert excinfo.value.status_code == 502


async def test_fetch_text_maps_timeout_to_502() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    async with _client(handler) as client:
        with pytest.raises(FetchError) as excinfo:
            await fetch_text(
                "http://example.com/slow",
                settings=_settings(),
                client=client,
                resolver=_resolver("8.8.8.8"),
            )
    assert excinfo.value.status_code == 502


# --- fetch_text: connection pinning (DNS-rebinding hardening) -----------------


async def test_fetch_text_pins_request_to_the_validated_address() -> None:
    """A host that resolves public first and private later must connect only to
    the validated public address.

    The resolver returns a public address on the validation lookup and loopback
    on any later lookup. Because the request is pinned to the validated IP there
    is no connect-time re-resolution, so the rebound private address is never
    reached.
    """
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, request.headers["host"]))
        return httpx.Response(
            200, headers={"content-type": "text/plain"}, content=b"hello"
        )

    calls: list[tuple[str, int]] = []

    async def rebinding_resolver(host: str, port: int) -> list[str]:
        calls.append((host, port))
        return ["93.184.216.34"] if len(calls) == 1 else ["127.0.0.1"]

    async with _client(handler) as client:
        doc = await fetch_text(
            "http://docs.example.com/guide",
            settings=_settings(),
            client=client,
            resolver=rebinding_resolver,
        )

    assert doc.text == "hello"
    # Exactly one DNS lookup (at validation): no second connect-time resolution.
    assert calls == [("docs.example.com", 80)]
    # The request went to the validated public IP, carrying the hostname as Host.
    assert seen == [("93.184.216.34", "docs.example.com")]


async def test_fetch_text_keeps_hostname_and_port_in_host_header() -> None:
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, request.headers["host"]))
        return httpx.Response(
            200, headers={"content-type": "text/plain"}, content=b"ok"
        )

    async with _client(handler) as client:
        await fetch_text(
            "http://docs.example.com:8080/guide",
            settings=_settings(),
            client=client,
            resolver=_resolver("93.184.216.34"),
        )

    assert seen == [("93.184.216.34", "docs.example.com:8080")]


async def test_fetch_text_sets_sni_hostname_for_https() -> None:
    seen: list[tuple[str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, request.extensions.get("sni_hostname")))
        return httpx.Response(
            200, headers={"content-type": "text/plain"}, content=b"ok"
        )

    async with _client(handler) as client:
        await fetch_text(
            "https://docs.example.com/guide",
            settings=_settings(),
            client=client,
            resolver=_resolver("93.184.216.34"),
        )

    assert seen == [("93.184.216.34", "docs.example.com")]


async def test_fetch_text_pins_ipv6_address() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        return httpx.Response(
            200, headers={"content-type": "text/plain"}, content=b"ok"
        )

    async with _client(handler) as client:
        await fetch_text(
            "http://docs.example.com/guide",
            settings=_settings(),
            client=client,
            resolver=_resolver("2606:4700:4700::1111"),
        )

    assert seen == ["2606:4700:4700::1111"]
