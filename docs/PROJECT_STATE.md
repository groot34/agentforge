# Project State — AgentForge

Single source of truth for the current repository state. Update after every task.
**Last updated:** 2026-12-27 (Task 009B — Task 009 committed `3d9ffb7`, not pushed).

> Legend: **Implemented** = code exists · **Tested** = executed and observed passing ·
> **Unverified** = code exists but has not produced a real result yet. Never assume a piece of
> functionality works just because code exists.

---

## 1. Current phase

**Phase 2 — Ingestion, in progress.** Phases 0 (audit/planning) and 1 (foundation) are complete.
Task 008 landed the first Phase 2 dependency: an asynchronous Qdrant vector-storage layer with a thin
API surface (embed-upsert, semantic search, metadata retrieval, delete). **Task 009** added the first
real ingestion step: configurable text chunking plus a document-ingestion service (split → embed →
store, with document-level delete) exposed at `POST /documents/ingest` and
`DELETE /documents/{document_id}`. External fetchers (GitHub/URL/file) and background jobs have **not**
started yet.

Tasks 006 (GitHub baseline & repository preparation), 007 (initial commit & push) and 010 (push the
documentation commit) are complete; the foundation, handover and Qdrant commits are **pushed** to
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
| Backend | Text chunker (`app/services/chunking.py`): size + overlap, stable order, validation | Implemented, Tested (unit) |
| Backend | Document ingestion service (`app/services/ingestion.py`): chunk → embed → store, rollback | Implemented, **Verified live** (Task 009 unit + live round-trip) |
| Backend | Document API (`/documents/ingest`, `/documents/{id}`): ingest + document delete | Implemented, **Verified live** via real HTTP (Task 009) |
| Backend | Document-level delete by metadata filter (`VectorStore.delete_by_metadata`) | Implemented, **Verified live** (Task 009) |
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
│       │   ├── routers/documents.py # /documents/* (ingest, delete document)
│       │   └── services/
│       │       ├── ollama.py       # generate_response(), generate_embedding()
│       │       ├── qdrant.py       # QdrantClient (thin async REST client)
│       │       ├── vector_store.py # VectorStore (embed + store/search/delete)
│       │       ├── chunking.py     # chunk_text() (pure: size + overlap)
│       │       └── ingestion.py    # IngestionService (chunk → embed → store + rollback)
│       ├── tests/                # health, ollama, qdrant, vector, chunking, ingestion, documents (unit + live)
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
existing `httpx` client (see `docs/DECISIONS.md`). Task 009 likewise added **no dependency** — the
chunker is a pure standard-library module (`app/services/chunking.py`) and Qdrant filter-delete uses
the same REST client.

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

### Live run — Task 009, 2026-12-27 (all services up)

`services/api`, command `.\.venv\Scripts\python.exe -m pytest -q -rs`:

```
67 passed in 31.32s
```

- **67 passed, 0 skipped.** All live tests ran: the 3 live Ollama tests (`test_ollama.py`), the live
  Qdrant round-trip (`test_qdrant_live.py`) and the new live document-ingestion round-trip
  (`test_ingestion_live.py::test_document_ingestion_roundtrip`).
- The 24 new Task 009 tests pass in isolation (`test_chunking.py` 10, `test_ingestion.py` 7,
  `test_documents_api.py` 6, `test_ingestion_live.py` 1).
- `ruff check app tests` → **All checks passed!** Frontend `npm run lint` / `npx tsc --noEmit` unchanged
  by this task (backend-only change).

Live manual verification (Task 009, via the running API on `127.0.0.1:8010` — port 8000 was occupied by
an unrelated local container): `POST /documents/ingest` → `document_id=manual-doc-1 chunks=3`;
`POST /vector/search` → 3 hits, top `document_id=manual-doc-1` (`0.7070`); `GET /vector/points/{id}` →
payload `document_id=manual-doc-1 chunk_index=0 chunk_count=3 source=manual`; `DELETE
/documents/manual-doc-1` → `{"deleted":3}` and a second call → `{"deleted":0}`; a whitespace-only body →
HTTP 422. After cleanup `agentforge_chunks` held **0** points. Server stopped.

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
`agentforge_chunks` held **0** points and the test collection `agentforge_itest` was **absent**. This
run is preserved as historical reference for the Task 008 layer.

### Earlier run — Task 008 implementation, services down

`39 passed, 4 skipped` (the 4 live tests skipped because Docker/Qdrant and Ollama were not running). The
39 unit/API tests run with no service and are backed by `httpx.MockTransport`.

