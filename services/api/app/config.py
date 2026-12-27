"""Application configuration via environment variables / .env file."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Ollama — runs natively on Windows for GPU access, never in Docker.
    ollama_host: str = "http://localhost:11434"
    ollama_chat_model: str = "qwen2.5:3b-instruct"
    ollama_embed_model: str = "nomic-embed-text"
    ollama_timeout_seconds: float = Field(default=120.0, gt=0)
    # Embeddings are fast; fail them quickly rather than waiting a full chat budget.
    ollama_embed_timeout_seconds: float = Field(default=30.0, gt=0)
    # Vector width produced by the embedding model. nomic-embed-text emits 768.
    # Validated on every embedding response and used to size Qdrant collections.
    ollama_embed_dim: int = Field(default=768, gt=0)

    # API
    api_host: str = "0.0.0.0"
    api_port: int = Field(default=8000, ge=1, le=65535)
    api_log_level: str = "INFO"
    cors_origins: str = "http://localhost:3000"

    # Infrastructure connections. The clients land in Phase 2, so these are
    # optional for now — Phase 1 runs with no data stores configured. Values
    # (which may carry credentials) come from the environment, never source.
    database_url: str | None = None
    redis_url: str | None = None
    qdrant_url: str | None = None

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
