"""Unit tests for the Ollama service layer using ``httpx.MockTransport``.

These need neither a running Ollama server nor any pulled model, so they always
execute — unlike ``tests/test_ollama.py``, which skips when models are absent.
The mock transport lets us assert request paths and simulate responses/errors.
"""

from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest

from app.config import Settings
from app.services.ollama import (
    OllamaError,
    generate_embedding,
    generate_response,
)

Handler = Callable[[httpx.Request], httpx.Response]


def _settings() -> Settings:
    return Settings(_env_file=None)  # type: ignore[call-arg]


def _client(handler: Handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_generate_response_parses_text() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        return httpx.Response(
            200,
            json={
                "model": "test-chat",
                "message": {"role": "assistant", "content": "pong"},
                "prompt_eval_count": 3,
                "eval_count": 1,
            },
        )

    async with _client(handler) as c:
        result = await generate_response("hi", settings=_settings(), client=c)

    assert result.text == "pong"
    assert result.model == "test-chat"
    assert result.prompt_tokens == 3
    assert result.completion_tokens == 1


async def test_generate_response_raises_on_http_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    async with _client(handler) as c:
        with pytest.raises(OllamaError):
            await generate_response("hi", settings=_settings(), client=c)


async def test_generate_response_rejects_malformed_json() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=b"not-json", headers={"content-type": "application/json"}
        )

    async with _client(handler) as c:
        with pytest.raises(OllamaError):
            await generate_response("hi", settings=_settings(), client=c)


async def test_generate_response_rejects_missing_message() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"model": "test-chat"})

    async with _client(handler) as c:
        with pytest.raises(OllamaError):
            await generate_response("hi", settings=_settings(), client=c)


async def test_generate_response_rejects_empty_prompt() -> None:
    with pytest.raises(ValueError):
        await generate_response("   ", settings=_settings())


async def test_generate_embedding_returns_expected_dimension() -> None:
    settings = _settings()
    vector = [0.5] * settings.ollama_embed_dim

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/embed"
        return httpx.Response(200, json={"model": "test-embed", "embeddings": [vector]})

    async with _client(handler) as c:
        result = await generate_embedding("hello", settings=settings, client=c)

    assert len(result.vector) == settings.ollama_embed_dim
    assert result.model == "test-embed"


async def test_generate_embedding_rejects_wrong_dimension() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"embeddings": [[0.1, 0.2, 0.3]]})

    async with _client(handler) as c:
        with pytest.raises(OllamaError):
            await generate_embedding("hello", settings=_settings(), client=c)


async def test_generate_embedding_rejects_empty_vector() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"embeddings": []})

    async with _client(handler) as c:
        with pytest.raises(OllamaError):
            await generate_embedding("hello", settings=_settings(), client=c)


async def test_generate_embedding_rejects_empty_text() -> None:
    with pytest.raises(ValueError):
        await generate_embedding("", settings=_settings())
