# AgentForge Tech Stack

Environment audit performed 2026-12-14 on the development machine.

## Hardware audit results

| Component | Detected |
|---|---|
| OS | Windows 11 Home Single Language, build 26300 |
| Machine | ASUS TUF Gaming F15 (FX506LH) |
| CPU | Intel Core i5-10300H — 4 cores / 8 threads @ 2.5 GHz |
| RAM | 16 GB (≈15.9 GiB usable) |
| GPU | NVIDIA GeForce GTX 1650 — **4 GB VRAM**, driver 610.91 |
| GPU compute | CUDA UMD 13.3, WDDM mode |
| Disk C: | 629 GB total, **224.6 GB free** |
| Disk D: | 301 GB total, **142.3 GB free** |
| Python | 3.12.2 |
| Node.js | 24.12.0 |
| npm | 10.8.0 |
| Git | 2.41.0 |
| Docker | 29.5.3 + Compose v5.1.4 installed; daemon running (Docker Desktop, WSL2 backend) |

## Hardware limitations

- **4 GB VRAM is the binding constraint.** Only small quantized models fit fully on GPU. A 7B Q4 model (~4.7 GB) exceeds VRAM and spills to CPU/system RAM — usable but slow (expect single-digit tokens/sec on CPU).
- **16 GB RAM shared** between OS, Docker, Ollama, and browsers. Running Postgres + Qdrant + Redis + Ollama + Next.js + FastAPI simultaneously is feasible but tight; avoid running everything at once during dev.
- **No CUDA-exclusive mode (WDDM).** Fine for Ollama; just means no MIG/MPS tricks — irrelevant here.
- **Disk is fine.** ~220 GB free on C: is enough for models + images.

## Recommended models (Ollama)

| Role | Model | Size | Why |
|---|---|---|---|
| Chat / generation | `qwen2.5:3b-instruct` (Q4_K_M ≈ 1.9 GB) | ~2 GB | Strong instruction-following for size; fits comfortably in 4 GB VRAM with context headroom |
| Embeddings | `nomic-embed-text` (≈ 274 MB) | <1 GB | 768-dim, MTEB-strong for its size, designed for RAG retrieval |
| Optional upgrade | `qwen2.5:7b-instruct` Q4 | ~4.7 GB | Only if acceptable slowdowns; test before committing |

Fallback chat model: `llama3.2:3b-instruct`. Do NOT default to 7B+ models — CPU offload on this i5 will make iteration painful.

> **Current installation status (as of 2026-12-14, Task 005):** both approved models are installed
> (`qwen2.5:3b-instruct` 1.9 GB; `nomic-embed-text` 274 MB) and verified end to end — chat returns
> text, embeddings return **768** finite floats. `qwen3:14b` (~9.3 GB) is still present but remains
> **not approved** for use. See `docs/PROJECT_STATE.md` for live status.

Optional: Google Gemini free tier as a *provider option* behind an interface (`LLMProvider` protocol). Never a hard dependency.

## Language & runtime

- **Python 3.12** — already installed; use `uv` or `venv` for the FastAPI service. Pin `requires-python = ">=3.12,<3.13"`.
- **Node 24 / npm 10** — already installed. Next.js 16.5.1 + TypeScript 5.
  (The original plan said Next.js 15; scaffolding via `create-next-app@latest`
  installed 16.5.1, and the code was written against it. Do not downgrade.)

## AI framework

- **LangChain** (`langchain`, `langchain-community`, `langchain-ollama`) — model wrappers, retrievers, text splitters.
- **LangGraph** (`langgraph`) — agent state graphs (router, tool-calling loops). Pinned to versions compatible with each other; verify at install time.
- Avoid `langchain-experimental` unless a specific feature needs it.

## Data stores

- **Qdrant** (`qdrant-client` Python) — vector store, cosine distance, payload-indexed filtering by source.
- **PostgreSQL 16** — metadata (sources, documents, chunks index, jobs, eval runs). Access via `SQLAlchemy 2.x` + `asyncpg`, or `SQLModel` for less boilerplate.
- **Redis 7** — ARQ job queue + cache. `redis` Python client / `ioredis` if ever needed in Node.

## Backend

- **FastAPI** + **Uvicorn** (or `uvicorn[standard]`), `pydantic v2`.
- **httpx** for outbound fetches (GitHub API, URL ingestion), `trafilatura` or `readability`-style extraction for web pages, `tiktoken`/`langchain` splitters.
- Streaming responses via SSE (`sse-starlette`) for chat.

## Frontend

- **Next.js 16.5.1 (App Router)** + TypeScript, Tailwind CSS.
- Minimal deps: `shadcn/ui`-style components only if needed; start with plain Tailwind to keep bundle lean. `react-markdown` for answers.

## Infrastructure

- **Docker Compose** single file (`infra/docker-compose.yml`): qdrant, postgres, redis, ollama (+ optional `ollama pull` init container).
- Docker Desktop must be started before `docker compose up`. WSL2 backend recommended (default).
- Dev without Docker is possible for API only (local Python), but Qdrant/Postgres/Redis should run in containers for parity.

## Explicitly NOT recommended now

- Kubernetes, Kafka, microservices, pgvector (Qdrant chosen instead), Chroma (fine but weaker filtering story), Weaviate, Milvus, LangServe, LangSmith (paid-ish; use local tracing first), any paid embedding API.