Unit tests assert, via a mocked transport: chunker boundaries/overlap/empty handling and validation
(Task 009); ingestion chunk→embed→store with reserved metadata, generated ids, rollback on a mid-way
embedding failure, Qdrant-failure propagation and filter-based document delete (Task 009); the document
API status codes (201/422/503) (Task 009); plus the Task 008 collection create + idempotency, upsert
body/params, search parsing, retrieve, delete, dimension-mismatch `ValueError`, invalid `limit`
`ValueError`, HTTP-error→`QdrantError`, transport-error→`QdrantError`, `is_ready`, the
embed→store→search path and the `/vector/*` status codes (201/200/404/422/503).

Startup resilience check (Task 008, Qdrant unreachable): the lifespan logged
`WARNING app.main Qdrant unavailable at startup; collection not ensured: Qdrant request failed: All connection attempts failed`
and still initialised the app (`STARTUP_OK`).

Historical reference (Task 005, 2026-12-14): `pytest -q` → **15 passed, 0 skipped**, with live chat
(`"pong"`) and embeddings (768 floats, L2 norm ≈ 1.0) verified manually and a hand-run 768-dim cosine
Qdrant round-trip.

## 8. Known limitations (honest)

- **No external fetchers** — there are no GitHub/URL/file-upload sources and no ARQ/Redis job queue. Text
  must be submitted directly to `POST /documents/ingest` (or `/vector/points`). Chunking itself now
  exists (Task 009).
- **Ingestion is synchronous and single-request** — a large document is embedded chunk-by-chunk in the
  request; there is no batching, progress reporting or retry. On failure the already-stored chunks of
  that document are rolled back best-effort (a rollback that itself fails is logged, not raised).
- **Document deletion counts first, then deletes** — Qdrant's delete reports completion, not an affected
  count, so `delete_by_metadata` counts matching points before deleting to return a truthful number.
- **No RAG/answer endpoint** — retrieval is exposed (`/vector/search`), but there is no prompt assembly
  or generation step.
- `/health/ready` checks **Ollama only**; the Qdrant readiness probe (`QdrantClient.is_ready`) exists but
  is not yet wired into `/health/ready`. Postgres/Redis checks are pending until their clients exist.
- No authentication; API binds `0.0.0.0` in the default config (dev-only).
- No Dockerfiles / application containers (planned for a later phase).
- Chat was validated with a short prompt only; long-context and streaming behaviour are untested.
- The chunker packs words (whitespace-delimited); very long single tokens are kept whole rather than
  split, so an over-long unbroken token can exceed `CHUNK_SIZE`.

## 9. Current blockers

None blocking. **Task 009** (text chunking + document ingestion, code + tests + docs) is complete,
verified live, and **committed** as `3d9ffb7` (Task 009B) — **not pushed**. `qwen3:14b` (~9.3 GB, not
approved) still occupies disk but was not touched.

## 10. What is implemented vs. tested vs. unverified (summary)

- **Implemented + Tested (live):** settings/config, lifespan HTTP client, health endpoints, Ollama chat
  and 768-dim embeddings, the Qdrant REST client, the vector store service, the `/vector/*` API, the
  startup collection bootstrap (Task 008A), and — from Task 009 — the text chunker, the document
  ingestion service (chunk → embed → store with rollback) and the `/documents/*` API (ingest + delete),
  all exercised against the real stack.
- **Verified manually (Task 005):** Qdrant 768-dim cosine create/insert/search over REST (now also
  implemented in code and re-verified end to end).
- **Not implemented:** external fetchers (GitHub/URL/file), background jobs (ARQ/Redis), RAG Q&A,
  Postgres/Redis clients, agents.

## 11. Git & remote status

| Item | Value |
|---|---|
| Branch | `main` (tracks `origin/main`) |
| Foundation commit | `93113460a8e27b6427435cc1ac8cfc56b6c629e0` (`chore: initialise AgentForge project foundation`) |
| Handover commit | `81f55454613bd1c8e402f80de6cbf945f57f712c` (`docs: update AgentForge project handover and task history`) |
| Vector-store commit | `5f3e29fc4c9044174412275362d6b54a38f1a0f4` (`feat(api): add Qdrant vector storage and /vector endpoints`) |
| Docs commit | `dd397c62ca0fce7af6f8c8d2eeda0322cf13b5d4` (`docs: record verified Qdrant implementation`) |
| Ingestion commit | `3d9ffb7a1287d025fbf0663ab5a5893a34a8e06a` (`feat(api): add text chunking and /documents endpoints`) |
| Remote | `origin` → `https://github.com/groot34/agentforge` (public) |
| Remote HEAD | `dd397c6` — local `main` is **1 commit ahead** (`3d9ffb7` in Task 009B, **not yet pushed**) |

The Task 008/008A/008D commits are pushed; **Task 009 is committed** as `3d9ffb7` in **Task 009B**
(21 files: 13 modified + 8 new) — **not pushed**. The commit-hash doc updates made after committing are
the remaining **uncommitted documentation change** left in the working tree.
