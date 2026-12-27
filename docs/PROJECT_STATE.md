# Project State — AgentForge

Single source of truth for the current repository state. Update after every task.
**Last updated:** 2026-12-27 (Task 008A — live verification).

> Legend: **Implemented** = code exists · **Tested** = executed and observed passing ·
> **Unverified** = code exists but has not produced a real result yet. Never assume a piece of
> functionality works just because code exists.

---

## 1. Current phase

**Phase 2 — Ingestion, just started.** Phases 0 (audit/planning) and 1 (foundation) are complete.
Task 008 landed the first Phase 2 dependency: an asynchronous Qdrant vector-storage layer with a thin
API surface (embed-upsert, semantic search, metadata retrieval, delete). The ingestion pipeline itself
(fetchers, chunking, background jobs) has **not** started.

Tasks 006 (GitHub baseline & repository preparation), 007 (initial commit & push) and 010 (push the
documentation commit) are complete; the foundation and handover commits are **pushed** to
`origin/main` (see §11).

The project runs two parallel **engineering tracks** — AI application engineering (the phases below)
and AI model engineering (PyTorch/Transformers, LoRA/QLoRA, evaluation, quantisation in free
Colab/Kaggle notebooks). See `README.md`, `docs/ROADMAP.md` and `docs/DECISIONS.md`.

## 2. Implemented features

| Area | Feature | Status |
|---|---|---|
| Backend | FastAPI app factory with CORS + logging | Implemented, Tested |
| Backend | Pydantic `Settings` (env/.env driven) | Implemented, Tested |
| Backend | App-scoped `httpx.AsyncClient` via FastAPI lifespan | Implemented, Tested |
| Backend | Ollama chat (`/api/chat`) + embeddings (`/api/embed`) service | Implemented, **Verified live** against the approved models (chat + 768-dim embedding) |
| Backend | Ollama input/response validation, embedding-dimension contract | Implemented, Tested (unit mocked + live) |
| Backend | `GET /health` (liveness) | Implemented, Tested |
| Backend | `GET /health/ready` (readiness; Ollama only) | Implemented, Tested |
| Backend | Qdrant REST client (`app/services/qdrant.py`) with lifecycle wiring | Implemented, **Verified live** (Task 008A unit + live round-trip) |
| Backend | Vector store service (`app/services/vector_store.py`): embed + store/search | Implemented, **Verified live** (Task 008A) |
| Backend | Vector API (`/vector/*`): upsert, search, retrieve, delete | Implemented, **Verified live** via real HTTP (Task 008A) |
| Frontend | Next.js landing page + backend status indicator | Implemented, Tested (lint + typecheck) |
| Infra | Qdrant + PostgreSQL 16 + Redis 7 via Docker Compose | Implemented, running (healthy) |
| Infra | Qdrant 768-dim cosine collection (create/insert/search) | Verified live (Task 005 REST; Task 008A through the app) |
| Infra | Collection bootstrap on startup (768 dims, Cosine, idempotent) | Implemented; **Verified live** (Task 008A created `agentforge_chunks` 768/Cosine); best-effort when Qdrant is down |

## 3. Directory structure (actual)

```
AgentForge/
├── AGENTS.md                     # coding-agent + contributor contract
├── README.md
├── .gitignore
├── .env.example
├── apps/
│   └── web/                      # Next.js 16.5.1 (App Router), React 19, TS, Tailwind v4
│       ├── app/                  # layout.tsx, page.tsx, globals.css
│       ├── components/backend-status.tsx
│       ├── next.config.ts, tsconfig.json, eslint.config.mjs, package.json, package-lock.json
│       ├── AGENTS.md             # auto-generated Next.js note
│       └── .env.local            # gitignored
├── services/
│   └── api/                      # FastAPI (Python 3.12)
│       ├── app/
│       │   ├── main.py           # app factory + lifespan (HTTP + Qdrant clients, collection bootstrap)
│       │   ├── config.py         # pydantic-settings
│       │   ├── clients.py        # shared httpx client + Qdrant client factories & dependencies
│       │   ├── routers/health.py # /health, /health/ready
│       │   ├── routers/vector.py # /vector/* (upsert, search, retrieve, delete)
│       │   └── services/
│       │       ├── ollama.py       # generate_response(), generate_embedding()
│       │       ├── qdrant.py       # QdrantClient (thin async REST client)
│       │       └── vector_store.py # VectorStore (embed + store/search)
│       ├── tests/                # health, ollama (unit + live), qdrant (unit + live), vector (store + api)
│       ├── pyproject.toml
│       └── .env.example
├── infra/
│   ├── docker-compose.yml        # qdrant + postgres + redis
│   └── .env                      # local overrides (gitignored)
└── docs/                         # architecture, roadmap, tech stack, phase reports, handover docs
```

