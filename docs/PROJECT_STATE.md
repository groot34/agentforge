# Project State — AgentForge

Single source of truth for the current repository state. Update after every task.
**Last updated:** 2026-12-28 (Task 020 **corrective fix** — resolved blocking defect from pre-commit
review: ARQ 0.28.0 bypasses the job coroutine when `job_try > max_tries`, so `_recorded_job` could
never record `failed` after retry exhaustion; the PostgreSQL job row stayed permanently at `running`.
Fix: in the `except Retry` branch of `_recorded_job`, read `ctx["job_try"]` and compare against
`_settings.job_max_tries`; if `job_try >= max_tries`, call `recorder.record_job_status(failed,
"max retries exhausted")` best-effort before re-raising. 6 new deterministic tests added covering the
exhaustion boundary, off-by-one, catalogue failure during exhaustion and missing-context safe default.
Two non-blocking limitations documented: abort-cancel leaves row at `running` (known gap — ARQ bypass
path for abort, not intercepted); `documents.ingestion_job_id` FK is always `NULL` via the recorder
(deferred). Backend `pytest` **364 passed, 18 skipped** (no test DSN; up from 358 by exactly 6); Ruff
`All checks passed!`. Task 020 remains **NOT committed and NOT pushed** — awaiting owner review.)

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
`DELETE /documents/{document_id}`. **Task 010** added the answering half of the loop: a retrieval
service and a grounded-generation RAG service exposed at `POST /chat/ask` (local `qwen2.5:3b-instruct`,
answers restricted to retrieved context, citations built from the retrieved chunks). **Task 011** added
the first real ingestion *source*: `POST /documents/upload` (multipart) accepts a text-like file, enforces
a fail-closed size + MIME policy and decodes it (`app/services/uploads.py`) before feeding the existing
`IngestionService`. **Task 012** added the second ingestion *source*: `POST /documents/url` fetches a single
documentation URL behind an **SSRF guard** (scheme allowlist, no embedded credentials, DNS resolve-all +
per-IP validation, disabled auto-redirects with per-hop revalidation, cloud-metadata/private/loopback/
link-local/multicast rejection), **pins the connection to the validated IP** (closing the DNS-rebinding
TOCTOU; the hostname is kept as `Host`/SNI) and extracts readable text (`app/services/url_fetch.py`) before
feeding the same `IngestionService`. **Task 013** added the third ingestion *source*: `POST /documents/github`
accepts a public **GitHub repository** reference (URL or `owner/repo`, optional ref/subpath), resolves the
ref to an **immutable commit SHA**, lists the recursive git tree over the GitHub REST API and selects
text/code files with an extension allowlist plus excluded-directory and lockfile denylists
(`app/services/github_fetch.py`), then fetches each raw file body — **approved GitHub hosts only**
(`api.github.com` / `raw.githubusercontent.com`), every hop validated and **IP-pinned through the same
Task 012 SSRF guard** and bounded by file-count / per-file / total-size caps — and feeds each file through
the same `IngestionService` as its own document with authoritative provenance metadata. **Task 014** wired
the vector store into operations: `GET /health/ready` probes Ollama **and** Qdrant with a per-dependency
status and a bounded timeout. **Task 015** makes ingestion **asynchronous**: a dedicated **ARQ worker**
(`app/worker.py`) consumes jobs from the existing Redis and runs the *same* ingestion services (via the
shared `app/services/ingest_tasks.py` composition); `POST /jobs/ingest/url` and `POST /jobs/ingest/github`
validate a request, enqueue it with a deterministic dedupe job id and return **202**, while
`GET /jobs/{job_id}` reports `queued`/`running`/`complete`/`failed`/`not_found` with a sanitised result or
error; `/health/ready` now also probes Redis (the broker). The synchronous `/documents/*` endpoints are
unchanged. Uploaded file bytes and raw text are **not** queued (uploads stay synchronous), and multi-page
crawling has **not** started. **Task 016** adds the first user-facing product surface: the Next.js frontend
gains a typed backend client (`apps/web/lib/api.ts`), an ingestion form for all four sources (text/file →
synchronous endpoints; URL/GitHub → asynchronous job endpoints) with client-side validation and inline
error/success feedback, and a job-status panel that polls `GET /jobs/{job_id}` until a terminal state. A
Task 016 **final reliability + live-integration review** (same day) then exercised all four sources and the
polling path end to end against the real backend (API on `127.0.0.1:8001` + a real ARQ worker + Redis/
Qdrant/Ollama) by calling the real `apps/web/lib/api.ts` functions; every request/response contract matched
the backend exactly, **no frontend defect was found**, and the test documents/vectors were removed
afterwards (collection returned to 0 points). No backend behaviour changed. **Task 017** completes the
frontend product loop: a **Search / Ask** section (`apps/web/components/ask-form.tsx`) lets a user ask a
natural-language question, posts it to the existing `POST /chat/ask` through the shared client (`ask()` in
`apps/web/lib/api.ts`), and renders the grounded answer plus the citations (document id, chunk index,
score, point id, metadata) it was built from — with empty-question validation, a loading/disabled state,
an honest no-context message, clear error handling and request cancellation so a stale answer cannot
overwrite a newer one. No backend behaviour changed for Task 017 either. **Task 018** audits the RAG
retrieval pipeline for answer relevance and grounding and fixes the one genuine defect found: retrieval
had **no relevance gate**, so a question with no genuinely relevant context was still answered from the
`top_k` nearest (weak) chunks while emitting citations, and the honest insufficient-context reply was
effectively unreachable for a populated collection. The fix is a small, configurable, conservative
**relevance floor** (`Settings.rag_min_score`, default `0.3`, `0.0` disables) applied in
`RetrievalService` — no new dependency, no reranking model, no API-contract change — which also makes the
insufficient-context reply reachable. A deterministic evaluation (`services/api/tests/test_retrieval_quality.py`)
and regression tests were added; the retrieval architecture was **not** rewritten. **Task 019** audits the
data architecture and introduces the first PostgreSQL metadata foundation. The audit found Postgres 16
already running in Compose but **entirely unused** (no client, no schema, `Settings.database_url` unread);
document metadata lived **only** in Qdrant payloads (`document_id` grouping key) and job state **only** in
Redis (volatile, expiring). Task 019 adds a minimal, additive relational schema (`documents`,
`ingestion_jobs`), an async SQLAlchemy 2.0 + asyncpg engine/session lifecycle wired into the lifespan
(`app/db.py`), the models (`app/models.py`) and a transactional `MetadataStore` (`app/services/metadata.py`),
plus an **optional** Postgres readiness check (reported only when a DSN is configured). The layer is
**opt-in and best-effort** — without `DATABASE_URL` nothing changes, and an unreachable database never stops
startup. Qdrant remains the vector store; **no embeddings are stored in Postgres**. To keep the task safely
scoped, the store is **not yet wired into any request or worker** (a tested foundation only) and Alembic was
not adopted; both are recorded as the next step. Two dependencies were added (`sqlalchemy[asyncio]`,
`asyncpg`), justified in `docs/DECISIONS.md`. **Task 020** then integrates that foundation into the
ingestion and job lifecycles. It adds a thin **`MetadataRecorder`** (`app/services/metadata.py`) — a
best-effort, non-fatal writer that wraps an *optional* `MetadataStore`, is a no-op when `DATABASE_URL` is
unset, and swallows `DatabaseError` (logging a warning) so a missing or unreachable database can never
fail an ingestion, a background job or a request. The `IngestionService` records a document row after its
chunks are safely in Qdrant (and deletes the row after its vectors are gone); the `/documents/*` routes
tag each ingest with a provenance `source_type`/`source_uri`; the `/jobs/*` submit handlers record a
`queued` row for a **new** (non-deduplicated) job; and the ARQ worker mirrors each job's lifecycle
(`running` → `complete`/`failed`) after the authoritative store has changed. PostgreSQL, Qdrant and Redis
share **no distributed transaction**, so the catalogue is written *after* the vector store changes and is
documented as **eventually consistent** — never claimed atomic (see `docs/TASK_020_REPORT.md`). No new
dependency, no Alembic, **no Qdrant→Postgres backfill** (deferred), and **no endpoint-contract change**.
A minimal read-only document catalogue endpoint was considered but **deliberately not added** because no
frontend or backend consumer exists for it yet (§10).

