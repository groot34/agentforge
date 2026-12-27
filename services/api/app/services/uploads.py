"""Uploaded-file validation and text extraction (Phase 2, Task 011).

The upload endpoint accepts a text-like file, validates it against the configured
policy and decodes it to text, then hands the text to the existing
:class:`app.services.ingestion.IngestionService`. Nothing is executed, rendered or
fetched here: the module only *reads*, *validates* and *decodes* bytes.

Reading is **bounded**: :func:`read_bounded` pulls the upload in fixed-size chunks
and aborts with a 413 as soon as the configured limit is exceeded, so an oversized
body is never fully buffered in memory. Validation then **fails closed** — a
missing or disallowed content type, an empty body or undecodable bytes are all
rejected before any embedding or storage happens, so a rejected upload leaves no
partial document behind.
"""

from __future__ import annotations

import logging
from typing import Protocol

from app.config import Settings

logger = logging.getLogger(__name__)

# Size of each read from the upload stream. The whole body is never buffered: at
# most ``max_bytes`` (+ one chunk, discarded on rejection) is ever held in memory.
UPLOAD_CHUNK_SIZE = 64 * 1024


class UploadError(Exception):
    """Raised when an uploaded file fails policy validation.

    Carries the HTTP status the API should return (413 oversize, 415 unsupported
    media type, 422 empty/undecodable) so this module stays HTTP-agnostic while
    the route still returns a precise 4xx.
    """

    def __init__(self, message: str, *, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


class AsyncByteReader(Protocol):
    """The slice of an upload's interface this module needs: an async ``read``.

    Matches Starlette's ``UploadFile.read(size)`` without importing FastAPI, so
    the reader stays HTTP-agnostic and trivially fakeable in tests.
    """

    async def read(self, size: int = -1) -> bytes: ...


async def read_bounded(
    reader: AsyncByteReader,
    *,
    max_bytes: int,
    chunk_size: int = UPLOAD_CHUNK_SIZE,
) -> bytes:
    """Read an upload in bounded chunks, rejecting as soon as it exceeds ``max_bytes``.

    The body is consumed incrementally and the running total is checked against
    the limit *before* each chunk is kept, so a very large (or maliciously large)
    upload raises ``UploadError`` (413) without ever being fully read into memory.

    Args:
        reader: An async byte reader (e.g. Starlette's ``UploadFile``).
        max_bytes: The maximum number of bytes that may be accepted.
        chunk_size: Read granularity; must be positive.

    Returns:
        The uploaded bytes (at most ``max_bytes`` long).

    Raises:
        UploadError: if the stream yields more than ``max_bytes`` bytes (413).
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    buffer = bytearray()
    while True:
        chunk = await reader.read(chunk_size)
        if not chunk:
            break
        if len(buffer) + len(chunk) > max_bytes:
            raise UploadError(
                f"file is too large: exceeds the {max_bytes}-byte limit",
                status_code=413,
            )
        buffer.extend(chunk)
    return bytes(buffer)


def normalize_mime(content_type: str | None) -> str:
    """Return the bare lowercase MIME type, dropping any parameters.

    ``"text/plain; charset=utf-8"`` -> ``"text/plain"``; a missing value -> ``""``.
    """
    if not content_type:
        return ""
    return content_type.split(";", 1)[0].strip().lower()


def extract_text(
    *,
    data: bytes,
    content_type: str | None,
    settings: Settings,
) -> str:
    """Validate an uploaded body and decode it to UTF-8 text (fail closed).

    Args:
        data: The raw uploaded bytes (already read into memory).
        content_type: The declared content type (parameters such as ``charset``
            are ignored for the allowlist check).
        settings: Provides the size limit and the MIME allowlist.

    Returns:
        The decoded, non-empty document text.

    Raises:
        UploadError: if the body is oversize (413), its MIME type is missing or
            not allowed (415), or its body is empty or not valid UTF-8 (422).
    """
    if len(data) > settings.upload_max_bytes:
        raise UploadError(
            f"file is too large: {len(data)} bytes exceeds the "
            f"{settings.upload_max_bytes}-byte limit",
            status_code=413,
        )

    mime = normalize_mime(content_type)
    allowed = settings.upload_allowed_mime_list
    if mime not in allowed:
        raise UploadError(
            f"unsupported content type {mime or '(missing)'}; "
            f"allowed: {', '.join(sorted(allowed))}",
            status_code=415,
        )

    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise UploadError(f"file is not valid UTF-8 text: {exc}", status_code=422) from exc

    if not text.strip():
        raise UploadError("uploaded file is empty", status_code=422)

    return text
