"""SSRF-guarded URL fetching and readable-text extraction (Phase 2, Task 012).

A user-supplied URL is untrusted input. This module is the single gate that
turns a URL into ingestable text and it **fails closed** at every step:

* **Scheme allowlist** - only ``http``/``https`` (configurable).
* **No embedded credentials** - ``http://user:pass@host`` is rejected outright.
* **Host resolution + per-address validation** - the hostname is resolved to all
  of its addresses (IPv4 and IPv6) and *every* one must be publicly routable. A
  single prohibited address rejects the whole host, so a name that resolves to a
  private/loopback/link-local/metadata address (a common SSRF bypass) is refused
  before any connection is opened. The check is address-based, never a string
  match on the hostname.
* **Manual, re-validated redirects** - automatic redirects are disabled; each
  ``3xx`` ``Location`` is re-resolved and re-validated (bounded by
  ``fetch_max_redirects``) so a redirect cannot smuggle a request to an internal
  address.
* **Connection pinned to the validated address** - the request URL handed to the
  HTTP client uses the *validated* IP (not the hostname) as its host, so the
  transport cannot perform a second, independent DNS lookup and connect to a
  different address (a DNS-rebinding TOCTOU). The original hostname is preserved
  as the ``Host`` header and, for HTTPS, as the TLS SNI hostname, so virtual
  hosting and certificate hostname verification still target the hostname.
* **Streaming size cap** - the body is read in chunks and abandoned as soon as it
  exceeds ``fetch_max_bytes``; the whole response is never buffered first.
* **Text-only** - a strict content-type allowlist plus a dependency-free HTML
  extractor that drops ``script``/``style``/markup and keeps readable text.

Everything here is async and HTTP-agnostic apart from using the ``httpx.AsyncClient``
passed in by the caller (the application's dedicated, non-keep-alive fetch client;
see :func:`app.clients.create_fetch_client`).
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from app.config import Settings
from app.services.uploads import normalize_mime

logger = logging.getLogger(__name__)

# Read granularity for the streaming size cap.
FETCH_CHUNK_SIZE = 64 * 1024

# HTTP status codes that mean "look elsewhere"; handled manually (see module doc).
REDIRECT_STATUS = frozenset({301, 302, 303, 307, 308})

# Content types treated as HTML and run through the extractor.
_HTML_TYPES = frozenset({"text/html", "application/xhtml+xml"})

# Hostnames that must never be fetched even if they somehow resolve to a public
# address (defence in depth; the address check is the primary guard).
BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata",
        "metadata.google.internal",
        "metadata.goog",
    }
)

# A resolver maps (host, port) -> list of IP address strings. Injectable so tests
# can drive DNS without touching the network.
Resolver = Callable[[str, int], Awaitable[list[str]]]

_USER_AGENT = "AgentForgeBot/0.1 (+local; SSRF-guarded)"
_ACCEPT = "text/html,application/xhtml+xml,text/plain,text/markdown;q=0.9,*/*;q=0.1"


class FetchError(Exception):
    """Raised when a URL cannot be safely fetched or yields no usable text.

    Carries the HTTP status the API should return (400 invalid/disallowed URL,
    413 oversize body, 415 unsupported media type, 422 empty/undecodable, 502
    upstream failure) so this module stays HTTP-agnostic while the route still
    returns a precise 4xx/5xx.
    """

    def __init__(self, message: str, *, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class ResolvedURL:
    """A validated URL: its parsed host/port and every resolved address."""

    url: str
    scheme: str
    host: str
    port: int
    addresses: tuple[str, ...]


@dataclass(frozen=True)
class FetchedDocument:
    """The readable text extracted from a fetched URL, plus its provenance."""

    text: str
    url: str
    content_type: str


# --- SSRF guard ---------------------------------------------------------------


def is_public_address(address: str) -> bool:
    """Return True only if ``address`` is a globally routable public IP.

    ``ipaddress.is_global`` alone is not sufficient (it reports multicast
    addresses such as ``224.0.0.1`` as global), so the prohibited categories are
    also excluded explicitly: loopback, private, link-local, reserved,
    unspecified and multicast, in both families. This covers the
    ``169.254.169.254`` cloud-metadata address and IPv4-mapped IPv6 forms such as
    ``::ffff:127.0.0.1`` (unwrapped to their IPv4 form first). Anything
    unparsable is treated as prohibited.
    """
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return False
    return ip.is_global


async def resolve_host(host: str, port: int) -> list[str]:
    """Resolve ``host`` to all of its addresses (IPv4 and IPv6).

    Raises:
        FetchError: if the name cannot be resolved (400).
    """
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise FetchError(f"could not resolve host '{host}': {exc}", status_code=400) from exc
    addresses: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and sockaddr[0] not in addresses:
            addresses.append(sockaddr[0])
    return addresses


def _parse_literal_ip(host: str) -> str | None:
    """Return the canonical form of ``host`` if it is already a literal IP."""
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return None


async def _addresses_for(host: str, port: int, resolver: Resolver) -> list[str]:
    """Return the resolved addresses, or the literal IP when the host is one."""
    literal = _parse_literal_ip(host)
    if literal is not None:
        return [literal]
    return await resolver(host, port)


async def validate_url(
    url: str, *, settings: Settings, resolver: Resolver | None = None
) -> ResolvedURL:
    """Validate a URL against the SSRF policy before any connection is opened.

    Checks (fail closed): scheme allowlist, no embedded credentials, a present
    host that is not a blocked name, successful resolution, and a publicly
    routable address **for every** resolved address.

    Args:
        url: The untrusted URL to validate.
        settings: Provides the scheme allowlist.
        resolver: Injected DNS resolver (defaults to :func:`resolve_host`).

    Returns:
        A :class:`ResolvedURL` describing the validated target.

    Raises:
        FetchError: with status 400 for any policy violation or resolution
            failure.
    """
    active_resolver = resolver or resolve_host

    parsed = urlsplit(url)
    scheme = parsed.scheme.lower()
    if scheme not in settings.fetch_allowed_scheme_list:
        raise FetchError(
            f"unsupported URL scheme {scheme or '(missing)'}; "
            f"allowed: {', '.join(sorted(settings.fetch_allowed_scheme_list))}",
            status_code=400,
        )

    if parsed.username or parsed.password:
        raise FetchError("URL must not contain embedded credentials", status_code=400)

    host = parsed.hostname
    if not host:
        raise FetchError("URL must include a host", status_code=400)
    if host.lower() in BLOCKED_HOSTNAMES or host.lower().endswith(".localhost"):
        raise FetchError(f"URL host '{host}' is not allowed", status_code=400)

    try:
        port = parsed.port
    except ValueError as exc:
        raise FetchError(f"invalid port in URL: {exc}", status_code=400) from exc
    if port is None:
        port = 443 if scheme == "https" else 80

    addresses = await _addresses_for(host, port, active_resolver)
    if not addresses:
        raise FetchError(f"could not resolve host '{host}'", status_code=400)

    for address in addresses:
        if not is_public_address(address):
            raise FetchError(
                f"URL host '{host}' resolves to a disallowed address ({address})",
                status_code=400,
            )

    return ResolvedURL(
        url=url,
        scheme=scheme,
        host=host,
        port=port,
        addresses=tuple(addresses),
    )


def _pinned_target(resolved: ResolvedURL) -> tuple[str, str, str | None]:
    """Pin a validated URL to its first validated IP for the actual connection.

    Returns ``(connect_url, host_header, sni_hostname)``:

    * ``connect_url`` replaces the hostname with the validated IP (bracketed for
      IPv6). Because the host is now an IP literal the transport performs no
      further DNS lookup, so it cannot connect to an address other than the one
      that was validated - this closes the resolver-rebinding TOCTOU window.
    * ``host_header`` keeps the original hostname (with a non-default port) so
      the server's virtual-host routing and ``Host``-based logic still see the
      intended host.
    * ``sni_hostname`` is the original hostname for HTTPS (``None`` for plain
      HTTP) so TLS SNI and certificate hostname verification target the
      hostname, not the IP. TLS is never weakened.
    """
    parsed = urlsplit(resolved.url)
    literal = resolved.addresses[0]
    default_port = 443 if resolved.scheme == "https" else 80

    netloc = f"[{literal}]" if ":" in literal else literal
    if resolved.port != default_port:
        netloc = f"{netloc}:{resolved.port}"
    connect_url = urlunsplit(
        (resolved.scheme, netloc, parsed.path, parsed.query, parsed.fragment)
    )

    host_header = resolved.host
    if resolved.port != default_port:
        host_header = f"{host_header}:{resolved.port}"

    sni_hostname = resolved.host if resolved.scheme == "https" else None
    return connect_url, host_header, sni_hostname


# --- HTML -> text extraction --------------------------------------------------


class _TextExtractor(HTMLParser):
    """Collect visible text, dropping scripting/styling and structural markup."""

    _SKIP = frozenset({"script", "style", "noscript", "template", "head", "svg"})
    _BLOCK = frozenset(
        {
            "p", "div", "br", "hr", "li", "tr", "td", "th", "ul", "ol", "table",
            "section", "article", "header", "footer", "main", "nav", "aside",
            "blockquote", "pre", "figure", "figcaption", "form",
        }
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP:
            self._skip_depth += 1
        elif tag in self._BLOCK:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP and self._skip_depth > 0:
            self._skip_depth -= 1
        elif tag in self._BLOCK:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._parts.append(data)

    @property
    def text(self) -> str:
        return "".join(self._parts)


_WHITESPACE_RE = re.compile(r"[^\S\n]+")
_BLANK_LINES_RE = re.compile(r"\n\s*\n+")


def html_to_text(html: str) -> str:
    """Extract readable text from HTML: strip scripts/styles/tags, unescape.

    Runs of horizontal whitespace collapse to single spaces and blank lines are
    removed, so the result is clean, ingestion-friendly text.
    """
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    lines = [_WHITESPACE_RE.sub(" ", line).strip() for line in parser.text.splitlines()]
    joined = "\n".join(line for line in lines if line)
    return _BLANK_LINES_RE.sub("\n", joined).strip()


def _charset_of(content_type: str | None) -> str | None:
    """Return the ``charset`` parameter of a content type, if present."""
    if not content_type:
        return None
    for part in content_type.split(";")[1:]:
        key, _, value = part.partition("=")
        if key.strip().lower() == "charset":
            return value.strip().strip('"').lower() or None
    return None


def decode_body(body: bytes, content_type: str | None) -> str:
    """Decode a response body, preferring the declared charset then UTF-8.

    Undecodable input is handled *safely*: a declared/UTF-8 decode that fails
    falls back to UTF-8 with replacement characters rather than raising, so a
    mislabelled page cannot turn a request into a 500.
    """
    charset = _charset_of(content_type)
    for encoding in (charset, "utf-8"):
        if encoding:
            try:
                return body.decode(encoding)
            except (LookupError, UnicodeDecodeError):
                continue
    return body.decode("utf-8", errors="replace")


# --- Fetch + size-limited streaming ------------------------------------------


async def _read_limited(
    response: httpx.Response,
    *,
    max_bytes: int,
    chunk_size: int = FETCH_CHUNK_SIZE,
) -> bytes:
    """Read a streaming response, rejecting as soon as it exceeds ``max_bytes``.

    The body is consumed in chunks and the running total is checked against the
    limit, so an oversized response raises ``FetchError`` (413) without ever
    being fully buffered in memory.
    """
    buffer = bytearray()
    async for chunk in response.aiter_bytes(chunk_size):
        if len(buffer) + len(chunk) > max_bytes:
            raise FetchError(
                f"response body exceeds the {max_bytes}-byte limit",
                status_code=413,
            )
        buffer.extend(chunk)
    return bytes(buffer)


async def _extract(
    response: httpx.Response, *, settings: Settings, url: str
) -> FetchedDocument:
    """Validate the content type, read (bounded), decode and extract text.

    ``url`` is the (validated, hostname-based) URL of this hop — reported on the
    result rather than the IP-pinned URL actually requested — so provenance
    stays the user-facing URL.
    """
    content_type = normalize_mime(response.headers.get("content-type"))
    if content_type not in settings.fetch_allowed_mime_list:
        raise FetchError(
            f"unsupported content type {content_type or '(missing)'}; "
            f"allowed: {', '.join(sorted(settings.fetch_allowed_mime_list))}",
            status_code=415,
        )

    body = await _read_limited(response, max_bytes=settings.fetch_max_bytes)
    if not body:
        raise FetchError("response body is empty", status_code=422)

    raw = decode_body(body, response.headers.get("content-type"))
    text = html_to_text(raw) if content_type in _HTML_TYPES else raw.strip()
    if not text:
        raise FetchError("response contained no readable text", status_code=422)

    return FetchedDocument(text=text, url=url, content_type=content_type)


async def fetch_text(
    url: str,
    *,
    settings: Settings,
    client: httpx.AsyncClient,
    resolver: Resolver | None = None,
) -> FetchedDocument:
    """Fetch ``url`` behind the SSRF guard and return its readable text.

    Every hop (the original URL and each redirect target) is validated with
    :func:`validate_url` before a request is made. Automatic redirects are
    disabled and the chain is followed manually, bounded by
    ``settings.fetch_max_redirects``. The request is sent to the *validated IP*
    of each hop (see :func:`_pinned_target`) so the connection cannot be
    re-resolved to a different address, while the original hostname is kept as
    the ``Host`` header and TLS SNI.

    Args:
        url: The untrusted URL to fetch.
        settings: Fetch policy (size, timeout, redirects, scheme/MIME allowlists).
        client: The ``httpx.AsyncClient`` used for the request (the app's
            dedicated, non-keep-alive fetch client).
        resolver: Injected DNS resolver (defaults to :func:`resolve_host`).

    Returns:
        A :class:`FetchedDocument` with the extracted text and final URL.

    Raises:
        FetchError: 400 (SSRF/invalid URL), 413 (oversize), 415 (content type),
            422 (empty/undecodable) or 502 (upstream failure/timeout/redirects).
    """
    active_resolver = resolver or resolve_host
    timeout = httpx.Timeout(settings.fetch_timeout_seconds)
    headers = {"User-Agent": _USER_AGENT, "Accept": _ACCEPT}

    current = url
    for _ in range(settings.fetch_max_redirects + 1):
        resolved = await validate_url(current, settings=settings, resolver=active_resolver)
        connect_url, host_header, sni_hostname = _pinned_target(resolved)
        request_headers = {**headers, "Host": host_header}
        extensions = {"sni_hostname": sni_hostname} if sni_hostname else None
        try:
            async with client.stream(
                "GET",
                connect_url,
                follow_redirects=False,
                timeout=timeout,
                headers=request_headers,
                extensions=extensions,
            ) as response:
                if response.status_code in REDIRECT_STATUS:
                    location = response.headers.get("location")
                    if not location:
                        raise FetchError(
                            "upstream redirected without a Location header",
                            status_code=502,
                        )
                    current = urljoin(current, location)
                    continue
                if not 200 <= response.status_code < 300:
                    raise FetchError(
                        f"upstream returned HTTP {response.status_code}",
                        status_code=502,
                    )
                return await _extract(response, settings=settings, url=current)
        except httpx.HTTPError as exc:
            raise FetchError(f"failed to fetch URL: {exc}", status_code=502) from exc

    raise FetchError(
        f"too many redirects (max {settings.fetch_max_redirects})", status_code=502
    )
