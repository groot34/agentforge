"""Unit tests for uploaded-file validation and text extraction (Task 011).

Pure function tests — no live service is involved. ``read_bounded`` consumes the
upload in bounded chunks and ``extract_text`` is the single gate that enforces the
upload policy (size + MIME allowlist) and decodes the body, so these tests pin
their fail-closed behaviour: oversize -> 413, disallowed/missing content type ->
415, empty/undecodable -> 422. ``read_bounded`` also proves the body is not fully
buffered: an oversized stream is abandoned after roughly ``max_bytes`` + one chunk.
"""

from __future__ import annotations

import pytest

from app.config import Settings
from app.services.uploads import (
    UploadError,
    extract_text,
    normalize_mime,
    read_bounded,
)


def _settings(**overrides) -> Settings:
    return Settings(_env_file=None, **overrides)  # type: ignore[call-arg]


class _FakeReader:
    """In-memory async byte reader that records how much it was asked for."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pos = 0
        self.bytes_read = 0

    async def read(self, size: int = -1) -> bytes:
        if size < 0:
            chunk = self._data[self._pos :]
        else:
            chunk = self._data[self._pos : self._pos + size]
        self._pos += len(chunk)
        self.bytes_read += len(chunk)
        return chunk


def test_normalize_mime_strips_parameters_and_lowercases() -> None:
    assert normalize_mime("text/Plain; charset=utf-8") == "text/plain"
    assert normalize_mime("  TEXT/MARKDOWN  ") == "text/markdown"


def test_normalize_mime_handles_missing_value() -> None:
    assert normalize_mime(None) == ""
    assert normalize_mime("") == ""


def test_extract_text_decodes_valid_utf8() -> None:
    text = extract_text(
        data=b"hello world",
        content_type="text/plain; charset=utf-8",
        settings=_settings(),
    )
    assert text == "hello world"


def test_extract_text_accepts_configured_types() -> None:
    settings = _settings(upload_allowed_mime="text/markdown,text/csv")
    assert extract_text(data=b"a,b", content_type="text/csv", settings=settings) == "a,b"


def test_extract_text_rejects_oversize_file() -> None:
    settings = _settings(upload_max_bytes=10)
    with pytest.raises(UploadError) as excinfo:
        extract_text(data=b"x" * 11, content_type="text/plain", settings=settings)
    assert excinfo.value.status_code == 413


def test_extract_text_rejects_disallowed_mime() -> None:
    with pytest.raises(UploadError) as excinfo:
        extract_text(
            data=b"%PDF-1.7", content_type="application/pdf", settings=_settings()
        )
    assert excinfo.value.status_code == 415


def test_extract_text_rejects_missing_mime() -> None:
    with pytest.raises(UploadError) as excinfo:
        extract_text(data=b"hello", content_type=None, settings=_settings())
    assert excinfo.value.status_code == 415


def test_extract_text_rejects_empty_body() -> None:
    with pytest.raises(UploadError) as excinfo:
        extract_text(data=b"   \n\t ", content_type="text/plain", settings=_settings())
    assert excinfo.value.status_code == 422


def test_extract_text_rejects_undecodable_bytes() -> None:
    with pytest.raises(UploadError) as excinfo:
        extract_text(
            data=b"\xff\xfe\x00", content_type="text/plain", settings=_settings()
        )
    assert excinfo.value.status_code == 422


# --- read_bounded: bounded, streaming size enforcement (Task 011 review) ------


async def test_read_bounded_returns_body_at_limit() -> None:
    reader = _FakeReader(b"x" * 10)
    assert await read_bounded(reader, max_bytes=10) == b"x" * 10


async def test_read_bounded_rejects_body_over_limit() -> None:
    with pytest.raises(UploadError) as excinfo:
        await read_bounded(_FakeReader(b"x" * 11), max_bytes=10)
    assert excinfo.value.status_code == 413


async def test_read_bounded_handles_empty_body() -> None:
    assert await read_bounded(_FakeReader(b""), max_bytes=10) == b""


async def test_read_bounded_does_not_buffer_whole_oversized_stream() -> None:
    # 1 MB stream, 100-byte limit, 16-byte chunks: the reader must be abandoned
    # almost immediately (<= limit + one chunk), never draining the whole stream.
    reader = _FakeReader(b"x" * 1_000_000)
    with pytest.raises(UploadError):
        await read_bounded(reader, max_bytes=100, chunk_size=16)
    assert reader.bytes_read <= 100 + 16


async def test_read_bounded_rejects_non_positive_chunk_size() -> None:
    with pytest.raises(ValueError):
        await read_bounded(_FakeReader(b"x"), max_bytes=10, chunk_size=0)
