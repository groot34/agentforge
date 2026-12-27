"""Application configuration via environment variables / .env file."""

from functools import lru_cache
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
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

    # Infrastructure connections. Qdrant is used from Phase 2 (Task 008) and has
    # a documented local default. Values (which may carry credentials) come from
    # the environment, never source.
    #
    # PostgreSQL is the durable metadata store (Task 019). It stays **optional**:
    # the API is fully functional without it in the current phase (ingestion is
    # not yet wired to write metadata), so when ``database_url`` is unset no
    # engine is created and readiness does not probe Postgres. When it *is* set
    # the DSN must use SQLAlchemy's async PostgreSQL dialect
    # (``postgresql+asyncpg://``).
    database_url: str | None = None
    # Bound on opening a database connection so an unreachable Postgres fails
    # fast instead of stalling startup or a request.
    db_connect_timeout_seconds: float = Field(default=5.0, gt=0)
    # Redis backs the ARQ background job queue (Phase 2, Task 015). It runs in
    # Docker (infra/docker-compose.yml) bound to the IPv4 loopback (127.0.0.1),
    # which is why the default uses ``127.0.0.1`` and not ``localhost``: on
    # Windows ``localhost`` resolves to ``::1`` first and the IPv6-only connect
    # hangs. The URL may carry a password, so it is never logged or echoed.
    redis_url: str = "redis://127.0.0.1:6379/0"
    qdrant_url: str = "http://localhost:6333"
    # Collection that stores embedded text chunks. Sized from ollama_embed_dim so
    # a width mismatch between the model and the collection cannot occur silently.
    qdrant_collection: str = "agentforge_chunks"
    qdrant_timeout_seconds: float = Field(default=10.0, gt=0)

    # Text chunking (Task 009). Documents are packed on word boundaries into
    # chunks of at most ``chunk_size`` characters, with ``chunk_overlap``
    # characters of trailing context carried into the next chunk.
    chunk_size: int = Field(default=800, gt=0)
    chunk_overlap: int = Field(default=100, ge=0)

    @model_validator(mode="after")
    def _validate_chunking(self) -> "Settings":
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("chunk_overlap must be smaller than chunk_size")
        return self

    # Uploaded-file ingestion (Phase 2, Task 011). Uploads are validated against
    # these limits before any text is decoded: oversize bodies are rejected and
    # only text-like MIME types are accepted (binary formats such as PDF/DOCX
    # need a parser dependency and separate approval). Fail closed.
    upload_max_bytes: int = Field(default=2_000_000, gt=0)
    upload_allowed_mime: str = "text/plain,text/markdown,text/csv"

    @model_validator(mode="after")
    def _validate_upload_policy(self) -> "Settings":
        if not self.upload_allowed_mime_list:
            raise ValueError("upload_allowed_mime must list at least one MIME type")
        return self

    @property
    def upload_allowed_mime_list(self) -> frozenset[str]:
        """Normalised allowlist of accepted upload MIME types."""
        return frozenset(
            m.strip().lower() for m in self.upload_allowed_mime.split(",") if m.strip()
        )

    # URL ingestion (Phase 2, Task 012). A fetched URL is untrusted: the SSRF
    # guard resolves the host and rejects any prohibited address *before* the
    # request is made, the body is read with a streaming size cap, and only
    # text-like content types are decoded and extracted. ``fetch_max_redirects``
    # bounds the manually re-validated redirect chain. Fail closed.
    fetch_max_bytes: int = Field(default=2_000_000, gt=0)
    fetch_timeout_seconds: float = Field(default=10.0, gt=0)
    fetch_max_redirects: int = Field(default=5, ge=0, le=10)
    fetch_allowed_schemes: str = "http,https"
    fetch_allowed_mime: str = "text/plain,text/markdown,text/html,application/xhtml+xml"

    @model_validator(mode="after")
    def _validate_fetch_policy(self) -> "Settings":
        if not self.fetch_allowed_scheme_list:
            raise ValueError("fetch_allowed_schemes must list at least one scheme")
        if not self.fetch_allowed_mime_list:
            raise ValueError("fetch_allowed_mime must list at least one MIME type")
        return self

    @property
    def fetch_allowed_scheme_list(self) -> frozenset[str]:
        """Normalised allowlist of accepted URL schemes (lower-case)."""
        return frozenset(
            s.strip().lower() for s in self.fetch_allowed_schemes.split(",") if s.strip()
        )

    @property
    def fetch_allowed_mime_list(self) -> frozenset[str]:
        """Normalised allowlist of accepted fetched content types."""
        return frozenset(
            m.strip().lower() for m in self.fetch_allowed_mime.split(",") if m.strip()
        )

    # GitHub repository ingestion (Phase 2, Task 013). A repository URL is
    # untrusted: only ``github.com`` URLs are accepted, only the configured GitHub
    # hosts (REST API + raw content) are ever contacted, and every contacted
    # address is validated public by reusing the Task 012 SSRF guard. The file
    # allowlist, excluded directories and the file-count / per-file / total-size
    # caps bound how much of a repository is read. ``github_token`` is optional
    # (public repositories work without one) and held as a secret so it cannot be
    # logged or echoed; it is only ever sent as an HTTP header, never persisted.
    github_token: SecretStr | None = None
    github_api_base: str = "https://api.github.com"
    github_raw_base: str = "https://raw.githubusercontent.com"
    github_timeout_seconds: float = Field(default=15.0, gt=0)
    # Cap on a single GitHub REST API response (e.g. the recursive file tree),
    # read with the same streaming size guard as URL fetches. The tree of a very
    # large repository can be several megabytes, so this is larger than a file.
    github_api_max_bytes: int = Field(default=5_000_000, gt=0)
    github_max_files: int = Field(default=200, gt=0)
    github_max_file_bytes: int = Field(default=256_000, gt=0)
    github_max_total_bytes: int = Field(default=5_000_000, gt=0)
    github_allowed_extensions: str = (
        "py,js,ts,tsx,jsx,go,rs,java,cpp,h,md,mdx,json,yaml,yml,toml,sql,sh,html,css"
    )
    github_excluded_dirs: str = (
        ".git,node_modules,vendor,dist,build,target,out,bin,obj,__pycache__,"
        ".venv,venv,.mypy_cache,.pytest_cache,.ruff_cache,.next,.nuxt,.cache"
    )

    @model_validator(mode="after")
    def _validate_github_policy(self) -> "Settings":
        if not self.github_allowed_extension_set:
            raise ValueError("github_allowed_extensions must list at least one extension")
        return self

    @property
    def github_allowed_extension_set(self) -> frozenset[str]:
        """Normalised allowlist of accepted file extensions (no leading dot)."""
        return frozenset(
            e.strip().lstrip(".").lower()
            for e in self.github_allowed_extensions.split(",")
            if e.strip()
        )

    @property
    def github_excluded_dir_set(self) -> frozenset[str]:
        """Normalised set of directory names excluded from repository ingestion."""
        return frozenset(
            d.strip() for d in self.github_excluded_dirs.split(",") if d.strip()
        )

    # Retrieval-Augmented Generation (Task 010). `rag_top_k` chunk neighbours are
    # retrieved per question and the chat model answers at `rag_temperature`.
    rag_top_k: int = Field(default=4, ge=1, le=20)
    rag_temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    # Relevance floor (Task 018). Retrieved chunks whose cosine similarity is
    # below this value are discarded before they can ground an answer, so a
    # question with no genuinely relevant context falls through to the honest
    # "insufficient context" reply instead of being answered from weak matches.
    # The default is deliberately conservative (a noise floor, not an
    # aggressive cut) because `nomic-embed-text` similarity depends on the
    # corpus; `0.0` disables the floor entirely (returns every retrieved chunk).
    rag_min_score: float = Field(default=0.3, ge=0.0, le=1.0)

    # Background ingestion jobs (Phase 2, Task 015). Async ingestion is queued on
    # Redis and executed by an ARQ worker. The queue name isolates AgentForge
    # jobs; the timeout bounds a single job; the result retention bounds how long
    # a finished job is queryable; concurrency stays small because embedding is
    # CPU/GPU bound on the dev machine; retries are bounded with a linear backoff.
    job_queue_name: str = "agentforge:jobs"
    job_timeout_seconds: int = Field(default=300, gt=0)
    job_result_retention_seconds: int = Field(default=3600, ge=0)
    job_max_concurrency: int = Field(default=2, ge=1, le=10)
    job_max_tries: int = Field(default=3, ge=1, le=10)
    job_retry_defer_seconds: float = Field(default=5.0, gt=0)
    # Bound on establishing the Redis connection so an unreachable Redis fails
    # fast instead of stalling startup or a request.
    redis_connect_timeout_seconds: float = Field(default=2.0, gt=0)

    @model_validator(mode="after")
    def _validate_redis(self) -> "Settings":
        scheme = urlsplit(self.redis_url).scheme.lower()
        if scheme not in {"redis", "rediss"}:
            raise ValueError("redis_url must be a redis:// or rediss:// URL")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
