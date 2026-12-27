"""Unit tests for the text chunker (pure, no services required)."""

from __future__ import annotations

from itertools import pairwise

import pytest

from app.services.chunking import chunk_text


def test_empty_or_whitespace_text_yields_no_chunks() -> None:
    assert chunk_text("", chunk_size=100, overlap=10) == []
    assert chunk_text("   \n\t  ", chunk_size=100, overlap=10) == []


def test_short_text_is_a_single_chunk() -> None:
    assert chunk_text("hello world", chunk_size=100, overlap=10) == ["hello world"]


def test_surrounding_whitespace_is_stripped() -> None:
    assert chunk_text("  hi there  ", chunk_size=100, overlap=0) == ["hi there"]


def test_text_exactly_at_limit_is_a_single_chunk() -> None:
    text = "a" * 20
    assert chunk_text(text, chunk_size=20, overlap=5) == [text]


def test_chunks_respect_max_size_and_source_order() -> None:
    text = " ".join(f"word{i}" for i in range(200))
    chunks = chunk_text(text, chunk_size=50, overlap=10)

    assert len(chunks) > 1
    assert all(len(chunk) <= 50 for chunk in chunks)
    # Order is stable: the first word opens the first chunk, the last closes the last.
    assert chunks[0].split()[0] == "word0"
    assert chunks[-1].split()[-1] == "word199"
    # No word is ever split across a boundary.
    vocab = set(text.split())
    for chunk in chunks:
        assert set(chunk.split()) <= vocab


def test_consecutive_chunks_overlap_when_requested() -> None:
    text = " ".join(f"word{i}" for i in range(200))
    chunks = chunk_text(text, chunk_size=50, overlap=10)
    for previous, following in pairwise(chunks):
        assert set(previous.split()) & set(following.split())


def test_zero_overlap_produces_disjoint_chunks() -> None:
    text = " ".join(f"word{i}" for i in range(200))
    chunks = chunk_text(text, chunk_size=50, overlap=0)
    assert len(chunks) > 1
    for previous, following in pairwise(chunks):
        assert set(previous.split()).isdisjoint(following.split())


def test_word_longer_than_chunk_size_is_not_split() -> None:
    long_word = "x" * 80
    chunks = chunk_text(f"short {long_word} tail", chunk_size=20, overlap=5)
    assert long_word in " ".join(chunks)


def test_rejects_non_positive_chunk_size() -> None:
    with pytest.raises(ValueError):
        chunk_text("hi", chunk_size=0, overlap=0)


def test_rejects_overlap_not_smaller_than_chunk_size() -> None:
    with pytest.raises(ValueError):
        chunk_text("hi", chunk_size=10, overlap=10)
    with pytest.raises(ValueError):
        chunk_text("hi", chunk_size=10, overlap=11)
    with pytest.raises(ValueError):
        chunk_text("hi", chunk_size=10, overlap=-1)