Tasks 006 (GitHub baseline & repository preparation), 007 (initial commit & push), the
push-the-documentation-commit task and Tasks 008/008A/008D/009/010 (Qdrant, ingestion, RAG: feature +
docs commits) plus Task 010C (publish RAG implementation) are complete; the foundation, handover,
vector-store, ingestion and RAG commits are **pushed** to `origin/main` (see §11).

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
| Backend | `GET /health` (liveness; never contacts a dependency) | Implemented, Tested |
| Backend | `GET /health/ready` (readiness; probes Ollama **and** Qdrant, per-dependency status, 503 if either down) | Implemented, Tested (unit mocked) + **Verified live** (Task 014) |
| Backend | `GET /health/ready` also probes **Redis** (the background job broker) with a bounded timeout and per-dependency status | Implemented, Tested (unit mocked) + **Verified live** (Task 015) |
| Backend | PostgreSQL engine/session lifecycle (`app/db.py`): optional async SQLAlchemy 2.0 + asyncpg engine, session factory, additive `init_models`, `ping_database`; wired into the lifespan (best-effort) | Implemented, Tested (unit) + **Verified live** (Task 019 — real Postgres 16.14) |
| Backend | Metadata models (`app/models.py`): `documents` + `ingestion_jobs` with CHECK constraints, indexes, a `SET NULL` FK; **no embeddings** | Implemented, Tested (unit) + **Verified live** (Task 019 — schema introspected live) |
| Backend | Metadata repository (`app/services/metadata.py`): transactional `MetadataStore` (upsert/get/list/count/delete documents; upsert/status/get jobs) | Implemented, Tested (unit) + **Verified live** (Task 019 CRUD + rollback vs real Postgres) |
| Backend | Best-effort metadata recorder (`app/services/metadata.py::MetadataRecorder`): non-fatal facade over an *optional* `MetadataStore`; no-op + silent when `DATABASE_URL` is unset, swallows `DatabaseError` (warns) | Implemented, Tested (unit + Task 020 integration) |
| Backend | Document metadata wired into ingestion (`IngestionService` + `/documents/*`): records `source_type`/`source_uri`/`status`/`chunk_count` after chunks are stored; deletes the row after vectors are gone; updates in place on replace | Implemented, Tested (unit + live Postgres) |
| Backend | Job metadata wired into the queue + worker (`/jobs/*` → `queued`; worker → `running` → `complete`/`failed`) | Implemented, Tested (unit + live Postgres) |
| Backend | `GET /health/ready` optional Postgres check (reachability via `SELECT 1`; reported **only** when `database_url` is configured, otherwise no key) | Implemented, Tested (unit mocked) |
| Backend | Qdrant REST client (`app/services/qdrant.py`) with lifecycle wiring | Implemented, **Verified live** (Task 008A unit + live round-trip) |
| Backend | Vector store service (`app/services/vector_store.py`): embed + store/search | Implemented, **Verified live** (Task 008A) |
| Backend | Vector API (`/vector/*`): upsert, search, retrieve, delete | Implemented, **Verified live** via real HTTP (Task 008A) |
| Backend | Text chunker (`app/services/chunking.py`): size + overlap, stable order, validation | Implemented, Tested (unit) |
| Backend | Document ingestion service (`app/services/ingestion.py`): chunk → embed → store, rollback | Implemented, **Verified live** (Task 009 unit + live round-trip) |
| Backend | Document API (`/documents/ingest`, `/documents/{id}`): ingest + document delete | Implemented, **Verified live** via real HTTP (Task 009) |
| Backend | Document-level delete by metadata filter (`VectorStore.delete_by_metadata`) | Implemented, **Verified live** (Task 009) |
| Backend | Retrieval service (`app/services/retrieval.py`): embed question → filtered top-k search → typed chunks | Implemented, **Verified live** (Task 010 unit + live round-trip) |
| Backend | Relevance floor in retrieval (`Settings.rag_min_score`, default `0.3`; `0.0` disables): chunks scoring below the floor are dropped before they can ground an answer (`RetrievalService._apply_relevance_floor`) | Implemented, Tested (unit + the Task 018 deterministic evaluation) |
| Backend | RAG service (`app/services/rag.py`): controlled numbered prompt → grounded answer + citations | Implemented, **Verified live** (Task 010) |
| Backend | Chat API (`POST /chat/ask`): validated request/response, 422/503 handling | Implemented, **Verified live** via real HTTP (Task 010) |
| Backend | Upload validation (`app/services/uploads.py`): bounded chunked read (`read_bounded`, oversize → 413 without full buffering) + fail-closed MIME policy, UTF-8 decode | Implemented, Tested (unit) |
| Backend | Upload API (`POST /documents/upload`): multipart ingest with 413/415/422 rejection | Implemented, **Verified live** via real HTTP (Task 011) |
| Backend | SSRF guard + URL fetch/extraction (`app/services/url_fetch.py`): scheme/credential/host checks, DNS resolve-all + per-IP validation, bounded redirects, streaming size cap, HTML→text (stdlib) | Implemented, Tested (unit, mocked net + DNS) |
| Backend | URL API (`POST /documents/url`): fetch → extract → ingest with 400/413/415/422/502 rejection | Implemented, **Verified live** via real HTTP (Task 012) |
| Backend | GitHub fetch/selection (`app/services/github_fetch.py`): strict repo-reference parsing, ref→SHA resolution, recursive tree listing + extension/dir/lockfile selection, guarded per-file fetch (approved GitHub hosts, IP-pinned via `url_fetch`) | Implemented, Tested (unit, mocked GitHub API + DNS) |
| Backend | GitHub API (`POST /documents/github`): per-file ingest with authoritative provenance metadata + processed/skipped/failed summary | Implemented, **Verified live** via real HTTP (Task 013) |
| Backend | ARQ worker (`app/worker.py`): Redis-backed background ingestion for URL + GitHub, worker lifecycle, bounded concurrency/timeout/retries | Implemented, **Verified live** (Task 015 live e2e job) |
| Backend | Job submission API (`POST /jobs/ingest/url`, `POST /jobs/ingest/github`): validate → enqueue → `202` + job id, deterministic dedupe | Implemented, Tested (unit, mocked Redis/ARQ) |
| Backend | Job status API (`GET /jobs/{job_id}`): sanitised `queued`/`running`/`complete`/`failed`, 404 unknown/expired, 503 on Redis down | Implemented, Tested (unit) + **Verified live** (Task 015) |
| Backend | Shared fetch→ingest composition (`app/services/ingest_tasks.py`) reused by sync routes and the worker | Implemented, Tested (unit) |
| Backend | Redis/ARQ pool (`app/clients.py`): `build_redis_settings`, `create_redis_pool`, `get_redis_pool` | Implemented, **Verified live** (Task 015) |
| Backend | Filtered vector search (`QdrantClient.search(query_filter=...)`, shared `match_filter`) | Implemented, Tested (unit) |
| Frontend | Next.js landing page + backend status indicator | Implemented, Tested (lint + typecheck) |
| Frontend | Typed backend API client (`apps/web/lib/api.ts`): sync + async endpoints incl. `POST /chat/ask`, error normalisation, timeouts | Implemented, Tested (typecheck + build) + **Verified live** (Task 016 review — all five Task 016 calls; Task 017 — the `ask()` call) |
| Frontend | Ingestion form (URL / GitHub / File / Paste text) with validation + inline feedback (`components/ingest-form.tsx`) | Implemented, **Verified live** (Task 016 review — text + upload 201, URL + GitHub 202 → job complete) |
| Frontend | Job-status panel + polling hook (`components/job-status.tsx`, `lib/use-job-poll.ts`): poll to terminal, no overlap, stop on unmount, 404/expired + network errors | Implemented, **Verified live** (Task 016 review — a real job polled to terminal; 404/422 error body parsing verified). No automated frontend test (no framework) |
| Frontend | Search / Ask surface (`components/ask-form.tsx`): question → `POST /chat/ask`, loading/disabled submit, grounded answer + citations (document id, chunk index, score, point id, metadata), honest no-context message, inline errors, request cancellation | Implemented, **Verified live** (Task 017 — relevant-context answer + citation, no-context path, `422` validation, network-failure `status 0`). No automated frontend test (no framework) |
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
│       ├── app/                  # layout.tsx, page.tsx (landing + ingestion + ask sections), globals.css
│       ├── components/
│       │   ├── backend-status.tsx  # /health indicator (imports API_URL from lib/api)
│       │   ├── ingest-form.tsx     # four-method ingestion form (Task 016)
│       │   ├── job-status.tsx      # job-status panel (Task 016)
│       │   └── ask-form.tsx        # ask + citation surface (Task 017)
│       ├── lib/
│       │   ├── api.ts              # typed backend API client (Task 016; +ask() Task 017)
│       │   └── use-job-poll.ts     # 2 s job-polling hook (Task 016)
│       ├── next.config.ts, tsconfig.json, eslint.config.mjs, package.json, package-lock.json
│       ├── AGENTS.md             # auto-generated Next.js note
│       └── .env.local            # gitignored
├── services/
│   └── api/                      # FastAPI (Python 3.12)
│       ├── app/
│       │   ├── main.py           # app factory + lifespan (HTTP + Qdrant + Redis/ARQ clients, collection bootstrap)
│       │   ├── config.py         # pydantic-settings
│       │   ├── clients.py        # shared httpx client + Qdrant client + Redis/ARQ pool factories & dependencies
│       │   ├── worker.py         # ARQ WorkerSettings + background ingest jobs (Task 015)
│       │   ├── routers/health.py # /health, /health/ready
│       │   ├── routers/vector.py # /vector/* (upsert, search, retrieve, delete)
│       │   ├── routers/documents.py # /documents/* (ingest, upload, url, github, delete document)
│       │   ├── routers/jobs.py   # /jobs/* (async ingest submission + status, Task 015)
│       │   ├── routers/chat.py   # /chat/ask (RAG question answering)
│       │   └── services/
│       │       ├── ollama.py       # generate_response(), generate_embedding()
│       │       ├── qdrant.py       # QdrantClient (thin async REST client) + match_filter()
│       │       ├── vector_store.py # VectorStore (embed + store/search/delete) + DOCUMENT_ID_KEY
│       │       ├── chunking.py     # chunk_text() (pure: size + overlap)
│       │       ├── ingestion.py    # IngestionService (chunk → embed → store + rollback)
│       │       ├── ingest_tasks.py # shared fetch→ingest composition (sync routes + worker)
│       │       ├── uploads.py      # extract_text() (fail-closed upload policy + decode)
│       │       ├── url_fetch.py    # SSRF guard + fetch_text() (resolve-validate, bounded redirects, HTML→text)
│       │       ├── github_fetch.py # GitHub repo parse/select/guarded fetch (reuses url_fetch) + GitHubError
│       │       ├── queue.py        # ARQ enqueue/status wrapper (dedupe ids + sanitised view) + QueueError
│       │       ├── retrieval.py    # RetrievalService (embed question → filtered top-k chunks)
│       │       └── rag.py          # RagService (retrieve → prompt → grounded answer + citations)
│       ├── tests/                # health, ollama, qdrant, vector, chunking, ingestion, uploads, url_fetch, github_fetch, documents, jobs, worker, retrieval, rag, chat (unit + live)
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
| python-multipart | `>=0.0.9,<1.0` (added in Task 011 for `multipart/form-data` uploads) |
| arq | `>=0.26,<1.0` (added in Task 015 for the Redis background job queue) |
| redis | `>=5.0,<6.0` (added in Task 015; ARQ's own Redis transport dependency) |
| SQLAlchemy | `>=2.0,<3.0` (added in Task 019; async ORM for the PostgreSQL metadata store — installed 2.1.10) |
| asyncpg | `>=0.29,<1.0` (added in Task 019; async PostgreSQL driver — installed 0.32.0) |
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
the same REST client. Task 010 also added **no dependency**: retrieval reuses `VectorStore.search`,
generation reuses the existing `generate_response`, and the prompt/citation logic is plain Python.
Task 011 added **one** dependency, **`python-multipart`** (FastAPI/Starlette cannot parse
`multipart/form-data` uploads without it) — explicitly approved by the owner and recorded in
`docs/DECISIONS.md`; the upload *validation* itself is plain Python (`app/services/uploads.py`).
Task 012 added **no dependency**: the SSRF guard uses the standard library (`ipaddress`, `socket`,
`asyncio`, `urllib.parse`) and HTML→text uses the standard library `html.parser.HTMLParser`
(`app/services/url_fetch.py`); the fetch reuses the existing shared `httpx` client.
Task 013 added **no dependency**: the GitHub fetcher (`app/services/github_fetch.py`) uses the standard
library (`re`, `json`, `dataclasses`, `urllib.parse`) and reuses the existing `url_fetch` guard
(`validate_url` / `pinned_target` / `read_limited`) + `decode_body` and the shared `httpx` client; the
optional `GITHUB_TOKEN` (public repositories need none) is a `pydantic` `SecretStr`, never logged.
Task 014 added **no dependency** (the Redis check would come with Task 015). Task 015 added **two**
dependencies — **`arq`** (the async background-job framework on Redis, already on the approved stack in
`AGENTS.md` §3) and **`redis`** (ARQ's own transport client, which ARQ requires) — explicitly approved by
the owner and recorded in `docs/DECISIONS.md`. No Celery/RQ/Dramatiq, no scheduler, no monitoring
dependency, and no new infrastructure: the worker reuses the existing Redis container.
Task 019 added **two** dependencies — **`sqlalchemy[asyncio]>=2.0,<3.0`** (installed **2.1.10**; SQLAlchemy
2.0's async ORM) and **`asyncpg>=0.29,<1.0`** (installed **0.32.0**; the async PostgreSQL driver, which
pulls `greenlet` 3.5.6) — justified in `docs/DECISIONS.md`. They back the PostgreSQL metadata store; Qdrant
remains the vector store and **no embeddings are written to PostgreSQL**. Alembic was deliberately **not**
added (the schema is bootstrapped additively with `create_all`; a migration tool is deferred until the
schema must change on a populated database).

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
| `agentforge-postgres` | **15432** → 5432 | healthy (confirmed Task 008A; server version **16.14** verified live in Task 019) — now the durable metadata store (Task 019) |
| `agentforge-qdrant` | 6333 (HTTP), 6334 (gRPC) | healthy — `/readyz` → `all shards are ready` (Task 008A) |
| `agentforge-redis` | 6379 | healthy (confirmed Task 008A) — now backs the ARQ job queue (Task 015) |

PostgreSQL became the metadata **store** in Task 019: with `DATABASE_URL` set the API creates an engine
(SQLAlchemy 2.0 + asyncpg), bootstraps the `documents` + `ingestion_jobs` schema additively and exposes an
optional readiness check. It stays **optional** — without `DATABASE_URL` no engine is created and nothing
changes. The store is **not yet written to at runtime** (the foundation is not wired into ingestion).

Redis is bound to IPv4 `127.0.0.1:6379` only; because Windows resolves `localhost` to `::1` first, the
default `REDIS_URL` uses `127.0.0.1` (see `docs/DECISIONS.md`, Task 015). The ARQ **worker** is a separate
process the developer starts manually (`python -m arq app.worker.WorkerSettings`); Docker Compose does
**not** start it.

Ollama listens on `127.0.0.1:11434` (native, not containerised) — version `0.34.4`, confirmed reachable
in Task 008A. The FastAPI API (`:8000`) and Next.js web (`:3000`) are **not** started by the
infrastructure — run them manually. (Note: host port 8000 was occupied by an unrelated local container
at Task 008A, so the API was bound to `127.0.0.1:8010` for the live HTTP checks.)

## 7. Verified test results

### Backend — Task 020 corrective fix, 2026-12-28

`services/api`, commands run:

```
.\.venv\Scripts\python.exe -m pytest -q -rs                       ->  364 passed, 18 skipped
$env:AGENTFORGE_TEST_DATABASE_URL="postgresql+asyncpg://…@127.0.0.1:15432/agentforge"
.\.venv\Scripts\python.exe -m pytest -q -rs                       ->  364 passed, 18 skipped
                                                                       (Postgres unreachable this run —
                                                                       auth failure; all 10 live-Postgres
                                                                       tests skipped honestly)
.\.venv\Scripts\python.exe -m ruff check app tests                ->  All checks passed!   (exit 0)
```

Up from 358 passed (original Task 020 run) by exactly 6 — the new retry-exhaustion tests. No existing
test changed behaviour. Live-Postgres baseline (368 passed, 8 skipped, Postgres 16.14) remains from the
original Task 020 run.

### Backend — Task 020, 2026-12-28 (live PostgreSQL 16.14 container; Ollama/Qdrant not running)

`services/api`, commands run:

```
.\.venv\Scripts\python.exe -m pytest -q -rs                       ->  358 passed, 18 skipped
$env:AGENTFORGE_TEST_DATABASE_URL="postgresql+asyncpg://…@127.0.0.1:15432/agentforge"
.\.venv\Scripts\python.exe -m pytest -q -rs                       ->  368 passed, 8 skipped
.\.venv\Scripts\python.exe -m ruff check app tests                ->  All checks passed!   (exit 0)
```

- 18 skipped (no DSN): 10 live-Postgres tests (8 `test_metadata.py` + 2 `test_metadata_integration.py`,
  skipped because `AGENTFORGE_TEST_DATABASE_URL` is unset) + 8 Ollama/Qdrant/network tests (services not
  running). With the live Postgres DSN: the 10 Postgres tests pass; 8 Ollama/Qdrant/network tests still
  skip (services not running). **No test failures in either run.**
- New suite `services/api/tests/test_metadata_integration.py` (22 tests): 20 in-memory **fake-store**
  unit tests (recorder no-op/swallow semantics; document write/replace/delete + failure survival; worker
  `running`/`complete`/`failed`/`retry` paths; job `queued` at submit + dedupe + failure survival) plus
  2 **live-Postgres** integration tests (real ingest/replace/delete round-trip and a real worker job
  lifecycle). **Without** a test DSN the 10 Postgres-live tests skip for the real reason
  (`AGENTFORGE_TEST_DATABASE_URL is not set`). **With** the live DSN and Postgres healthy, the 10
  Postgres tests pass; remaining 8 skips are Ollama/Qdrant/network (services not running this run).
- The default-run suite grew from Task 019's **346 passed, 8 skipped** to **358 passed, 18 skipped**
  (Task 020 adds 22 tests: 20 that always run + 2 live; the extra skips reflect services not running this
  run vs. the full-stack run that wrote the previous entry). **No existing test changed behaviour** (the four
  `_StubService` doubles gained the new optional `source_type`/`source_uri` kwargs only).

### Backend — Task 019, 2026-12-27 (live PostgreSQL 16.14 container)

`services/api`, commands run:

```
.\.venv\Scripts\python.exe -m pytest -q -rs                       ->  346 passed, 8 skipped
$env:AGENTFORGE_TEST_DATABASE_URL="postgresql+asyncpg://…@127.0.0.1:15432/agentforge"
.\.venv\Scripts\python.exe -m pytest -q -rs                       ->  354 passed, 0 skipped
.\.venv\Scripts\ruff.exe check app tests                          ->  All checks passed!   (exit 0)
```

- **Without** a test DSN, the 8 metadata **integration** tests skip (skip reason only:
  `AGENTFORGE_TEST_DATABASE_URL is not set`); the 7 schema **unit** tests and the 4 new health tests run
  (346 passed). **With** the live Postgres DSN, all 354 run and pass — the integration tests create the
  schema, exercise CRUD, the document↔job link, job status transitions and a transaction/rollback case
  against the real container, then delete the id-prefixed rows they created.
- **Live database verification** (real, not mocked) against `agentforge-postgres` at `127.0.0.1:15432`:
  `show server_version` → **16.14**; the `documents` and `ingestion_jobs` tables, their columns, the
  `ck_documents_status` / `ck_documents_chunk_count` / `ck_ingestion_jobs_status` CHECK constraints, the
  `documents_ingestion_job_id_fkey` FK (`ON DELETE SET NULL`) and the six indexes were all present as
  designed (introspected from `information_schema` / `pg_constraint` / `pg_indexes`).
- The default-run suite grew from Task 018's **335 passed, 0 skipped** to **346 passed, 8 skipped**
  (Task 019 adds 19 tests: 7 schema + 4 health = 11 that always run, plus 8 integration that skip
  without a DSN). **No existing test changed behaviour.**

### Backend — Task 018, 2026-12-27 (live stack up: API + Qdrant + Ollama + Redis)

`services/api`, commands run:

```
.\.venv\Scripts\python.exe -m pytest -q -rs   ->  335 passed, 0 skipped
.\.venv\Scripts\ruff.exe check app tests      ->  All checks passed!   (exit 0)
```

- A **deterministic retrieval-quality evaluation** was added
  (`services/api/tests/test_retrieval_quality.py`). It replaces only the live collaborators — a
  `_FakeStore` returns **fixed**, controlled scored hits per known question (honouring `limit` and the
  `document_id` filter) and an `httpx.MockTransport` serves `/api/chat` — while the **real**
  `RetrievalService` and `RagService` run on top. Synthetic documents (`cats`, `planets`, `python`) with
  known questions cover all six Task 018 dimensions: relevant retrieval, irrelevant-query rejection,
  multi-document retrieval, document filtering, citation correctness and insufficient-context behaviour.
  It contrasts the **baseline** (`rag_min_score == 0.0`) with the shipped floor (`0.3`).
- **Baseline (no floor) — the defect reproduced:** the unrelated question `Q_UNRELATED` returned all
  three weak hits (`cats-0` 0.14, `planets-0` 0.09, `python-0` 0.05), the model **was** called and the
  answer came back with non-empty `sources` (`test_baseline_without_floor_admits_irrelevant_chunks`).
- **Shipped floor (`0.3`) — the fix demonstrated:** the same question retrieves `[]`, returns
  `NO_CONTEXT_ANSWER` with empty `sources`, and the model is **not** called
  (`test_irrelevant_question_is_rejected_by_floor`). Relevant retrieval, multi-document retrieval,
  document filtering and citation mapping are **unchanged** (`Q_CATS` → `[cats-0, cats-1]`; `Q_MIXED` →
  `[cats-0, planets-0, cats-1]`).
- Three regression tests were added to `services/api/tests/test_retrieval.py`
  (`test_retrieve_drops_chunks_below_relevance_floor`, `test_retrieve_floor_disabled_returns_every_hit`,
  `test_retrieve_floor_equal_score_is_kept`); a focused run of the two Task 018 test files was
  **30 passed**.
- The full suite grew from Task 015's live baseline of 323 to **335 passed, 0 skipped** — Ollama/Qdrant/
  Redis were up, so the live tests ran (including the live RAG round-trip, which passes with the default
  `0.3` floor). **No claim of improvement is made beyond what the evaluation demonstrates.**
- The frontend was **not** touched by Task 018, so `npm run lint` / `npx tsc --noEmit` were not re-run.

### Live integration — Task 017, 2026-12-27 (API on :8001, Redis/Qdrant/Ollama up)

The **real** `apps/web/lib/api.ts` `ask()` function was exercised against a live AgentForge backend to
verify the Search / Ask surface end to end. Host port 8000 is owned by the unrelated `sentinel` service
(left untouched), so the API was started on `127.0.0.1:8001` (uvicorn); Redis, Qdrant and Ollama were
already up. `api.ts` was compiled with `tsc` into a temporary directory **outside the repo** and driven by
a Node script with `NEXT_PUBLIC_API_URL=http://127.0.0.1:8001` — the module under test is the real one;
only the base URL was overridden (no committed config, no secret). The compiler reported only the two
known standalone-compile artefacts (`TS2580` for `process`, `TS2339` for `AbortSignal.any` — both from the
minimal `--lib es2022,dom` type set; the app's own `npm run build` type-check is clean) and still emitted a
runnable module. Observed results:

```
/health        -> {"status":"ok"}
/health/ready  -> {"status":"ready","checks":{"ollama":"ok","qdrant":"ok","redis":"ok"}}
collection points_count (baseline) -> 0

ask(no-context question) -> sources = [] , answer = the fixed insufficient-context message
                            ("I don't have enough information to answer that: no relevant context
                             was found in the knowledge base."), model not called

ingestText(fixture containing "NIMBUS-7731") -> {"document_id":"<test-id>","chunks":1,...}
ask(relevant question)   -> answer = "The AgentForge portal access code is NIMBUS-7731."
                            sources = 1 ; source[0]: chunk_index=0, score=0.69204724, metadata={}

ask("   ")               -> ApiError? true  status= 422  msg= String should have at least 1 character
ask (base URL http://127.0.0.1:8009) -> ApiError? true  status= 0
                            msg= Could not reach the backend. Is it running and reachable?

cleanup: DELETE /documents/<test-id> -> 200 {"deleted":1} ; collection points_count -> 0
```

- **Relevant-context path** — a question whose answer was in an ingested fixture returned the grounded
  answer with its citation (one source, `chunk_index=0`, `score=0.69204724`, empty metadata — plain-text
  ingestion carries no extra metadata), matching the backend `AskResponse`/`SourceModel` contract exactly.
- **No-context path** — asking against an empty (or unrelated) knowledge base returned the backend's fixed
  `NO_CONTEXT_ANSWER` with an **empty** `sources` list; the UI renders its honest "no relevant sources"
  message for that case rather than inventing citations. The model is not called for this path.
- **Validation** — a whitespace-only question is rejected by the backend as `422` (FastAPI `detail` list);
  `readErrorMessage` normalises it to `String should have at least 1 character`.
- **Network failure** — pointing the client at an unreachable base URL produced `ApiError` with `status 0`
  and the transport message `Could not reach the backend. Is it running and reachable?`.
- **Cleanup** — the test document was deleted (`DELETE /documents/<test-id>` → `{"deleted":1}`) and
  `agentforge_chunks` returned to **0 points** (the pre-test baseline was also 0). The temporary API on
  `:8001` was stopped (port released), the temp build files/dir were deleted, and `sentinel` on `:8000`
  was never touched.
- **Honesty note:** the layer below (RAG retrieval/generation + `POST /chat/ask` status codes) is already
  covered by the backend's live `test_rag_live.py`/`test_chat_api.py`; this Task 017 run verifies the
  **frontend client + UI flow** against the real backend, not new backend behaviour (no backend code was
  changed for Task 017).

### Live integration + reliability review — Task 016, 2026-12-27 (API on :8001, worker, Redis/Qdrant/Ollama up)

A final reliability review exercised the **real** `apps/web/lib/api.ts` functions against a live AgentForge
backend. Because host port 8000 is owned by the unrelated `sentinel` service (left untouched), the API was
started on `127.0.0.1:8001` (uvicorn) alongside the ARQ worker
(`.\.venv\Scripts\python.exe -m arq app.worker.WorkerSettings`); Redis, Qdrant and Ollama were already up.
`api.ts` was compiled with `tsc` to a temporary directory **outside the repo** and driven by a Node script
with `NEXT_PUBLIC_API_URL=http://127.0.0.1:8001` — the module under test is the real one; only the base URL
was overridden (no committed config, no secret). Verbatim output:

```
API_URL = http://127.0.0.1:8001
ingestText -> {"document_id":"t016-lib-text","chunks":1,"point_ids":["b80912a6-..."]}
ingestFile -> {"document_id":"t016-lib-file","chunks":1,"point_ids":["cb05cd7a-..."]}
submitUrlJob -> {"job_id":"ingest_url:4bc2d8d4...","status":"queued","deduplicated":true}
   url poll 1: status=complete
url final -> {"job_id":"ingest_url:4bc2d8d4...","status":"complete","result":{"status":"complete","source":"url","document_id":"32cc42e4-...","chunks":1},"error":null}
submitGithubJob -> {"job_id":"ingest_github:0e4b5c13...","status":"queued","deduplicated":true}
   github poll 1: status=complete
github final -> {"job_id":"ingest_github:0e4b5c13...","status":"complete","result":{"status":"complete","source":"github","repository_url":"https://github.com/octocat/Spoon-Knife","files_selected":3,"files_processed":3,"files_skipped":0,"files_failed":0,"total_chunks":3},"error":null}
getJobStatus(missing) -> ApiError? true status= 404 msg= job not found or result expired
submitUrlJob(blank) -> ApiError? true status= 422 msg= String should have at least 1 character
```

- **API contracts — all four sources matched** (verified against the real FastAPI source, then live):
  `POST /documents/ingest` → 201 `{document_id, chunks, point_ids}`; `POST /documents/upload` (multipart
  `file` + optional `document_id`) → 201; `POST /jobs/ingest/url` `{url, document_id, metadata}` → 202
  `{job_id, status:"queued", deduplicated}`; `POST /jobs/ingest/github`
  `{repository_url, ref, document_id, metadata}` → 202; `GET /jobs/{job_id}` → `{job_id, status, result,
  error}`; unknown/expired → 404 `{"detail":"job not found or result expired"}`; and a `422` validation body
  (FastAPI's `detail` list) is parsed by `readErrorMessage` into the message shown above.
- **Health/readiness (raw HTTP):** `GET /health` → 200 `{"status":"ok"}`; `GET /health/ready` → 200
  `{"status":"ready","checks":{"ollama":"ok","qdrant":"ok","redis":"ok"}}`. CORS preflight and the actual
  request both returned `access-control-allow-origin: http://localhost:3000`.
- **Failure state (raw HTTP):** a URL that 404s upstream was queued, retried 3× (worker log
  `↻ retrying job in 5.00s` … `! max retries 3 exceeded`) and ended `status=failed`, `error="job failed"`
  (the backend's sanitised message — `url_fetch` maps any non-2xx to 502, which the worker retries). The
  frontend renders this as a `Failed` panel; the generic text is the backend's deliberate sanitisation, not
  a UI defect.
- **Dedupe:** re-submitting an identical `POST /jobs/ingest/url` body returned the same job id with
  `"deduplicated": true`.
- **Findings:** **no genuine defect in the Task 016 frontend code** — the client, polling hook, form and
  status panel match the backend contracts exactly (see §8 for two **backend** observations recorded as
  out-of-scope limitations).
- **Cleanup:** every test document (text, upload, URL job doc `32cc42e4-…`, and the three
  `github:octocat/Spoon-Knife:*` files) was deleted — `agentforge_chunks` returned to **0 points** (8 test
  points were present before cleanup) and the temporary build directory was removed. The temporary
  API/worker on `:8001` were stopped (port released); `sentinel` on `:8000` was never touched.
- **Honesty note:** no pre-test baseline count for `agentforge_chunks` was captured before the run, but all
  8 points present before cleanup matched the review's test document ids exactly, and the collection is now
  empty.

### Frontend checks — Task 016, 2026-12-27 (original run, no backend running)

`apps/web`, commands run in this order:

```
npm run lint        -> clean (0 errors, 0 warnings)
npx tsc --noEmit    -> clean (exit 0)
npm run build       -> succeeded (Next.js 16.5.1 Turbopack; route "/" prerendered static)
npm run start -- -p 3100 ; GET http://localhost:3100/ -> HTTP 200 (length 17629; "ingest a source",
  "Queue ingestion job", "GitHub repo", "Paste text" all present in the SSR HTML)
```

- **The live backend flow was NOT exercised in this original run.** Host port 8000 was occupied by an
  unrelated local service (`sentinel`), so the AgentForge API could not be started on the default port.
  This was **resolved the same day** by the live-integration review above (API on `127.0.0.1:8001`), where
  every frontend source and the job polling were verified end to end against the real backend.
- There is **no frontend unit-test framework** in the repository, so — per `AGENTS.md` §9 and the Task 016
  brief — none was introduced silently. Polling, validation and error handling are covered by **inspection
  and type-checking only**, not automated frontend tests.
- No backend code changed for Task 016; the backend `pytest`/`ruff` results are therefore unchanged
  (latest live run: **323 passed, 0 skipped** — see Task 015 below).

### Live run — Task 015, 2026-12-27 (Redis + Qdrant + Ollama up)

`services/api`, command `.\.venv\Scripts\python.exe -m pytest -q -rs`:

```
319 passed in 59.97s
```

- **319 passed, 0 skipped** (+30 vs. Task 014's 289; all the live Ollama/Qdrant/ingestion/RAG/upload/
  GitHub round-trips ran). `ruff check app tests` → **All checks passed!**
- New coverage: `tests/test_worker.py` **13** tests (the ARQ worker coroutines with a mocked ingestion /
  fetch layer — success, permanent-validation `failed` result *not* retried, transient upstream failure
  mapped to `arq.Retry`, unexpected-exception propagation, and the URL/GitHub summary shapes) and
  `tests/test_jobs_api.py` **15** tests (the `/jobs/*` routes via `ASGITransport` with a stubbed queue —
  `202` + `deduplicated` flag, deterministic dedupe id, validation-before-enqueue 422s, `404` on unknown
  job, `503` when the queue is unavailable, and asserting **no** ingestion occurs on a rejected request).
  `tests/test_health.py` gained 2 tests for the new **Redis** readiness check (ok + unavailable → 503).
- A real end-to-end job was run against the live stack (real Redis + a real ARQ worker in `burst` mode +
  real Ollama embeddings + a real Qdrant write; only the untrusted external fetch was mocked). Verbatim
  output:

```
collection ensured: False
submitted: ingest_url:b7e931ead19049a6325257d490ec5a86 created: True
status: complete
result: {'status': 'complete', 'source': 'url', 'document_id': 'live-e2e-015', 'chunks': 1}
error: None
cleanup removed chunks: 1
```

- During that live check the default `REDIS_URL` was found to hang on Windows (`localhost` → `::1` while
  Docker Redis is IPv4-only); the default was changed to `redis://127.0.0.1:6379/0` in `config.py` and both
  `.env.example` files, and the check then passed. Recorded in `docs/DECISIONS.md`.
- A post-implementation **reliability review** (2026-12-27) fixed one defect: a **zero-progress GitHub
  job** (0 files ingested, ≥1 failed — e.g. a total Ollama/Qdrant outage) previously returned a false
  `complete`; it now raises `arq.Retry` (bounded by `job_max_tries`), while a partial run (≥1 file) still
  completes. ARQ's real dedup / retry / retention semantics were confirmed against the installed package
  source (`arq/connections.py`, `arq/worker.py`). Four regression tests were added
  (`tests/test_worker.py`, `tests/test_jobs_api.py`); the full suite is now
  **`323 passed in 62.96s`** (0 skipped) and `ruff` is clean. See `docs/TASK_015_REPORT.md` §15.

### Live run — Task 014, 2026-12-27 (all services up)

`services/api`, command `.\.venv\Scripts\python.exe -m pytest -q -rs`:

```
289 passed in 68.26s
```

- **289 passed, 0 skipped** (+7 vs. Task 013's 282; all the live Ollama/Qdrant/ingestion/RAG/upload/GitHub
  round-trips ran). Focused run `.\.venv\Scripts\python.exe -m pytest tests/test_health.py
  tests/test_qdrant_unit.py -q -rs` → **23 passed in 0.68s**. `ruff check app tests` → **All checks passed!**
- New coverage (all mocked, no live server needed): `tests/test_health.py` was rewritten to inject a
  recording `httpx.MockTransport` client and a real `QdrantClient` over that transport, with 8 tests —
  `/health` liveness stays 200 with dependencies down; `/health/ready` 200 when all healthy (asserting each
  request billed a 5.0 s timeout); 503 with `checks.qdrant == "unavailable"` when Qdrant is unreachable,
  times out or answers 503-non-JSON; 503 when Ollama is unreachable while Qdrant is healthy; 503 when both
  are down. `tests/test_qdrant_unit.py` gained `test_is_ready_applies_timeout_override` (per-call timeout is
  honoured) and `test_is_ready_reports_transport_failure_as_not_ready`.
- Live readiness check (Task 014, `uvicorn` on `127.0.0.1:8010`): `GET /health` → **200** `{"status":"ok"}`;
  `GET /health/ready` → **200** `{"status":"ready","checks":{"ollama":"ok","qdrant":"ok"}}`. Direct probes:
  `GET http://localhost:6333/readyz` → *"all shards are ready"*; `GET http://localhost:11434/api/version`
  → `{"version":"0.34.4"}`.

### Live run — Task 013 (implementation + §10 review), 2026-12-27 (all services up)

`services/api`, command `.\.venv\Scripts\python.exe -m pytest -q -rs`:

```
273 passed in 85.60s
```

- **273 passed, 0 skipped.** All live tests ran: the 3 live Ollama tests (`test_ollama.py`), the live
  Qdrant round-trip (`test_qdrant_live.py`), the live document-ingestion round-trip
  (`test_ingestion_live.py`), the live RAG round-trip (`test_rag_live.py`), the live upload round-trip
  (`test_upload_live.py`) and the new live GitHub round-trip
  (`test_github_live.py::test_github_ingestion_roundtrip`).
- The 87 Task 013 tests (focused run `.\.venv\Scripts\python.exe -m pytest tests/test_github_fetch.py
  tests/test_documents_github_api.py tests/test_ingestion.py -q` → **93 passed in 2.13s**):
  `test_github_fetch.py` **56** (unit — reference parsing incl. the invalid-reference table, `resolve_ref`,
  `should_ingest` allow/deny with reasons, tree selection incl. subpath/file-count cap and truncated-tree
  refusal, and the guarded fetch with a **mocked GitHub API** (`httpx.MockTransport` dispatching on the
  preserved `Host` header) and **mocked DNS**), `test_documents_github_api.py` **25** (API — the
  `POST /documents/github` route via `ASGITransport` + a stub service, incl. rejections that assert **no
  ingestion** occurred and replacement-integrity cases) and `test_github_live.py` **1** (live), plus **5**
  `replace_document` failure-safety tests in `test_ingestion.py`. The count rose from **186** (Task 012) to
  **273**.
- `ruff check app tests` → **All checks passed!** Frontend `npm run lint` / `npx tsc --noEmit` unchanged
  by this task (backend-only change).
- A post-implementation reliability/security **review** (Task 013 review) fixed a failure-safety defect in
  the replace path (a failed re-ingest could delete a valid document), a per-file document-id collision
  across repositories, silent ingestion of a GitHub-truncated tree, and `"."`/`".."` owner/repo names; 12
  regression tests were added. See `docs/TASK_013_REPORT.md` §10.
- A follow-up **versioning/identity review** switched the per-file document id to **commit-free latest-state
  identity** (`<prefix>:<owner>/<repo>:<path>`, commit SHA in metadata) so a newer commit replaces a file's
  content instead of leaving the previous version searchable, and added `IngestionService.prune_stale_documents`
  to delete files a commit removed/renamed away (only after a complete listing). 9 regression tests were
  added. See `docs/TASK_013_REPORT.md` §11.

### Live run — Task 013 versioning review, 2026-12-27 (all services up)

`services/api`, command `.\.venv\Scripts\python.exe -m pytest -q -rs`:

```
282 passed in 75.07s
```

- **282 passed, 0 skipped** (+9 vs. the pre-review run; all the live Ollama/Qdrant/ingestion/RAG/upload/
  GitHub round-trips ran). Focused run `.\.venv\Scripts\python.exe -m pytest tests/test_ingestion.py
  tests/test_documents_github_api.py tests/test_github_fetch.py -q -rs` → **102 passed in 1.38s**.
  `ruff check app tests` → **All checks passed!**

Live verification (Task 013): the new `test_github_live.py` performs a real round-trip against the stable
public demo repository `octocat/Spoon-Knife` over the real network: it lists + filters the repository,
fetches one selected file's raw text, ingests it into a **dedicated** test collection
(`agentforge_itest_github`) via the existing `IngestionService`, searches it back asserting the
`document_id` + `file_path` provenance, deletes it and confirms 0 chunks remain, then drops the collection
— the production `agentforge_chunks` collection is never touched. No manual `uvicorn` HTTP run was
performed for Task 013; the endpoint's live behaviour is covered by this integration test (and by the
offline API tests). No live public website/GitHub repository is contacted by any *unit* test.

### Live run — Task 012, 2026-12-27 (all services up)

`services/api`, command `.\.venv\Scripts\python.exe -m pytest -q -rs`:

```
186 passed in 61.27s
```

- **186 passed, 0 skipped.** All live tests ran: the 3 live Ollama tests (`test_ollama.py`), the live
  Qdrant round-trip (`test_qdrant_live.py`), the live document-ingestion round-trip
  (`test_ingestion_live.py`), the live RAG round-trip (`test_rag_live.py`) and the live upload
  round-trip (`test_upload_live.py`).
- The 75 new Task 012 tests (focused run `75 passed in 1.09s`): `test_url_fetch.py` 62 (unit — SSRF guard,
  fetch/extraction, and the connection-pinning regression, network **and** DNS mocked) and
  `test_documents_url_api.py` 13 (API — ingest + rejections asserting no ingestion occurred, incl. a
  rebinding regression). No live public website is contacted by any test. The count rose from 70 to 75
  when the **DNS-rebinding connection-pinning fix** was added in the security review (see §8 and the
  Task 012 report §3a).
- `ruff check app tests` → **All checks passed!** Frontend `npm run lint` / `npx tsc --noEmit` unchanged
  by this task (backend-only change).

Live manual verification (Task 012, via the running API on `127.0.0.1:8010` — port 8000 was occupied by
an unrelated local container): `POST /documents/url`
`{"url": "https://example.com", "document_id": "url-manual-1"}` → **201**
`{"document_id": "url-manual-1", "chunks": 1, "point_ids": ["5921078f-…"]}`; `POST /vector/search`
("example domain") → top hit `score=0.69249487`, payload `source_url=https://example.com
document_id=url-manual-1 chunk_index=0 chunk_count=1`. SSRF rejection probes all returned **400**:
`http://127.0.0.1/`, `http://169.254.169.254/latest/meta-data/` (cloud metadata), `ftp://example.com/x`
(scheme), `http://user:pass@example.com/` (embedded credentials). `DELETE /documents/url-manual-1` →
`{"deleted": 1}`; searching again → 0 hits. After cleanup `agentforge_chunks` held **0** points
(`points_count=0`, status green, 768-dim Cosine). Server stopped.

### Live run — Task 011, 2026-12-27 (all services up)

`services/api`, command `.\.venv\Scripts\python.exe -m pytest -q -rs`:

```
111 passed in 62.07s
```

- **111 passed, 0 skipped.** All live tests ran: the 3 live Ollama tests (`test_ollama.py`), the live
  Qdrant round-trip (`test_qdrant_live.py`), the live document-ingestion round-trip
  (`test_ingestion_live.py`), the live RAG round-trip (`test_rag_live.py`) and the live upload
  round-trip (`test_upload_live.py::test_upload_ingestion_roundtrip`).
- The 25 new Task 011 tests: `test_uploads.py` 14 (unit — 9 validation + 5 for the size-limit hardening),
  `test_documents_api.py` +10 (upload section), `test_upload_live.py` 1 (live). The count rose from 104 to
  111 when the **upload size-limit hardening** was added (bounded chunked read; see §2 and the Task 011
  report §11).
- `ruff check app tests` → **All checks passed!** Frontend `npm run lint` / `npx tsc --noEmit` unchanged
  by this task (backend-only change).

Live manual verification (Task 011, via the running API on `127.0.0.1:8010` — port 8000 was occupied by
an unrelated local container): `POST /documents/upload` (a Markdown file) → **201**
`{'document_id': 'upload-manual-1', 'chunks': 1, ...}`; `POST /vector/search` → top hit
`document_id=upload-manual-1 filename=notes.md`; oversize body → **413**; disallowed content type →
**415**; empty file → **422**; undecodable bytes → **422**; `DELETE /documents/upload-manual-1` →
`{"deleted": 1}`; searching again → 0 hits. After cleanup `agentforge_chunks` held **0** points
(`points_count=0`, status green) and no leftover test collections existed.

### Live run — Task 010, 2026-12-27 (all services up)

`services/api`, command `.\.venv\Scripts\python.exe -m pytest -q -rs`:

```
86 passed in 50.68s
```

- **86 passed, 0 skipped** (after the Task 010B prompt-hardening test was added; the pre-hardening run was
  85 passed in 59.29s). All live tests ran: the 3 live Ollama tests (`test_ollama.py`), the live
  Qdrant round-trip (`test_qdrant_live.py`), the live document-ingestion round-trip
  (`test_ingestion_live.py`) and the live RAG round-trip
  (`test_rag_live.py::test_rag_roundtrip`).
- The 19 new Task 010 tests: `test_retrieval.py` 7, `test_rag.py` 5 (including the prompt-injection
  test), `test_chat_api.py` 6, `test_rag_live.py` 1.
- `ruff check app tests` → **All checks passed!** Frontend `npm run lint` / `npx tsc --noEmit` unchanged
  by this task (backend-only change).

Live manual verification (Task 010, via the running API on `127.0.0.1:8010` — port 8000 was occupied by
an unrelated local container): `POST /documents/ingest` → `document_id=rag-manual-1 chunks=2`;
`POST /chat/ask` → `model=qwen2.5:3b-instruct sources=2`, top citation `document_id=rag-manual-1
chunk_index=0 score=0.6851`; the answer was grounded (`"Cats are small domesticated felines kept as
pets. This information is directly provided in the first context passage."`). `DELETE
/documents/rag-manual-1` → `{"deleted":2}`; asking again against the now-empty knowledge base returned
`sources=0` and the fixed no-context answer; a whitespace-only question → HTTP 422. After cleanup
`agentforge_chunks` held **0** points (`points_count=0`, status green). Server stopped.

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

Task 010 unit tests assert, via a mocked transport: question embedding + ranked-hit mapping with
reserved payload keys stripped into `metadata`, `top_k` honoured as the search limit, the settings
default used when `top_k` is omitted, the optional `document_id` filter, empty-question and invalid
`top_k` `ValueError`s, and the no-hits empty list (retrieval); answer text + citations from the
retrieved chunks, the system instruction and numbered context carried into the prompt, the configured
temperature, the model **not** being called when there is no context, and empty-question rejection
(RAG); and the `/chat/ask` status codes (200/422/503) including whitespace-only and out-of-range
`top_k` (chat API).

Task 011 unit tests assert, with no live service: MIME normalisation (parameters stripped, lowercased,
missing → `""`); `extract_text` accepting valid UTF-8 and every configured type; and fail-closed
rejection with the right status — oversize → 413, disallowed/missing MIME → 415, empty/undecodable →
422. The `/documents/upload` API tests (a stub service) assert 201 + ingestion, JSON metadata merged
with the filename, 422 on invalid/non-object metadata JSON, and 413/415/422 for oversize/disallowed/
empty uploads plus 503 when the backend fails.

Startup resilience check (Task 008, Qdrant unreachable): the lifespan logged
`WARNING app.main Qdrant unavailable at startup; collection not ensured: Qdrant request failed: All connection attempts failed`
and still initialised the app (`STARTUP_OK`).

Historical reference (Task 005, 2026-12-14): `pytest -q` → **15 passed, 0 skipped**, with live chat
(`"pong"`) and embeddings (768 floats, L2 norm ≈ 1.0) verified manually and a hand-run 768-dim cosine
Qdrant round-trip.

## 8. Known limitations (honest)

- **Async ingestion covers URL and GitHub only** — `POST /jobs/ingest/url` and `POST /jobs/ingest/github`
  queue a job on Redis; **direct text** (`/documents/ingest`) and **uploaded files**
  (`/documents/upload`) remain **synchronous** (uploaded bytes and raw text are deliberately not sent
  through Redis, so job arguments stay small). Ingestion *sources*: `POST /documents/github` (public
  GitHub repository, Task 013), `POST /documents/url` (single documentation URL, Task 012),
  `POST /documents/upload` (text-like file, Task 011) and `POST /documents/ingest` (raw text, Task 009);
  text can also be submitted directly to `/vector/points`. The **ARQ worker is a separate process** — the
  API does not start it, and Docker Compose does not either; a queued job does not run until a worker is
  running.
- **GitHub ingestion is synchronous, single-request and bounded** — `POST /documents/github` lists a
  repository, fetches and ingests up to `GITHUB_MAX_FILES` (default 200) supported files in one request;
  a repository with more files than the cap drops the extras at the cap, reported via
  `limit_reached`/`files_excluded`, never silently. If GitHub itself reports the recursive tree as
  **truncated** (too large to list completely) the request is **refused with 502** rather than ingesting
  incomplete knowledge. There is no batching, progress reporting, retry or background job.
- **GitHub ingestion is text/code by extension only** — selection is by file extension
  (`GITHUB_ALLOWED_EXTENSIONS`) plus an excluded-directory denylist (`GITHUB_EXCLUDED_DIRS`) and a
  lockfile denylist; there is no language-aware parsing, no PDF/DOCX/Office or image handling, and
  binary/empty/oversize files are **skipped** (not fatal) with a reason. Only regular-file blobs
  (`mode` `100644`/`100755`) are read — symlinks (`120000`) and submodules (`160000`) are never followed.
- **GitHub ingestion is unauthenticated by default** — public repositories need no token, but the
  unauthenticated REST API is rate-limited (~60 requests/hour), which surfaces as **503**; setting the
  optional `GITHUB_TOKEN` raises the limit. Only the configured GitHub hosts (`GITHUB_API_BASE`,
  `GITHUB_RAW_BASE`) are contacted — the user never chooses the fetched host.
- **GitHub ingestion metrics are per-request** — `files_processed`/`files_skipped`/`files_failed` count
  this request only; re-ingesting the same repo/ref **replaces** each file's chunks (deterministic,
  repository-scoped, **commit-free** `github:<owner>/<repo>:<path>` ids — latest-state identity; the commit
  SHA lives in metadata, not the id) rather than duplicating them, so a file is always deleted by its own
  document id. Replacement is **failure-safe** (old chunks are removed only after the new content is
  written), so a failed re-ingest never destroys the previously valid document. After a **complete** listing,
  files the commit removed or renamed away are **pruned** (scoped to the repository and ingested subpath; a
  capped `limit_reached` listing is never pruned) so they do not linger as stale results.
- **URL ingestion is a single page, synchronously fetched** — `POST /documents/url` fetches exactly one
  URL per request (no crawl/sitemap/recursion) and embeds the extracted text chunk-by-chunk in the request
  (no batching/progress/retry). A rejected or oversized fetch writes nothing to Qdrant. Only text-like
  content types are accepted (`FETCH_ALLOWED_MIME` default `text/plain,text/markdown,text/html,
  application/xhtml+xml`); PDFs, images, JS-rendered pages and other binaries are rejected (**415**) — no
  browser/JS execution, no PDF parsing.
- **URL ingestion SSRF posture** — content is fetched over plain HTTP(S) via a **dedicated, non-keep-alive
  fetch client** with `follow_redirects=False` and every hop re-validated; DNS is resolved and **all**
  addresses must be public. The connection is **pinned to the validated IP** (the request URL uses the
  validated address as its host, so the transport performs no second DNS lookup — closing the classic
  TOCTOU/resolver-rebinding window), while the original hostname is preserved as the **`Host`** header and
  TLS **SNI** so certificate verification is unchanged. It does not proxy egress and does not enforce a
  per-host allowlist. The response size cap (`FETCH_MAX_BYTES`, default 2 000 000) is enforced while
  streaming. See `docs/TASK_012_REPORT.md` §3a.
- **URL fetch has no live integration test** — the Task 012 tests mock both the network and DNS (no live
  public website is contacted); the endpoint was verified live only by the manual example.com run.
- **Uploads are text-like only** — the allowlist is `text/plain`, `text/markdown`, `text/csv`; PDF/DOCX/
  Office or any binary format is rejected (415) until a parser dependency is separately approved. The whole
  body is read into memory before validation (bounded by `UPLOAD_MAX_BYTES`, default 2 000 000 bytes).
- **Upload ingestion is synchronous and single-request** — like `/documents/ingest`, the uploaded text is
  embedded chunk-by-chunk in the request; there is no batching, progress reporting or retry. Size is checked
  before embedding, so a rejected upload writes nothing to Qdrant.
- **Ingestion is synchronous and single-request** — a large document is embedded chunk-by-chunk in the
  request; there is no batching, progress reporting or retry. On failure the already-stored chunks of
  that document are rolled back best-effort (a rollback that itself fails is logged, not raised).
- **Document deletion counts first, then deletes** — Qdrant's delete reports completion, not an affected
  count, so `delete_by_metadata` counts matching points before deleting to return a truthful number.
- **RAG is single-shot and non-streaming** — `POST /chat/ask` retrieves once (top-k) and calls the chat
  model once; there is no re-querying, reranking, hybrid/keyword search, multi-hop or streaming. The
  answer quality is bounded by the small local `qwen2.5:3b-instruct` model and by retrieval quality.
- **Citations are whole-chunk references, not answer spans** — each returned source is a retrieved chunk
  (document id, chunk index, score, point id, metadata); the model is instructed never to invent
  citations, but the service does not verify that a specific sentence came from a specific chunk.
- **The relevance floor is a heuristic, not a relevance model** (Task 018) — retrieval drops chunks
  scoring below `RAG_MIN_SCORE` (default `0.3`; `0.0` disables), so an unrelated question whose nearest
  chunks are all weak falls through to the honest insufficient-context reply (`NO_CONTEXT_ANSWER`, empty
  `sources`, model not called). It is a single global cosine cutoff: it may still admit a weakly-relevant
  chunk, or (on a dense, topically-uniform corpus) reject a genuine but low-scoring one, and it is not
  tuned per corpus. Above the floor, the `top_k` nearest chunks are still passed as context. There is no
  reranking, hybrid/keyword search or query rewriting.
- **No cross-document de-duplication or citation dedup** — overlapping chunks of the same document can
  appear as separate sources when they all clear the relevance floor.
- `/health/ready` checks **Ollama, Qdrant and Redis** (each with a 5 s timeout, per-dependency status under
  `checks`, 503 if any is unavailable); the Qdrant probe reuses `QdrantClient.is_ready()` and the Redis
  probe pings the ARQ pool. **Task 019** adds an **optional** Postgres check (a `SELECT 1` reachability
  probe) that is reported **only when `DATABASE_URL` is configured** — when it is unset no `postgres` key
  appears, so the probe shape is unchanged for the default install. The check confirms reachability only
  (not that the schema matches the models).
- Readiness is **probe-based, not deep**: the Ollama check hits `/api/version` (live process, not a model
  call) and the Qdrant check hits `/readyz` (store reachable) — neither verifies that a specific model is
  pulled or that the target collection exists, so a reachable-but-unconfigured dependency still reports ok.
  The Redis check confirms the **broker is reachable** (jobs can be enqueued); it does **not** verify that
  an ARQ **worker** is running, so readiness can be green while submitted jobs sit `queued`. Worker
  availability is a separate concern and is not conflated with Redis availability.
- **Job status lives only in Redis (ARQ's result store) at runtime** — a finished job stays
  pollable for `JOB_RESULT_RETENTION_SECONDS` (default 1 h) and then returns `404`; there is **no
  cancellation, progress reporting or long-term job history**. Delivery is **at-least-once**, not
  exactly-once: a worker crash mid-job can re-run it, so a job is re-entrant by design (deterministic
  document ids make a re-run replace, not duplicate, a document). No multi-step pipelines, no job
  priorities, no scheduled jobs. **Task 019** added an `ingestion_jobs` Postgres table and a
  transactional repository for it, but **nothing writes to it yet** — the durable job history the table
  enables is not wired into the queue/worker path, so this limitation stands until a following task
  records jobs. Likewise, document metadata still lives **only** in Qdrant payloads at runtime; the
  `documents` table and its repository exist but are **not yet written to**.
- **The dedupe id is deterministic, not a lock** — re-submitting the *same* source+arguments while its job
  or result still exists is deduplicated (the response says `deduplicated: true`), but once the result
  expires a later identical submission starts a fresh job; dedupe is best-effort, not a mutex.
- No authentication; API binds `0.0.0.0` in the default config (dev-only).
- No Dockerfiles / application containers (planned for a later phase).
- Chat was validated with a short prompt only; long-context and streaming behaviour are untested.
- The chunker packs words (whitespace-delimited); very long single tokens are kept whole rather than
  split, so an over-long unbroken token can exceed `CHUNK_SIZE`.
- **The frontend has no automated test** — Tasks 016 and 017 were checked by lint, type-check and a
  production build, then **verified live** (Task 016 review: text/upload/URL/GitHub + job polling against
  the real API on `127.0.0.1:8001`; Task 017: the `ask()` call — relevant-context answer + citation,
  no-context path, `422` and network-failure paths). Because the repo has **no frontend test framework**,
  the interaction logic is covered by inspection and the live runs, **not** by an automated test. The UI
  offers ingestion for four sources plus a Search / Ask surface, but covers **only** the endpoints that
  already exist — no source catalogue, no job history/cancellation, no streaming answers, no chat
  history/multi-turn, no client-side persistence and no `document_id`/`top_k` filter control in the Ask
  form.
- **The Ask UI renders whole-chunk citations** — the sources list shows exactly what `POST /chat/ask`
  returns (document id, chunk index, score, point id, primitive metadata); the UI never invents or edits a
  citation. A source whose `document_id`/`chunk_index` is `null` is shown as `—` (not fabricated), and
  non-primitive metadata values are omitted. The Ask form sends no optional `top_k`/`document_id` filter
  (the backend defaults are used). Like the rest of the frontend, it has no automated test.
- **`DELETE /documents/{document_id}` cannot address an id containing `/`** — a GitHub file id
  (`github:<owner>/<repo>:<path>`) contains a slash, so the path route 404s; deleting such a document
  requires removing its points directly (as was done for the review's test data). The Task 016 frontend
  never calls delete, so the UI is unaffected. (Backend, Task 009/013 origin — out of Task 016 scope.)
- **An upstream-4xx URL surfaces as a generic `failed` job** — `POST /jobs/ingest/url` for a URL that
  answers 404 is retried (`url_fetch` maps any non-2xx to 502, which the worker retries) and ends `failed`
  with the sanitised `error: "job failed"` rather than a specific reason. The frontend renders the `Failed`
  state correctly; the message is backend (Task 015) behaviour, out of Task 016 scope.

## 9. Current blockers

None blocking. **Task 020** (PostgreSQL metadata integration — the best-effort `MetadataRecorder` wired
into ingestion, the document routes, the job endpoints and the ARQ worker) is **implemented, tested and
documented, but NOT committed or pushed** (owner review pending); it is present as uncommitted working-tree
changes on top of `050d5ed`. **Task 019** (the PostgreSQL metadata foundation) is **implemented, tested,
reviewed, committed and pushed** (`d1b9fca` feature + `050d5ed` docs). **Task 018** (RAG retrieval quality audit: a deterministic evaluation
`services/api/tests/test_retrieval_quality.py`, a configurable relevance floor
`Settings.rag_min_score` applied in `RetrievalService._apply_relevance_floor`, three regression tests in
`services/api/tests/test_retrieval.py`, plus a docstring note in `rag.py`) is **implemented, validated,
committed and pushed** — backend `pytest` **335 passed, 0 skipped** (live stack up) and Ruff
`All checks passed!`; commits `7bf8395` (feature) + `3062d4a` (docs) on `origin/main`. **Task 017** (Search / Ask UI: the `ask()` client call
in `apps/web/lib/api.ts`, the `components/ask-form.tsx` surface and the `apps/web/app/page.tsx`
composition) is implemented, checked
(`npm run lint` + `npx tsc --noEmit` clean, `npm run build` succeeded) and **verified live** (the real
`ask()` driven against the API on `127.0.0.1:8001` — relevant-context answer + citation, no-context path,
`422` validation and network-failure paths), and is now **committed and pushed** (`bd2467b` feature +
`ae9af7c` docs; remote HEAD `ae9af7c`). **Task 016**
(frontend ingestion + job-status UI: a typed API client `apps/web/lib/api.ts`, a job-polling hook
`apps/web/lib/use-job-poll.ts`, an ingestion form `apps/web/components/ingest-form.tsx` and a job-status
panel `apps/web/components/job-status.tsx`, composed into `apps/web/app/page.tsx`) is implemented, checked
(`npm run lint` + `npx tsc --noEmit` clean, `npm run build` succeeded) and **verified live** (Task 016
review — all four sources + job polling exercised end to end against the real API on `127.0.0.1:8001`; every
contract matched, **no frontend defect found**), and is now **committed and pushed** (`898263b` feature +
`603b0f9` docs; remote HEAD `603b0f9`). **Task 015** (asynchronous ingestion via ARQ/Redis: a dedicated worker `app/worker.py`, the
shared `app/services/ingest_tasks.py` composition, the `/jobs/*` submit + status endpoints
(`app/services/queue.py`, `app/routers/jobs.py`), a Redis readiness check, the deterministic dedupe job id
and the `arq`+`redis` dependency; code + tests + docs, plus the Windows `localhost`→`127.0.0.1` Redis
default fix, and a post-implementation reliability review that fixed a zero-progress GitHub
false-`complete` and added 4 regression tests)
is complete and verified **live** (319 passed, 0 skipped, plus a real end-to-end job run; **323 passed**
after the reliability review) and **published** (`17e985a` feature + `3036cdf` docs; HEAD `3036cdf`).
**Task 014** (Qdrant readiness integrated into `GET /health/ready` — the readiness probe now
checks Ollama **and** Qdrant with a per-dependency status and a bounded 5 s timeout, reusing
`QdrantClient.is_ready`; `/health` stays a dependency-free liveness probe; code + tests + docs)
is complete, verified live (289 passed, 0 skipped) and **published** (`d563635` feature + `13a7709` docs).
**Task 013** (GitHub repository ingestion source: `POST /documents/github` +
`app/services/github_fetch.py` with strict reference parsing, ref→SHA resolution, tree listing + file
selection and guarded per-file fetch reusing the Task 012 SSRF guard; code + tests + docs, plus a
reliability/security review that fixed failure-safe replacement, id scoping and truncated-tree handling,
and a versioning/identity review that switched to commit-free latest-state document ids and added
removed/renamed-file pruning)
is complete, verified live (282 passed, 0 skipped) and **published** (`ab5b8b8` feature + `92cfd74` docs).
**Task 012** (URL ingestion source: `POST /documents/url` + SSRF guard + connection pinning + streaming size
cap) is complete, verified live (186 passed, 0 skipped) and **published** (`d35efa7` feature + `d95b0d0`
docs).
**Task 011** (file-upload ingestion source: `POST /documents/upload` + fail-closed upload policy + bounded
size-limit hardening) is complete, verified live, and **published** (`e8da3b0` feature + `c9fe25d` docs).
**Task 010** (retrieval + RAG + `/chat/ask`, incl. the Task 010B prompt hardening) is complete, verified
live, and **pushed** (`03ad032` feature + `7f44cab` docs). Task 009 (text chunking + document ingestion) is
complete, verified live, and **pushed** (`3d9ffb7` feature + `e271845` docs). `qwen3:14b` (~9.3 GB, not
approved) still occupies disk but was not touched.

## 10. What is implemented vs. tested vs. unverified (summary)

- **Implemented + Tested (live):** settings/config, lifespan HTTP client, health endpoints, Ollama chat
  and 768-dim embeddings, the Qdrant REST client, the vector store service, the `/vector/*` API, the
  startup collection bootstrap (Task 008A), the text chunker, the document ingestion service
  (chunk → embed → store with rollback) and the `/documents/*` API (Task 009), the retrieval service,
  the RAG service and the `/chat/ask` API (grounded answer + citations) (Task 010), and — from Task 011 —
  the fail-closed upload validation (bounded chunked read `read_bounded` + MIME policy + UTF-8 decode,
  `app/services/uploads.py`) and the `POST /documents/upload` API, all exercised against the real stack.
  **Task 012** adds the SSRF guard + URL fetch/extraction (`app/services/url_fetch.py`, unit-tested with
  mocked network/DNS) with the connection **pinned to the validated IP** (hostname kept as `Host`/SNI) via a
  dedicated non-keep-alive fetch client (`app/clients.py`), and the `POST /documents/url` API (verified live
  against a real public page).
  **Task 013** adds the GitHub fetcher/selector (`app/services/github_fetch.py`, unit-tested with a mocked
  GitHub API + mocked DNS, reusing the same `url_fetch` SSRF guard and approved-host allowlist) and the
  `POST /documents/github` API (verified live against a real public repository by the live round-trip test).
  **Task 015** adds the Redis/ARQ pool (`app/clients.py`), the shared fetch→ingest composition
  (`app/services/ingest_tasks.py`), the ARQ worker + background jobs (`app/worker.py`), the queue wrapper
  (`app/services/queue.py`) and the `/jobs/*` API (`app/routers/jobs.py`) — the unit tests mock Redis/ARQ
  and the whole path was **verified live** with a real end-to-end job; `/health/ready` now also probes Redis.
- **Implemented + verified live (frontend, Task 016):** a typed backend API client (`apps/web/lib/api.ts`)
  over the four synchronous sources and the two async job endpoints + `GET /jobs/{job_id}`, an ingestion
  form (paste text / file / URL / GitHub) with client-side validation and inline feedback, and a job-status
  panel + 2 s polling hook (`lib/use-job-poll.ts`) that stops on terminal/404/error/unmount. Verified by
  `npm run lint` + `npx tsc --noEmit` + `npm run build`, and **end to end against the real backend** (Task
  016 review — text/upload 201, URL/GitHub 202 → job `complete`, 404/422 error-body parsing); there is
  **no** automated frontend test (no framework in the repo).
- **Implemented + verified live (frontend, Task 017):** the Search / Ask surface. The shared client gains
  `ask(question, signal?)` (typed `AskResponse`/`AnswerSource`, `POST /chat/ask`, a long 120 s budget for
  local CPU generation), and `components/ask-form.tsx` turns a natural-language question into a grounded
  answer plus its citations (document id, chunk index, score, point id, primitive metadata), with
  empty-question validation, a loading/disabled submit, an honest no-context message, inline errors and
  `AbortController` cancellation (a stale answer can never overwrite a newer one). Verified by
  `npm run lint` + `npx tsc --noEmit` + `npm run build`, and **against the real backend** (the real `ask()`
  run against the API on `127.0.0.1:8001` — relevant-context answer + citation, no-context path, `422`
  validation, network-failure `status 0`); no backend behaviour changed and there is still **no** automated
  frontend test.
- **Implemented + Tested (Task 018):** a configurable **relevance floor** in the retrieval path
  (`Settings.rag_min_score`, default `0.3`, `0.0` disables) applied by
  `RetrievalService._apply_relevance_floor`, so chunks scoring below the floor are dropped before they can
  ground an answer — fixing the "no relevance gate" defect and making the honest insufficient-context
  reply reachable. Covered by the deterministic evaluation
  (`services/api/tests/test_retrieval_quality.py`, which contrasts the `0.0` baseline with the `0.3`
  floor) and three regression tests in `services/api/tests/test_retrieval.py`; the full backend suite is
  **335 passed, 0 skipped** (live) and Ruff is clean. No API-contract, dependency or integration change.
- **Implemented + Tested, and now wired in (Tasks 019 + 020):** the PostgreSQL metadata layer. **Task 019**
  built the foundation — an optional/opt-in async engine + session lifecycle (`app/db.py`:
  `create_db_engine`, `create_session_factory`, `get_db_engine`, `get_session_factory`, `init_models`,
  `ping_database`), the `documents` + `ingestion_jobs` SQLAlchemy models (`app/models.py`, no embeddings —
  Qdrant stays the vector store), a transactional `MetadataStore` repository (`app/services/metadata.py`),
  the lifespan create/bootstrap/dispose wiring (`app/main.py`), and an **optional** `postgres` readiness
  check that is only reported when `Settings.database_url` is configured (`app/routers/health.py`).
  **Task 020** adds the best-effort `MetadataRecorder` and wires it into ingestion and jobs: the
  `IngestionService` records a document row (`source_type`/`source_uri`/`status`/`chunk_count`) after its
  chunks are in Qdrant and deletes the row after its vectors are gone; the `/documents/*` routes tag the
  provenance; the `/jobs/*` submit handlers record a `queued` row for a new job; and the worker mirrors
  `running` → `complete`/`failed`. The recorder is a no-op when PostgreSQL is unconfigured and never fails
  an ingestion/job/request; consistency is **eventual**, never atomic. Covered by
  `services/api/tests/test_metadata.py` (Task 019) and `services/api/tests/test_metadata_integration.py`
  (Task 020: 20 fake-store unit tests always run; live-Postgres tests run only with
  `AGENTFORGE_TEST_DATABASE_URL`) plus 4 readiness-branch tests in `services/api/tests/test_health.py`.
  Backend suite **358 passed, 18 skipped** with no test DSN and **368 passed, 8 skipped** against the live
  Postgres DSN (live stack up); Ruff clean. Live Postgres **16.14** connectivity, schema, CRUD,
  transaction/rollback and the ingest/replace/delete + job-lifecycle round-trips were verified. The engine
  defaults to **unset** (no `.env`), so an installation without `DATABASE_URL` behaves exactly as before;
  there is still **no Qdrant→Postgres backfill** (deferred).
- **Verified manually (Task 005):** Qdrant 768-dim cosine create/insert/search over REST (now also
  implemented in code and re-verified end to end).
- **Not implemented:** multi-page crawling, PDF/DOCX ingestion, reranking / hybrid retrieval, streaming
  answers, agents, job cancellation/progress, chat history/multi-turn, and async ingestion for
  text/upload (only URL and GitHub are queued). The PostgreSQL metadata layer is now **wired into
  ingestion and jobs** (Task 020) but there is **no backfill** of documents already in Qdrant, **no
  read-only document catalogue endpoint** (no consumer yet — see §10 goal D in
  `docs/TASK_020_REPORT.md`), and schema evolution is additive (`create_all`) with Alembic deliberately
  deferred until the schema must change in place.

## 11. Git & remote status

| Item | Value |
|---|---|
| Branch | `main` (tracks `origin/main`) |
| Foundation commit | `93113460a8e27b6427435cc1ac8cfc56b6c629e0` (`chore: initialise AgentForge project foundation`) |
| Handover commit | `81f55454613bd1c8e402f80de6cbf945f57f712c` (`docs: update AgentForge project handover and task history`) |
| Vector-store docs commit | `dd397c62ca0fce7af6f8c8d2eeda0322cf13b5d4` (`docs: record verified Qdrant implementation`) |
| Ingestion commit | `3d9ffb7a1287d025fbf0663ab5a5893a34a8e06a` (`feat(api): add text chunking and /documents endpoints`) |
| Ingestion docs commit | `e271845af543a8203f62e5a0368cb2508aa3ed39` (`docs: record verified document ingestion implementation`) |
| RAG commit | `03ad032c21929f9c5423b4a4517d867a680beb01` (`feat(api): add retrieval and RAG question answering`) |
| RAG docs commit | `7f44cabe6cbeb5e4b00cf03ad96082f6134480cc` (`docs: record verified RAG implementation`) |
| Upload commit | `e8da3b0` (`feat(api): add validated file upload ingestion`) |
| Upload docs commit | `c9fe25d0cd0df95dac653eb2fc0220769387e7a4` (`docs: record Task 011 upload ingestion and security review`) |
| URL commit | `d35efa7` (`feat(api): add SSRF-safe URL document ingestion`) |
| URL docs commit | `d95b0d0ed813addd28316724c4ecd96c8d553e92` (`docs: record Task 012 URL ingestion and SSRF hardening`) |
| GitHub commit | `ab5b8b8` (`feat(api): add GitHub repository ingestion`) |
| GitHub docs commit | `92cfd741e748e6f8e25f1e64ad6bf833aa284d45` (`docs: record Task 013 GitHub ingestion and versioning`) |
| Readiness commit | `d563635` (`feat(api): include Qdrant in readiness checks`) |
| Readiness docs commit | `13a7709` (`docs: record Task 014 readiness integration`) |
| Jobs commit | `17e985a` (`feat(api): add asynchronous ingestion jobs`) |
| Jobs docs commit | `3036cdf` (`docs: record Task 015 reliability review`) |
| Jobs publication commit | `0e11be9` (`docs: record Task 015 publication state`) |
| Frontend ingestion commit | `898263b` (`feat(web): add document ingestion and job tracking`) |
| Frontend ingestion docs commit | `603b0f9` (`docs: record Task 016 integration review`) |
| Search / Ask commit | `bd2467b` (`feat(web): add grounded search and ask interface`) |
| Search / Ask docs commit | `ae9af7c` (`docs: record Task 017 RAG integration review`) |
| Task 017 publication sync commit | `2818088` (`docs: record Task 017 publication state`) |
| Task 018 feature commit | `7bf8395` (`feat(rag): add configurable retrieval relevance threshold`) |
| Task 018 docs commit | `3062d4a` (`docs: record Task 018 retrieval quality evaluation`) |
| Task 018 publication sync commit | `554c9f9` (`docs: record Task 018 publication state`) |
| Task 019 feature commit | `d1b9fca` (`feat(db): add PostgreSQL metadata foundation`) |
| Task 019 docs commit | `050d5ed` (`docs: record Task 019 metadata foundation`) |
| Remote | `origin` → `https://github.com/groot34/agentforge` (public) |
| Remote HEAD | `050d5ed` — local `main` is **in sync** with `origin/main` (0 ahead / 0 behind) |
| Working tree | **dirty — Task 020 uncommitted** (owner review pending): the Task 020 implementation + tests + docs are present as uncommitted working-tree changes on top of `050d5ed`; nothing has been staged, committed or pushed |

The Task 008/008A/008D commits, the **Task 009** feature (`3d9ffb7`) + docs (`e271845`) commits, the
**Task 010** feature (`03ad032`) + docs (`7f44cab`) commits, the **Task 011** feature (`e8da3b0`) + docs
(`c9fe25d`) commits, the **Task 012** feature (`d35efa7`) + docs (`d95b0d0`) commits, the **Task 013**
feature (`ab5b8b8`) + docs (`92cfd74`) commits, and the **Task 014** feature (`d563635`) + docs
(`13a7709`) commits are **pushed** to `origin/main`. **Task 015** (asynchronous ingestion via ARQ/Redis —
the worker `app/worker.py`, the shared composition `app/services/ingest_tasks.py`, the queue wrapper
`app/services/queue.py`, the `/jobs/*` API `app/routers/jobs.py`, the Redis/ARQ pool in `app/clients.py`,
the Redis readiness check, the config/job settings, the `arq`+`redis` dependency, plus the
`localhost`→`127.0.0.1` Redis default fix and the post-implementation reliability review that fixed a
zero-progress GitHub false-`complete`) is implemented, verified **live** (323 passed, 0 skipped after the
review + a real end-to-end job) and **published** (`17e985a` feature + `3036cdf` + `0e11be9` docs). **Task 016** (frontend
ingestion + job-status UI — `apps/web/lib/api.ts`, `apps/web/lib/use-job-poll.ts`,
`apps/web/components/ingest-form.tsx`, `apps/web/components/job-status.tsx`, plus edits to
`apps/web/app/page.tsx`, `apps/web/components/backend-status.tsx` and `README.md`) is implemented, checked
(lint + type-check + build clean) and **verified live** (Task 016 review — all four sources + job polling
exercised against the real API on `127.0.0.1:8001`), and is now **committed and pushed** (`898263b` feature
+ `603b0f9` docs). **Task 017** (Search / Ask UI — the `ask()` client call in `apps/web/lib/api.ts`, the
`apps/web/components/ask-form.tsx` surface, plus the `apps/web/app/page.tsx` composition and docs) is
implemented, checked (lint + type-check + build clean) and **verified live** (the real `ask()` run against
the API on `127.0.0.1:8001`), and is now **committed and pushed** (`bd2467b` feature + `ae9af7c` docs).
A follow-up `2818088` (`docs: record Task 017 publication state`) corrected the docs to record the
publication; it is on `origin/main`. **Task 018** (RAG retrieval quality audit — the relevance floor
`Settings.rag_min_score` + `RetrievalService._apply_relevance_floor`, the deterministic evaluation
`services/api/tests/test_retrieval_quality.py`, three regression tests, and a `README`/`DECISIONS`/docs
update) is **implemented, evaluated, reviewed, committed and pushed** (`7bf8395` feature + `3062d4a` docs;
335 passed, 0 skipped; Ruff clean). A follow-up `554c9f9` (`docs: record Task 018 publication state`) is
the last commit on `origin/main`. **Task 019** (PostgreSQL metadata layer — audit + foundation: the
optional async engine/session lifecycle `app/db.py`, the `documents`/`ingestion_jobs` models
`app/models.py`, the transactional `MetadataStore` `app/services/metadata.py`, the lifespan wiring, the
optional `postgres` readiness check, and `services/api/tests/test_metadata.py` + readiness tests, plus the
`sqlalchemy[asyncio]` 2.1.10 + `asyncpg` 0.32.0 dependencies) is **implemented, tested, reviewed,
committed and pushed** (`d1b9fca` feature + `050d5ed` docs) — 346 passed / 8 skipped with no test DSN,
354 passed / 0 skipped against the live Postgres DSN, Ruff clean, live Postgres 16.14 verified. At that
point the metadata store remained a **tested foundation, not yet wired into runtime ingestion** (no
backfill, no Alembic) — the wiring itself is Task 020. Remote HEAD is `050d5ed`; local `main` is **in
sync** with `origin/main` and the working tree was **clean** after publication. **Task 020** (PostgreSQL
metadata integration — the best-effort `MetadataRecorder` in `app/services/metadata.py`; the ingestion
wiring in `app/services/ingestion.py` + `app/routers/documents.py`; the queue/worker wiring in
`app/routers/jobs.py`, `app/worker.py` + `app/main.py`; `source_type`/`source_uri` plumbing in
`app/services/ingest_tasks.py`; and `services/api/tests/test_metadata_integration.py`) is **implemented,
tested and documented, but NOT committed and NOT pushed** — it is present only as uncommitted working-tree
changes on top of `050d5ed`, awaiting owner review (358 passed / 18 skipped with no test DSN; 368 passed /
8 skipped against the live Postgres DSN; Ruff clean).
