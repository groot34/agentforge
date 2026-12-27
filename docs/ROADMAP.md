# AgentForge Roadmap

Incremental phases. Each phase ends runnable and demoable.

## Phase 0 — Audit & planning (current)

- Environment audit, architecture, stack decisions, docs.
- **Exit criteria:** docs approved, Docker Desktop running, Ollama installed.

## Phase 1 — Foundation

- Monorepo scaffold: `apps/web` (Next.js), `services/api` (FastAPI), `infra/` compose.
- `docker-compose.yml`: Qdrant, Postgres, Redis, Ollama.
- Health endpoints, env config (`pydantic-settings`), structured logging.
- Pull `qwen2.5:3b-instruct` + `nomic-embed-text` into Ollama.
- **Learn:** Docker Compose networking, FastAPI app factory, pydantic-settings, Ollama REST API.
- **Demo:** `curl /health` green; chat completion + embedding call succeed from Python.

## Phase 2 — Ingestion pipeline

- Source model in Postgres; ingestion job endpoints (repo URL, doc URL, file upload).
- Fetchers: GitHub API (repo → file tree → raw files), URL → readable text (`trafilatura`), upload → parse.
- Chunking (recursive splitter, metadata preserved), embedding via Ollama, upsert to Qdrant.
- Background jobs via ARQ/Redis; job status polling.
- **Learn:** async Python, chunking trade-offs, vector upserts, payload filtering.
- **Demo:** ingest a small repo + a docs page; inspect chunks in Qdrant dashboard.

## Phase 3 — RAG Q&A

- Retriever: embed question → Qdrant top-k → rerank (optional cross-encoder or score threshold).
- Prompt template with citation markers; streaming generation; source attribution in response.
- Minimal Next.js UI: chat box, source list, ingestion form.
- **Learn:** RAG failure modes, context windows, prompt design, SSE streaming.
- **Demo:** ask questions about ingested content; answers cite sources.

## Phase 4 — Agentic layer (LangGraph)

- LangGraph graph: classify intent → direct answer / retrieve / multi-hop / tool use.
- Tools: `search_docs`, `get_source_metadata`, `compare_sources` (later).
- Guardrails: max steps, citation requirement, "I don't know" fallback.
- **Learn:** state graphs, tool calling, agent eval loops.
- **Demo:** agent answers questions requiring multiple sources/steps.

## Phase 5 — Evaluation & observability

- Golden Q&A dataset per source; automated eval (answer correctness via LLM-as-judge + retrieval recall@k).
- Hallucination checks: citation coverage, NLI-style entailment or claim extraction.
- Tracing: per-request spans (ingest/query/agent steps), token/cost tracking, local trace viewer or Langfuse self-hosted (free).
- **Learn:** RAG eval methodology, tracing, regression testing for AI.
- **Demo:** eval report per ingestion run; regression caught before release.

## Phase 6 — Hardening & polish

- Auth (simple JWT or better-auth), rate limiting, input validation.
- Dockerfiles for api/web; one-command `docker compose up` full stack.
- README quickstart, CI (GitHub Actions: lint + tests), CONTRIBUTING.
- Docs site or expanded docs; license (MIT/Apache-2.0).
- **Learn:** production deployment concerns, CI, security basics.
- **Demo:** clean clone → running platform.

## Track B — AI model engineering

A second, parallel track runs alongside the application phases above. It covers the model side of AI
engineering rather than the product surface:

- **PyTorch & Transformers** — tensors, autograd, tokenizers, the `Trainer` loop.
- **Dataset preparation** — collection, cleaning, tokenisation, train/val splits.
- **Training fundamentals** — loss curves, checkpointing, over/under-fitting, small-scale experiments.
- **Parameter-efficient fine-tuning** — LoRA/QLoRA on small open models.
- **Evaluation & quantisation** — held-out evaluation, quantised (e.g. GGUF) export for local inference.

**Where it runs:** portable, free notebooks on **Google Colab** and **Kaggle** (CPU, or the free GPU
tier when available). Nothing here assumes a permanent GPU or a free quota. The local GTX 1650 (4 GB)
is used only for lightweight inference/demo work, not for training.

## Explicit non-goals (for now)

- Multi-user SaaS, billing, hosted deployment, GPU clusters, non-Ollama providers beyond optional Gemini.
- Fine-tuning is **not** part of the application phases above; it lives on Track B, in free notebooks only.
