"""Tests that exercise Ollama integration against the live local server.

Tests skip automatically when Ollama is unreachable or the configured
model is not pulled, so machines without models still pass.
"""

import httpx
import pytest

from app.config import Settings
from app.services.ollama import OllamaError, generate_embedding, generate_response


def _ollama_up(settings: Settings) -> bool:
    try:
        r = httpx.get(f"{settings.ollama_host}/api/version", timeout=3.0)
        return r.status_code == 200
    except httpx.HTTPError:
        return False


def _installed_models(settings: Settings) -> set[str]:
    try:
        r = httpx.get(f"{settings.ollama_host}/api/tags", timeout=3.0)
        r.raise_for_status()
        return {m["name"] for m in r.json().get("models", [])}
    except httpx.HTTPError:
        return set()


def _model_present(settings: Settings, model: str) -> bool:
    installed = _installed_models(settings)
    base = model.split(":")[0]
    return any(name == model or name.split(":")[0] == base for name in installed)


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None)  # type: ignore[call-arg]


pytestmark = pytest.mark.skipif(
    not _ollama_up(Settings(_env_file=None)),  # type: ignore[call-arg]
    reason="Ollama not reachable",
)


async def test_generate_response_returns_text(settings: Settings) -> None:
    if not _model_present(settings, settings.ollama_chat_model):
        pytest.skip(f"model not pulled: {settings.ollama_chat_model}")
    result = await generate_response(
        "Reply with exactly: pong", settings=settings, temperature=0.0
    )
    assert result.text.strip()
    assert result.model


async def test_generate_embedding_returns_vector(settings: Settings) -> None:
    if not _model_present(settings, settings.ollama_embed_model):
        pytest.skip(f"model not pulled: {settings.ollama_embed_model}")
    result = await generate_embedding("hello world", settings=settings)
    assert isinstance(result.vector, list)
    assert len(result.vector) > 0
    assert all(isinstance(v, float) for v in result.vector)


async def test_ollama_error_on_bad_model(settings: Settings) -> None:
    with pytest.raises(OllamaError):
        await generate_response(
            "hi", model="definitely-not-a-real-model:0b", settings=settings
        )
