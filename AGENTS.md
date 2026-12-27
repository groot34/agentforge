# AGENTS.md — AgentForge contributor & coding-agent guide

This file is the operational contract for **any** coding agent (or human) working on AgentForge.
It is agent-agnostic: it does not assume access to previous conversations, memory, or a specific tool.
Read it together with `docs/AGENT_HANDOFF.md` before making changes.

---

## 1. Project overview

AgentForge is an open-source, **local-first** AI knowledge and research platform. It ingests
GitHub repositories, documentation URLs and uploaded files, indexes their content into a local
vector store, and answers questions using Retrieval-Augmented Generation (RAG) and autonomous AI
agents. Everything runs on the developer's own machine via Ollama — no API keys, no cloud bills.

The project develops on **two parallel tracks** (see `README.md` and `docs/ROADMAP.md`): **AI
application engineering** (RAG, agents, backend, deployment — the phased roadmap) and **AI model
engineering** (PyTorch/Transformers, datasets, training fundamentals, LoRA/QLoRA fine-tuning,
evaluation, quantisation). Model-engineering work runs in **free, portable Colab/Kaggle notebooks**,
never assuming a local GPU or a permanent free quota; the local GPU is for lightweight inference only.

## 2. Architecture (current)

Modular monolith: two deployable apps plus managed infrastructure.

```
Browser (Next.js)  ──HTTP/JSON──▶  FastAPI backend  ──▶  Ollama (chat + embeddings)
                                   │                   ──▶  Qdrant      (vectors)
                                   │                   ──▶  PostgreSQL  (metadata)
                                   └───────────────────▶  Redis       (job queue, planned)
```

- **Frontend:** `apps/web` — Next.js 16.5.1 (App Router), TypeScript, Tailwind CSS v4.
- **Backend:** `services/api` — FastAPI, Pydantic Settings, httpx. One app-scoped `httpx.AsyncClient`
  created in the FastAPI **lifespan** and shared by the Ollama service and health checks.
- **Infrastructure:** `infra/docker-compose.yml` — Qdrant, PostgreSQL 16, Redis 7 (Docker).
- **Ollama** runs **natively on Windows**, never in Docker (it needs GPU access).

Clients for PostgreSQL/Qdrant/Redis do **not** exist yet — they arrive in Phase 2, and their
lifespan wiring belongs in the same place as the shared HTTP client.

## 3. Approved technology stack

Python + FastAPI · Next.js + TypeScript · Ollama · LangChain · LangGraph · Qdrant · PostgreSQL ·
Redis · ARQ · RAG evaluation · observability · Docker.

LangChain/LangGraph are **not yet introduced** — do not add them until the phase that requires them.

## 4. Hardware constraints (dev machine)

Windows 11 · Intel i5-10300H (4c/8t) · 16 GB RAM · NVIDIA GTX 1650 (**4 GB VRAM**).
The 4 GB VRAM is the binding constraint: only small quantized models (≤ ~4B params) run well.
Assume CPU offload for anything larger. Do not run everything at once — Postgres + Qdrant + Redis +
Ollama + Next.js + FastAPI together is tight on 16 GB.

## 5. Approved models (do not substitute silently)

- Chat: `qwen2.5:3b-instruct`
- Embeddings: `nomic-embed-text` (768-dim)

Only `qwen3:14b` is currently installed and it is **not approved for use**.
**Never download models without explicit approval. Never run `qwen3:14b`.**

## 6. Coding conventions

- Python: type hints on all public functions; small, focused modules; ASCII-only source.
- Keep cognitive complexity low; extract helpers instead of long functions.
- Prefer explicit, typed errors (e.g. `OllamaError`) over broad `except Exception`.
- Load settings through `app.config.Settings`; never hardcode hosts, ports, or model names.
- Frontend: TypeScript strict; keep the dependency surface minimal; plain Tailwind before extra libs.
- Match the surrounding code style; do not reformat unrelated code.

## 7. Security requirements

- **Never commit secrets.** `.env` files are gitignored; examples carry placeholders only.
- Do not print, log, echo, or place real credentials in code, docs, or reports.
- Validate all external input (uploads: size + MIME allowlist; URLs: SSRF guard before fetch).
- Treat retrieved/ingested content as untrusted data (prompt-injection awareness).
- Keep infra ports bound to `127.0.0.1`. Do not widen exposure without an explicit decision.
- Prefer fail-closed behaviour and default-deny postures.

## 8. Testing requirements

- Every change to `services/api` must keep `pytest` and `ruff` green: run
  `.\.venv\Scripts\python.exe -m pytest` and `.\.venv\Scripts\python.exe -m ruff check app tests`.
- Frontend changes must keep `npm run lint` and `npx tsc --noEmit` clean in `apps/web`.
- Unit tests must not require a live server or downloaded models (use `httpx.MockTransport`).
- Integration tests may skip, but skips must be for a real reason (server/model absent), never to hide failures.
- **Never fabricate test results.** Report exactly what ran, and mark anything you could not run as
  *unverified* — never as "passing".

## 9. Dependency rules

- **Do not add unnecessary dependencies.** Prefer the standard library and existing packages.
- Any new dependency must be justified in `docs/DECISIONS.md` and require explicit approval.
- Do not introduce paid services, paid APIs, credit-card trials, or subscriptions — the project must
  remain fully free to develop and run.

## 10. Working method

1. **Read before you write.** Inspect the existing files you intend to touch, and skim `docs/`.
2. **Preserve the architecture.** Do not restructure modules, rename public APIs, or swap technologies
   unless the approved task explicitly says so. Extend, don't rewrite.
3. **Stay in scope.** Implement exactly what the approved task in `docs/NEXT_TASK.md` asks. No drive-by fixes.
4. **Verify.** Run the tests/linters above and record the real output.
5. **Update the handover docs after every task** (see §11).

## 11. Documentation maintenance (do this after every task)

Update, as applicable:

- `docs/PROJECT_STATE.md` — phase, implemented/tested/unverified status, blockers.
- `docs/WORK_LOG.md` — append a dated entry (task id, work done, files, commands, real results, problems).
- `docs/NEXT_TASK.md` — replace with the next approved task.
- `docs/DECISIONS.md` — add an entry when an architectural decision is made.
- A task report (`docs/TASK_<id>_REPORT.md`) if the task asked for one.

Documentation must reflect the **actual** repository state — no aspirational or untested claims.

## 12. Git rules

- **Never commit or push without explicit approval from the project owner.**
- Never force-push, rewrite history, or overwrite remote changes.
- Never stage secrets or local environment files (`.env`, `.env.*`, `infra/.env`, `apps/web/.env.local`).
- When asked to commit, follow Conventional Commits and keep messages concise.

---

*Operational status, current blockers, and the approved next task live in `docs/PROJECT_STATE.md`,
`docs/NEXT_TASK.md` and `docs/AGENT_HANDOFF.md`. Keep them current.*
