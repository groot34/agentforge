"""Direct integration with Ollama's native HTTP API.

No LangChain/LangGraph abstraction here on purpose — the Phase 1 goal is to
understand the raw LLM integration before adding framework layers.

HTTP calls reuse the shared ``httpx.AsyncClient`` created during application
startup (see ``app.clients``). When no client is supplied (tests, scripts) a
short-lived client is created and closed for that call only.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
from pydantic import BaseModel, ValidationError

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)


class OllamaError(Exception):
    """Raised when Ollama is unreachable or returns an error/invalid response."""


@dataclass
class ChatResult:
    text: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


@dataclass
class EmbeddingResult:
    vector: list[float]
    model: str


class _ChatMessage(BaseModel):
    role: str = "assistant"
    content: str = ""


class _ChatResponse(BaseModel):
    model: str | None = None
    message: _ChatMessage | None = None
    prompt_eval_count: int | None = None
    eval_count: int | None = None


class _EmbedResponse(BaseModel):
    model: str | None = None
    embeddings: list[list[float]] = []


@asynccontextmanager
async def _acquire_client(
    client: httpx.AsyncClient | None,
) -> AsyncIterator[httpx.AsyncClient]:
    """Yield a caller-supplied client, or a transient one closed after use."""
    if client is not None:
        yield client
        return
    async with httpx.AsyncClient() as transient:
        yield transient


async def generate_response(
    prompt: str,
    *,
    system: str | None = None,
    model: str | None = None,
    temperature: float = 0.7,
    settings: Settings | None = None,
    client: httpx.AsyncClient | None = None,
) -> ChatResult:
    """Send a chat completion request to Ollama ``/api/chat``.

    Raises:
        ValueError: if ``prompt`` is empty or whitespace only.
        OllamaError: on connection failure, non-2xx response, or an invalid body.
    """
    if not prompt or not prompt.strip():
        raise ValueError("prompt must be a non-empty string")

    settings = settings or get_settings()
    model = model or settings.ollama_chat_model

    messages: list[dict[str, str]] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "options": {"temperature": temperature},
    }
    url = f"{settings.ollama_host}/api/chat"

    async with _acquire_client(client) as http:
        try:
            resp = await http.post(
                url, json=payload, timeout=settings.ollama_timeout_seconds
            )
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            logger.error("Ollama chat request failed: %s", exc)
            raise OllamaError(f"Ollama request failed: {exc}") from exc

        try:
            data = _ChatResponse.model_validate(resp.json())
        except (ValueError, ValidationError) as exc:
            logger.error("Ollama chat response invalid: %s", exc)
            raise OllamaError(f"Ollama returned an invalid response: {exc}") from exc

    if data.message is None:
        raise OllamaError("Ollama chat response is missing 'message'")

    return ChatResult(
        text=data.message.content,
        model=data.model or model,
        prompt_tokens=data.prompt_eval_count,
        completion_tokens=data.eval_count,
    )


async def generate_embedding(
    text: str,
    *,
    model: str | None = None,
    settings: Settings | None = None,
    client: httpx.AsyncClient | None = None,
) -> EmbeddingResult:
    """Generate an embedding via Ollama ``/api/embed``.

    Raises:
        ValueError: if ``text`` is empty or whitespace only.
        OllamaError: on connection failure, non-2xx response, an invalid body,
            an empty vector, or a vector whose width does not match
            ``settings.ollama_embed_dim``.
    """
    if not text or not text.strip():
        raise ValueError("text must be a non-empty string")

    settings = settings or get_settings()
    model = model or settings.ollama_embed_model

    payload = {"model": model, "input": text}
    url = f"{settings.ollama_host}/api/embed"

    async with _acquire_client(client) as http:
        try:
            resp = await http.post(
                url, json=payload, timeout=settings.ollama_embed_timeout_seconds
            )
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            logger.error("Ollama embed request failed: %s", exc)
            raise OllamaError(f"Ollama request failed: {exc}") from exc

        try:
            data = _EmbedResponse.model_validate(resp.json())
        except (ValueError, ValidationError) as exc:
            logger.error("Ollama embed response invalid: %s", exc)
            raise OllamaError(f"Ollama returned an invalid response: {exc}") from exc

    if not data.embeddings or not data.embeddings[0]:
        raise OllamaError("Ollama returned an empty embedding")

    vector = data.embeddings[0]
    if len(vector) != settings.ollama_embed_dim:
        raise OllamaError(
            "embedding dimension mismatch: "
            f"expected {settings.ollama_embed_dim}, got {len(vector)} "
            f"(model={model}). Set OLLAMA_EMBED_DIM to match the model."
        )

    return EmbeddingResult(vector=vector, model=data.model or model)