## 4. Technology versions (installed / pinned)

| Component | Version |
|---|---|
| Python | 3.12.2 (`requires-python >=3.12,<3.13`) |
| FastAPI | `>=0.115,<1.0` |
| Pydantic / pydantic-settings | `>=2.7,<3.0` / `>=2.3,<3.0` |
| httpx / uvicorn | `>=0.27,<1.0` / `>=0.30,<1.0` (uvicorn[standard]) |
| Node.js / npm | 24.12.0 / 10.8.0 |
| Next.js / React | 16.5.1 / 19.3.1 |
| TypeScript / Tailwind CSS | 5.x / 4.3.3 |
| ESLint / eslint-config-next | ^10 / 16.5.1 |
| Docker / Compose | 29.5.3 / v5.1.4 |
| Qdrant / PostgreSQL / Redis (images) | `qdrant/qdrant:v1.13.6` / `postgres:16-alpine` / `redis:7-alpine` |
| Ollama | 0.34.4 (native Windows) |

No new Python dependency was added for Task 008: Qdrant is reached over its REST API through the
existing `httpx` client (see `docs/DECISIONS.md`).

## 5. Model installation status

| Model | Role | Installed? |
|---|---|---|
| `qwen2.5:3b-instruct` | Approved chat model | **Yes** — 1.9 GB |
| `nomic-embed-text:latest` | Approved embedding model | **Yes** — 274 MB (768-dim, verified) |
| `qwen3:14b` (~9.3 GB) | **Not approved**, must not be used | Yes (kept; not removed) |

Both approved models are installed and were exercised end to end in Task 005: chat returned text
(`"pong"`) and embeddings returned exactly **768** finite floats. See §7.

## 6. Infrastructure status

Docker Compose (`infra/docker-compose.yml`), all bound to `127.0.0.1`:

| Service | Host port | Observed |
|---|---|---|
| `agentforge-postgres` | **15432** → 5432 | healthy (confirmed Task 008A) |
| `agentforge-qdrant` | 6333 (HTTP), 6334 (gRPC) | healthy — `/readyz` → `all shards are ready` (Task 008A) |
| `agentforge-redis` | 6379 | healthy (confirmed Task 008A) |

Ollama listens on `127.0.0.1:11434` (native, not containerised) — version `0.34.4`, confirmed reachable
in Task 008A. The FastAPI API (`:8000`) and Next.js web (`:3000`) are **not** started by the
infrastructure — run them manually. (Note: host port 8000 was occupied by an unrelated local container
at Task 008A, so the API was bound to `127.0.0.1:8010` for the live HTTP checks.)

## 7. Verified test results

### Live run — Task 008A, 2026-12-27 (all services up)

`services/api`, command `.\.venv\Scripts\python.exe -m pytest -q -rs`:

```
43 passed in 37.36s
```

- **43 passed, 0 skipped.** All four live tests ran and passed: the 3 live Ollama tests
  (`test_ollama.py`) and the live Qdrant round-trip (`test_qdrant_live.py`).
- `ruff check app tests` → **All checks passed!** Frontend `npm run lint` / `npx tsc --noEmit` unchanged
  by this task (backend-only change).

