"""Deterministic, dependency-free text chunking (Task 009).

Splits a document into chunks of at most ``chunk_size`` characters, packing
whole words so a chunk never cuts a word in half, and carrying ``chunk_overlap``
characters of trailing context from one chunk into the start of the next so
semantic context is not lost at a boundary.

The splitter is intentionally simple and pure: same input -> same output, and
the chunk order always matches the order of the words in the source document.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def chunk_text(text: str, *, chunk_size: int, overlap: int) -> list[str]:
    """Split ``text`` into overlapping word-aligned chunks.

    Args:
        text: The document text. Whitespace-only input yields no chunks.
        chunk_size: Maximum number of characters per chunk. Must be > 0.
        overlap: Characters of trailing context repeated at the start of the
            next chunk. Must satisfy ``0 <= overlap < chunk_size``.

    Returns:
        The chunks in source order. A document that fits in one chunk is
        returned as a single-element list; empty or whitespace-only text
        returns ``[]``.

    Raises:
        ValueError: if ``chunk_size <= 0`` or ``overlap`` is outside
            ``[0, chunk_size)``.
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than 0")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap must satisfy 0 <= overlap < chunk_size")

    normalized = text.strip()
    if not normalized:
        return []
    if len(normalized) <= chunk_size:
        return [normalized]

    words = normalized.split()
    chunks: list[str] = []
    start = 0
    total = len(words)

    while start < total:
        end = _chunk_end(words, start, chunk_size)
        chunks.append(" ".join(words[start:end]))
        if end >= total:
            break
        start = _overlap_start(words, start, end, overlap)

    return chunks


def _chunk_end(words: list[str], start: int, chunk_size: int) -> int:
    """Return the exclusive end index of the longest chunk from ``start``.

    Always includes at least one word (a single word longer than
    ``chunk_size`` is emitted on its own rather than split).
    """
    end = start
    length = 0
    total = len(words)
    while end < total:
        added = len(words[end]) + (1 if end > start else 0)
        if end > start and length + added > chunk_size:
            break
        length += added
        end += 1
    return end


def _overlap_start(words: list[str], start: int, end: int, overlap: int) -> int:
    """Return the next start index, repeating the largest tail fitting ``overlap``.

    Scans forward for the smallest index ``s`` in ``(start, end)`` whose trailing
    words fit within ``overlap`` characters (the longest repeatable tail). When no
    tail fits, the next chunk starts cleanly at ``end``. Returning ``s > start``
    guarantees forward progress.
    """
    if overlap <= 0:
        return end
    for candidate in range(start + 1, end):
        if len(" ".join(words[candidate:end])) <= overlap:
            return candidate
    return end