Live manual verification (Task 008A, via the running API): `POST /vector/points` → 201 with point ids;
`POST /vector/search` returned the semantically closest chunk first (cat `0.681` > space `0.412`);
`GET /vector/points/{id}` returned the metadata payload; `DELETE` returned `{"deleted":1}` and a
subsequent `GET` returned **404**; `/health` → 200 and `/health/ready` → 200. After cleanup
`agentforge_chunks` held **0** points and the test collection `agentforge_itest` was **absent**.

### Earlier run — Task 008 implementation, services down

`39 passed, 4 skipped` (the 4 live tests skipped because Docker/Qdrant and Ollama were not running). The
39 unit/API tests run with no service and are backed by `httpx.MockTransport`.

Unit tests (Task 008) assert, via a mocked transport: collection create + idempotency, upsert body/params,
search parsing, retrieve, delete, dimension-mismatch `ValueError`, invalid `limit` `ValueError`,
HTTP-error→`QdrantError`, transport-error→`QdrantError`, `is_ready`; plus the embed→store→search path,
`OllamaError`/`QdrantError` propagation, and the API status codes (201/200/404/422/503).

Startup resilience check (Task 008, Qdrant unreachable): the lifespan logged
`WARNING app.main Qdrant unavailable at startup; collection not ensured: Qdrant request failed: All connection attempts failed`
and still initialised the app (`STARTUP_OK`).

Historical reference (Task 005, 2026-12-14): `pytest -q` → **15 passed, 0 skipped**, with live chat
(`"pong"`) and embeddings (768 floats, L2 norm ≈ 1.0) verified manually and a hand-run 768-dim cosine
Qdrant round-trip.

## 8. Known limitations (honest)

- **No ingestion pipeline** — there are no fetchers (GitHub/URL/file), no chunker, and no ARQ/Redis job
  queue. The vector API stores whatever text a caller submits; it does not yet split documents.
- **No RAG/answer endpoint** — retrieval is exposed, but there is no prompt assembly or generation step.
- `/health/ready` checks **Ollama only**; the Qdrant readiness probe (`QdrantClient.is_ready`) exists but
  is not yet wired into `/health/ready`. Postgres/Redis checks are pending until their clients exist.
- No authentication; API binds `0.0.0.0` in the default config (dev-only).
- No Dockerfiles / application containers (planned for a later phase).
- Chat was validated with a short prompt only; long-context and streaming behaviour are untested.

## 9. Current blockers

None blocking. Task 008 (and its live verification Task 008A) is complete in the working tree but
**uncommitted** (per instructions) — a new change set awaiting review. `qwen3:14b` (~9.3 GB, not
approved) still occupies disk but was not touched.

## 10. What is implemented vs. tested vs. unverified (summary)

- **Implemented + Tested (live):** settings/config, lifespan HTTP client, health endpoints, Ollama chat
  and 768-dim embeddings, the Qdrant REST client, the vector store service, the `/vector/*` API and the
  startup collection bootstrap — all exercised against the real stack in Task 008A.
- **Verified manually (Task 005):** Qdrant 768-dim cosine create/insert/search over REST (now also
  implemented in code and re-verified end to end in Task 008A).
- **Not implemented:** ingestion/chunking, RAG Q&A, ARQ jobs, Postgres/Redis clients, agents.

## 11. Git & remote status

| Item | Value |
|---|---|
| Branch | `main` (tracks `origin/main`) |
| Foundation commit | `93113460a8e27b6427435cc1ac8cfc56b6c629e0` (`chore: initialise AgentForge project foundation`) |
| Handover commit | `81f55454613bd1c8e402f80de6cbf945f57f712c` (`docs: update AgentForge project handover and task history`) |
| Vector-store commit | `5f3e29fc4c9044174412275362d6b54a38f1a0f4` (`feat(api): add Qdrant vector storage and /vector endpoints`) |
| Remote | `origin` → `https://github.com/groot34/agentforge` (public) |
| Remote HEAD | `81f5545` — local `main` is **1 commit ahead** (`5f3e29f` not yet pushed) |

Task 008's implementation, tests and docs (including the Task 008A live-verification results and this
commit-hash update) were committed as `5f3e29f` in **Task 008C** — **not pushed** (out of scope). The
commit-hash doc update made after committing is a small **uncommitted documentation change** left in the
working tree.
