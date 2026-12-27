# AgentForge

An open-source, local-first AI knowledge and research platform. Ingests GitHub repositories, documentation URLs, and uploaded documents; indexes them into a local vector store; and answers questions with Retrieval-Augmented Generation (RAG) and autonomous AI agents — all running on your own hardware via Ollama. No API keys, no cloud bills.

## Status

**Phase 2 — Ingestion (in progress).** Phase 1 foundation is complete: monorepo scaffolded, infrastructure containers, FastAPI backend with health endpoints and direct Ollama integration, Next.js frontend shell. Both approved local models (`qwen2.5:3b-instruct`, `nomic-embed-text`) are installed and chat + 768-dim embeddings are verified end to end. Task 008 landed the first Phase 2 dependency: an asynchronous Qdrant vector-store layer (collection bootstrap, embed-upsert, semantic search, metadata retrieval, delete) exposed through the API. Task 009 added the first ingestion step — configurable text chunking plus a document-ingestion service (split → embed → store, with document-level delete) exposed at `POST /documents/ingest`. Task 010 closes the loop with an end-to-end RAG pipeline — a retrieval service and a grounded-generation RAG service, exposed at `POST /chat/ask`, returning an answer plus citations built from the chunks actually retrieved. Task 011 adds the first real ingestion *source*: a validated file-upload endpoint (`POST /documents/upload`) that accepts text/Markdown/CSV files, enforces a size + MIME policy, decodes the text and feeds it through the same ingestion pipeline. Task 012 adds a second source — a validated URL fetcher (`POST /documents/url`) that fetches a single documentation URL behind an SSRF guard, extracts readable text and feeds the same pipeline. Task 013 adds the third source — **GitHub repository ingestion** (`POST /documents/github`): it resolves a public repository ref to an immutable commit, lists the tree over the GitHub REST API, selects text/code files with a configurable extension allowlist (plus excluded-directory and lockfile denylists) and feeds each file through the same pipeline with per-file provenance metadata (repository, ref, commit, file path) under hard file-count / per-file / total-size caps. Task 014 wires the vector store into operations: `GET /health/ready` now probes **both** Ollama and Qdrant (per-dependency status, 503 if either is down) while `GET /health` stays a dependency-free liveness probe. Task 015 makes ingestion **asynchronous**: a dedicated ARQ worker on the existing Redis queues URL and GitHub-repository ingestion jobs (`POST /jobs/ingest/url`, `POST /jobs/ingest/github` → `202` + a job id) and a status endpoint (`GET /jobs/{job_id}`) reports `queued`/`running`/`complete`/`failed` without holding the HTTP request open; the existing synchronous `/documents/*` endpoints are unchanged and reused by the worker. Task 016 gives the backend a first product surface in the frontend: the Next.js app can ingest a URL, a GitHub repository, an uploaded file or pasted text and follow the queued URL/GitHub jobs live, through one typed API client (`apps/web/lib/api.ts`) and a polling job-status panel. Task 017 adds the **Ask** surface on top of the RAG backend: a question is sent to `POST /chat/ask` through the same client and the page shows the grounded answer plus the citations it was built from (document id, chunk index, score, point id, metadata), reports the honest "no relevant context" case, and cancels a stale request. Task 018 adds a **configurable retrieval relevance floor** (`RAG_MIN_SCORE`, default `0.3`): chunks scoring below it are discarded before they can ground an answer, so weak/noise matches no longer produce a confidently-cited answer and the honest insufficient-context reply is reachable. Task 019 audits the data architecture and lays the **foundation** of a PostgreSQL metadata layer: an optional async engine/session lifecycle (`app/db.py`), `documents` + `ingestion_jobs` models (`app/models.py`), a transactional `MetadataStore` repository (`app/services/metadata.py`) and an optional `postgres` readiness check — deliberately **not** storing embeddings (Qdrant remains the vector store) and **not yet wired into ingestion** (that wiring plus a backfill of existing Qdrant documents is the proposed next task). See `docs/PROJECT_STATE.md` for status and `docs/ROADMAP.md` for the plan.

## Engineering tracks

AgentForge develops on two parallel tracks:

- **AI application engineering** — RAG and advanced retrieval, LangChain/LangGraph, autonomous agents and tool calling, evaluation and observability, backend engineering and deployment. This is the phased roadmap in `docs/ROADMAP.md`.
- **AI model engineering** — PyTorch and Transformers, dataset preparation, training fundamentals, LoRA/QLoRA fine-tuning, and model evaluation and quantisation.

The model-engineering track is designed to run in **free, portable notebooks** (Google Colab, Kaggle) so it never depends on this machine's 4 GB GPU or on any paid or quota-limited resource; the local GPU is used only for what it can genuinely run.

## Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Windows 11 | — | Development OS |
| Python | 3.12.x | FastAPI backend |
| Node.js | 24.x | Next.js frontend |
| npm | 10.x | Ships with Node |
| Git | 2.x | Version control |
| Docker Desktop | 29.x | Must be **running** (WSL2 backend) |
| Docker Compose | v2.x+ | Infrastructure orchestration |
| Ollama | 0.34+ | **Native Windows install** — never in Docker (GPU access) |

Hardware reference (dev machine): i5-10300H, 16 GB RAM, GTX 1650 4 GB VRAM. Models are sized for this — see `docs/TECH_STACK.md`.

## Repository layout

```
AgentForge/
├── apps/
│   └── web/               # Next.js 16 + TypeScript + Tailwind v4 frontend
│       ├── app/           # page.tsx (landing + ingestion + ask UI), layout.tsx, globals.css
│       ├── components/    # backend-status, ingest-form, job-status, ask-form
│       └── lib/           # api.ts (typed backend client), use-job-poll.ts (job polling hook)
├── services/
│   └── api/               # FastAPI backend (Python 3.12)
│       ├── app/
│       │   ├── main.py        # App factory, CORS, routers, lifespan
│       │   ├── config.py      # Pydantic Settings (env-driven)
│       │   ├── db.py          # Optional Postgres async engine/session lifecycle (Task 019)
│       │   ├── models.py      # documents + ingestion_jobs models, no embeddings (Task 019)
│       │   ├── clients.py     # Shared httpx + Qdrant + Redis/ARQ pool lifecycle + deps
│       │   ├── worker.py      # ARQ worker settings + background ingestion jobs (Task 015)
│       │   ├── routers/health.py   # /health, /health/ready
│       │   ├── routers/vector.py   # /vector/* (upsert, search, retrieve, delete)
│       │   ├── routers/documents.py # /documents/* (ingest, upload, url, github, delete document)
│       │   ├── routers/jobs.py      # /jobs/* (async ingest submission + status, Task 015)
│       │   ├── routers/chat.py      # /chat/ask (RAG question answering)
│       │   ├── services/ollama.py       # Direct Ollama HTTP integration
│       │   ├── services/qdrant.py       # Thin Qdrant REST client
│       │   ├── services/vector_store.py # Embed (Ollama) + store/search (Qdrant)
│       │   ├── services/chunking.py     # Pure text chunker (size + overlap)
│       │   ├── services/ingestion.py    # Split → embed → store, with rollback
│       │   ├── services/ingest_tasks.py # Shared fetch→ingest composition (sync routes + worker)
│       │   ├── services/uploads.py      # Upload policy + UTF-8 text extraction
│       │   ├── services/url_fetch.py    # SSRF guard + URL fetch/extraction (HTML → text)
│       │   ├── services/github_fetch.py # GitHub repo parse/select/guarded fetch (reuses url_fetch)
│       │   ├── services/queue.py        # ARQ enqueue/status wrapper (dedupe + sanitised view)
│       │   ├── services/retrieval.py    # Embed question → retrieve chunks (no generation)
│       │   ├── services/rag.py          # Retrieve → controlled prompt → grounded answer + citations
│       │   └── services/metadata.py     # Transactional MetadataStore over the Postgres tables (Task 019)
│       └── tests/
├── infra/
│   ├── docker-compose.yml    # Qdrant + Postgres + Redis
│   └── .env                  # Local infra overrides (gitignored)
├── docs/                  # Architecture, roadmap, tech stack, guides
├── .env.example           # All environment variables documented
└── .gitignore
```

## Installation

### 1. Infrastructure (Docker)

```powershell
cd infra
copy ..\.env.example .env   # then edit values if needed
docker compose up -d
```

Services: Qdrant (`localhost:6333`), PostgreSQL (`localhost:15432`), Redis (`localhost:6379`). All bound to localhost only. Named volumes persist data.

> **Port note:** host port `15432` is used for Postgres because `5432` is occupied by a native Windows Postgres install and `55432` falls inside a Windows excluded port range on this machine. Override via `POSTGRES_PORT` in `infra/.env`.

### 2. Ollama (native Windows)

Install from <https://ollama.com/download> if missing. Then pull models:

```powershell
ollama pull qwen2.5:3b-instruct
ollama pull nomic-embed-text
ollama serve   # if not already running (usually auto-starts)
```

Verify: `curl http://localhost:11434/api/version`

### 3. Backend (FastAPI)

```powershell
cd services/api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .          # runtime deps
pip install pytest pytest-asyncio ruff   # dev tools (dev group isn't a pip extra)
copy .env.example .env    # optional; defaults work out of the box
uvicorn app.main:app --reload --port 8000
```

Health endpoints: `GET /health` (liveness — the process is up; it never contacts a dependency, so it stays 200 even when Ollama or Qdrant is down), `GET /health/ready` (readiness — probes **Ollama and Qdrant**; returns **503** if either is unavailable and reports a per-dependency status under `checks`). When the optional metadata store is configured (`DATABASE_URL` set), `/health/ready` **also** probes PostgreSQL under `checks["postgres"]`; when it is unset, no `postgres` key is reported and the response shape is unchanged (Task 019).

Vector endpoints (Task 008; require Qdrant running — see below):

- `POST /vector/points` — embed and store a text chunk (`text`, optional `metadata`, optional `point_id`); returns `{"point_id": ...}`.
- `POST /vector/search` — semantic search (`query`, optional `limit`); returns ranked hits with payloads.
- `GET /vector/points/{point_id}` — fetch a stored point's metadata.
- `DELETE /vector/points/{point_id}` — delete a stored point.

Document endpoints (Task 009; require Qdrant + Ollama running):

- `POST /documents/ingest` — chunk, embed and store a document (`text`, optional `document_id`, optional `metadata`); returns `{"document_id", "chunks", "point_ids"}`.
- `POST /documents/upload` — **file upload** (Task 011; `multipart/form-data`): one `file`, optional `document_id`, optional `metadata` (a JSON object string). The upload is validated (size + MIME allowlist) and decoded as UTF-8 before ingestion; oversize → **413**, disallowed/missing content type → **415**, empty/undecodable → **422**, invalid `metadata` JSON → **422**. A rejected upload writes nothing to Qdrant. Returns the same `{"document_id", "chunks", "point_ids"}` shape.
- `POST /documents/url` — **URL ingestion** (Task 012; JSON): `url` (required), optional `document_id`, optional `metadata`. The URL is fetched behind an **SSRF guard** (only `http`/`https`; no embedded credentials; DNS is resolved and **every** address must be public — loopback/private/link-local/multicast/reserved and `localhost`/`metadata.*` are rejected; auto-redirects are disabled and each redirect hop is re-validated). Only text-like responses are accepted and the body is streamed with a hard size cap. The extracted text (HTML is stripped to readable text) is ingested via the same pipeline; a rejected fetch writes nothing to Qdrant. Returns the same `{"document_id", "chunks", "point_ids"}` shape. Failures: invalid/scheme/credentials/blocked-host/non-public IP → **400**, oversize → **413**, unsupported content type → **415**, empty/undecodable → **422**, upstream error/timeout → **502**.
- `POST /documents/github` — **GitHub repository ingestion** (Task 013; JSON): `repository_url` (required — a public `https://github.com/<owner>/<repo>` URL, optionally `/tree/<ref>[/subpath]`, or the `<owner>/<repo>` shorthand), optional `document_id` (a per-file id **prefix**), optional `ref` (branch/tag/SHA, overriding any ref in the URL) and optional `metadata`. The repository reference is parsed strictly (https + `github.com` only, no credentials, no traversal) and the ref is resolved to an **immutable commit SHA**. Only the configured GitHub REST/raw hosts are contacted, every hop is validated and IP-pinned through the **Task 012 SSRF guard** (redirects re-validated), and the file tree plus each file body are read with a streaming size cap. Files are selected by a text/code **extension allowlist** (`GITHUB_ALLOWED_EXTENSIONS`) with an excluded-directory denylist (`GITHUB_EXCLUDED_DIRS`) and a lockfile denylist, and bounded by `GITHUB_MAX_FILES` / `GITHUB_MAX_FILE_BYTES` / `GITHUB_MAX_TOTAL_BYTES`. Each file becomes its own document with a **repository-scoped, commit-free** id (`<prefix>:<owner>/<repo>:<path>`, `<prefix>` = `document_id` else `github`) — **latest-state identity** — so files never mix and two repositories cannot collide, carrying authoritative provenance metadata (`source_type`, `repository_url`, `repository_owner`, `repository_name`, `repository_ref`, `repository_commit`, `file_path`). The commit SHA is stored in metadata, **not** in the id, so a newer commit's version of a file replaces the earlier content instead of accumulating a second, stale copy; re-ingesting the same repo/ref therefore replaces a file's chunks rather than duplicating them, and the replacement is **failure-safe** (old chunks are removed only after the new content is written, so a failed update never destroys a valid document). After a **complete** listing, files the commit removed or renamed away are **pruned** so their earlier chunks do not linger as stale search results (a capped `limit_reached` listing is never used for pruning, and a truncated tree is refused with 502). Returns **201** with a summary (`files_selected`, `files_processed`, `files_skipped`, `files_failed`, `files_excluded`, `total_chunks`, `limit_reached`) plus per-file `documents` / `skipped` / `failed` lists, so partial failures are explicit. Invalid reference/ref → **400**, repo/ref not found → **404**, rate limit → **503**, a truncated (too-large-to-list) tree or other upstream failure → **502**, oversize file → **413** (that file is skipped, not fatal).
- `DELETE /documents/{document_id}` — delete every chunk of a document; returns `{"document_id", "deleted"}`.

Chunking is configured with `CHUNK_SIZE` / `CHUNK_OVERLAP` (defaults 800/100 characters); chunks are
packed on word boundaries with trailing context carried forward, and each stored chunk carries
`document_id`, `chunk_index`, `chunk_count`, `text` plus any caller metadata. The Qdrant collection
(`QDRANT_COLLECTION`, default `agentforge_chunks`) is created idempotently at startup (768 dims, Cosine).
If Qdrant is down the API still starts; vector and document endpoints then return 503.

Chat endpoint (Task 010; require Qdrant + Ollama running):

- `POST /chat/ask` — Retrieval-Augmented Generation. Body: `question` (non-empty; whitespace-only is a 422), optional `top_k` (1–20, default `RAG_TOP_K`), optional `document_id`. Returns `{"answer", "sources", "model"}` where `sources` is a list of citations (`document_id`, `chunk_index`, `score`, `point_id`, `metadata`) built from the chunks actually retrieved — citations are never fabricated. When retrieval finds nothing, the model is **not** called and a fixed "insufficient context" answer is returned with an empty `sources` list.

Retrieval and generation live in `services/retrieval.py` and `services/rag.py`; the route handler only validates input and shapes the response. A provider failure (Ollama/Qdrant) surfaces as **503**.

Job endpoints (Task 015; require Redis running **and** a running ARQ worker — see below):

- `POST /jobs/ingest/url` — queue a **URL** ingestion job (`url` required, optional `document_id`, optional `metadata`). Returns **202** `{"job_id", "status": "queued", "deduplicated"}` immediately; nothing is fetched during the request. The request is validated before enqueue (a whitespace-only `url` is a 422). If Redis is unavailable → **503**.
- `POST /jobs/ingest/github` — queue a **GitHub repository** ingestion job (`repository_url` required, optional `ref`, optional `document_id` id-prefix, optional `metadata`). Same **202** shape.
- `GET /jobs/{job_id}` — poll a job. Returns `{"job_id", "status", "result", "error"}` where `status` is one of `queued`, `running`, `complete`, `failed`. `result` is a small summary on success (`complete`); `error` is a controlled, non-sensitive message on failure (never a traceback). An unknown or expired job id → **404**; Redis unavailable → **503**.

The job queue reuses the ingestion services, not a copy: submitting the same source twice produces the **same deterministic job id**, so a duplicate submission does not start a second ingestion while the first is still tracked (the response's `deduplicated` flag says so). Only **URL** and **GitHub** ingestion are queued — direct text and uploaded-file bytes are **not** sent through Redis (uploads stay synchronous), so job arguments stay small.

**Run the ARQ worker** (a second process, from `services/api`, alongside the API):

```powershell
cd services/api
.\.venv\Scripts\python.exe -m arq app.worker.WorkerSettings
```

Without a running worker, submitted jobs stay `queued` forever. The API and the worker share the same Redis queue (`JOB_QUEUE_NAME`, default `agentforge:jobs`) and the same settings.

### 4. Frontend (Next.js)

```powershell
cd apps\web
npm install
copy .env.example ..\..\.env.example  # reference only
# create .env.local with NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev
```

Open <http://localhost:3000>. The page has three parts:

- **Ingestion UI** (Task 016). Pick a method — **URL**, **GitHub repo**, **File upload** or **Paste text** —
  and submit. Text and files are indexed synchronously and report their `document_id` + chunk count inline;
  URL and GitHub ingests are queued as background jobs, and a **job-status panel** polls `GET /jobs/{job_id}`
  every 2 s showing `queued` → `running` → `complete`/`failed`, the result summary, or the safe failure
  reason (an expired/unknown job id is shown distinctly). Polling stops on a terminal state or when the
  component unmounts. All backend calls go through one typed client, `apps/web/lib/api.ts`, using
  `NEXT_PUBLIC_API_URL`; validation errors, FastAPI `4xx`/`5xx` `detail` messages and network/timeout
  failures are surfaced in the form rather than swallowed. (URL/GitHub jobs only advance while an ARQ worker
  is running — see the backend section.)
- **Ask your knowledge base** (Task 017). Type a natural-language question and submit; it is posted to
  `POST /chat/ask` through the same client and you get the **grounded answer** plus the **citations** it was
  built from — each source card shows its document id, chunk index, similarity score, point id and any
  available metadata. When the backend finds no relevant context the answer says so honestly and no
  citations are shown, and the UI never invents a source. An empty question is rejected client-side; a
  loading state disables the submit while the local model generates; errors (validation, timeout, backend
  down) are shown as text. A new question cancels the previous request, so a stale answer cannot overwrite a
  newer one. The answer and citations are rendered as plain text, so backend content is never interpreted as
  markup.
- **Header** — live API status (polls `/health` every 5 s).

## Environment configuration

All variables are documented in `.env.example` (root) and `services/api/.env.example`. Key ones:

- `OLLAMA_HOST`, `OLLAMA_CHAT_MODEL`, `OLLAMA_EMBED_MODEL`, `OLLAMA_EMBED_DIM` — Ollama connection + vector width
- `QDRANT_URL`, `QDRANT_COLLECTION`, `QDRANT_TIMEOUT_SECONDS` — API → Qdrant
- `CHUNK_SIZE`, `CHUNK_OVERLAP` — document chunking (overlap must be smaller than size)
- `UPLOAD_MAX_BYTES`, `UPLOAD_ALLOWED_MIME` — uploaded-file size limit and text-like MIME allowlist
- `FETCH_MAX_BYTES`, `FETCH_TIMEOUT_SECONDS`, `FETCH_MAX_REDIRECTS`, `FETCH_ALLOWED_SCHEMES`, `FETCH_ALLOWED_MIME` — URL fetch size cap (streamed), timeouts, redirect limit and scheme/content-type allowlists
- `GITHUB_TOKEN` (optional; public repos need none), `GITHUB_API_BASE`, `GITHUB_RAW_BASE`, `GITHUB_TIMEOUT_SECONDS`, `GITHUB_API_MAX_BYTES` — GitHub REST/raw endpoints, timeout and API-response cap (the token is a secret; never committed or logged)
- `GITHUB_MAX_FILES`, `GITHUB_MAX_FILE_BYTES`, `GITHUB_MAX_TOTAL_BYTES` — repository ingestion caps (file count, per-file size, total size)
- `GITHUB_ALLOWED_EXTENSIONS`, `GITHUB_EXCLUDED_DIRS` — allowed file extensions and excluded directory names
- `RAG_TOP_K`, `RAG_TEMPERATURE`, `RAG_MIN_SCORE` — chunks retrieved per question (1–20), answer temperature, and the relevance floor (cosine similarity below this is discarded before grounding; `0.0` disables it; default `0.3`)
- `REDIS_URL` — Redis (ARQ job-queue) broker URL; defaults to `redis://127.0.0.1:6379/0` (the default is IPv4 on purpose — on Windows `localhost` resolves to `::1` first and the connect hangs, see `docs/DECISIONS.md`)
- `JOB_QUEUE_NAME`, `JOB_TIMEOUT_SECONDS`, `JOB_RESULT_RETENTION_SECONDS`, `JOB_MAX_CONCURRENCY`, `JOB_MAX_TRIES`, `JOB_RETRY_DEFER_SECONDS`, `REDIS_CONNECT_TIMEOUT_SECONDS` — ARQ worker: queue name, per-job timeout, how long a finished job stays pollable, concurrency, bounded retry count/backoff and the Redis connect timeout
- `DATABASE_URL` (optional) — the PostgreSQL metadata store DSN (`postgresql+asyncpg://user:pass@host:port/db`). **Unset by default**: with it unset no engine is created, `/health/ready` reports no `postgres` key, and the app behaves exactly as before. Set it to enable the metadata layer (the schema is created additively at startup — never dropped). `DB_CONNECT_TIMEOUT_SECONDS` bounds the connect attempt.
- `API_PORT`, `API_LOG_LEVEL`, `CORS_ORIGINS` — backend
- `NEXT_PUBLIC_API_URL` — frontend → backend URL
- `POSTGRES_*`, `QDRANT_*`, `REDIS_*` — infrastructure ports/credentials

Never commit `.env` files — they are gitignored.

## Startup summary

| Component | Command | URL |
|---|---|---|
| Infra | `cd infra && docker compose up -d` | Qdrant :6333, PG :15432, Redis :6379 |
| API | `uvicorn app.main:app --reload` (in `services/api`) | http://localhost:8000 |
| Worker | `.\.venv\Scripts\python.exe -m arq app.worker.WorkerSettings` (in `services/api`) | — (consumes the Redis queue) |
| Web | `npm run dev` (in `apps/web`) | http://localhost:3000 |

## Testing

```powershell
cd services\api
.\.venv\Scripts\python -m pytest        # unit tests always run; live Ollama tests skip when models are absent
.\.venv\Scripts\python -m ruff check app tests
```

The suite runs in two groups. **Always run (no services needed):** health-endpoint tests, the Ollama
**unit** tests (`test_ollama_unit.py`), the Qdrant client unit tests (`test_qdrant_unit.py`), the
vector-store/API tests (`test_vector_store.py`, `test_vector_api.py`), the chunker tests
(`test_chunking.py`), the ingestion-service tests (`test_ingestion.py`), the document-API tests
(`test_documents_api.py`), the upload-policy unit tests (`test_uploads.py`), the URL-fetch/SSRF unit tests
(`test_url_fetch.py`), the URL-API tests (`test_documents_url_api.py`), the GitHub fetch/selection unit
tests (`test_github_fetch.py`), the GitHub-API tests (`test_documents_github_api.py`), the
retrieval-service tests (`test_retrieval.py`), the RAG-service tests (`test_rag.py`), the retrieval-quality
evaluation (`test_retrieval_quality.py`), the chat-API tests
(`test_chat_api.py`), the job-API tests (`test_jobs_api.py`), the worker tests (`test_worker.py`) and the
metadata tests (`test_metadata.py` — its schema unit tests always run; its repository CRUD/transaction
tests are **skipped** unless `AGENTFORGE_TEST_DATABASE_URL` points at a live PostgreSQL) — all
backed by `httpx.MockTransport` and, for the job tests, a **mocked Redis/ARQ** (the URL and GitHub tests
also mock DNS; no live website, GitHub API or Redis is contacted).
**Conditional:** the live Ollama integration tests (`test_ollama.py`) run when Ollama is reachable and
the models are pulled; the live vector round-trip (`test_qdrant_live.py`), the live document-ingestion
round-trip (`test_ingestion_live.py`), the live upload round-trip (`test_upload_live.py`), the live RAG
round-trip (`test_rag_live.py`) and the live GitHub round-trip (`test_github_live.py`) additionally need
Qdrant reachable. The live metadata repository tests (`test_metadata.py`) run when
`AGENTFORGE_TEST_DATABASE_URL` is set **and** that PostgreSQL is reachable. Otherwise they **skip** for
that honest reason.

Latest verified run (Task 019 PostgreSQL metadata layer): **346 passed, 8 skipped** with **no** test DSN
(the 8 skips are the live-Postgres repository tests), and **354 passed, 0 skipped** with
`AGENTFORGE_TEST_DATABASE_URL` pointing at the running `agentforge-postgres` container (PostgreSQL 16.14) —
live connectivity, schema, CRUD and transaction/rollback verified; Ruff clean. Latest verified live run
(Task 018 RAG retrieval-quality audit, Redis + Qdrant + Ollama up): **335
passed, 0 skipped** — including the new deterministic retrieval-quality evaluation and the live RAG
round-trip (which passed with the default relevance floor of `0.3`, confirming genuine retrieval is not
regressed). Earlier verified live run (Task 015 incl. its reliability review, Redis + Qdrant + Ollama up): **323
passed, 0 skipped** — the live Ollama tests, the live Qdrant round-trip, the live document-ingestion
round-trip, the live upload round-trip, the live RAG round-trip and the live GitHub round-trip all ran,
plus a real end-to-end job submission → worker execution → status check against the live Redis. Earlier
live run (Task 014, Qdrant +
Ollama up): **289 passed, 0 skipped**. Earlier live run (Task 013 incl. its
reliability/security and versioning reviews, same stack): **282 passed, 0 skipped**. Earlier live run
(Task 012, same stack):
**186 passed, 0 skipped**. Earlier live run (Task 011, same stack): **111 passed, 0 skipped**.
Earlier live run (Task 010, same stack): **86 passed, 0 skipped**.
Earlier live run (Task 009, same stack): **67 passed, 0 skipped**. Earlier live run (Task 008A, same
stack): **43 passed, 0 skipped**. Earlier, with services down (Task 008): **39 passed, 4 skipped** (the
live tests skipped for that honest reason).

### Frontend checks (Tasks 016–017)

```powershell
cd apps\web
npm run lint          # ESLint (eslint-config-next)
npx tsc --noEmit      # TypeScript strict type-check
npm run build         # production build (Next.js 16 / Turbopack)
```

Tasks 016 and 017 recorded: `npm run lint` clean, `npx tsc --noEmit` clean, `npm run build` succeeded
(route `/` prerendered static). There is **no frontend test framework**; adding one is a new dependency and
needs owner approval, so no frontend unit tests exist — the polling/error-handling logic was verified by
inspection and the type-checker, **not** by automated tests. Both tasks were then exercised against a live
backend on `127.0.0.1:8001` with the **actual** `apps/web/lib/api.ts` functions (compiled with `tsc` and run
under Node): the Task 016 review drove text ingest, file upload, a URL job and a GitHub job to a terminal
state and parsed `404`/`422` responses; the Task 017 review drove the `ask()` call — a relevant-context
question returned the grounded answer + a citation, a no-context question returned an empty `sources` list
with the fixed insufficient-context message, a whitespace-only question returned `422` and an unreachable
base URL returned `ApiError status 0` (see `docs/PROJECT_STATE.md` §7 and `docs/WORK_LOG.md`). The built app
was also started once (`next start`) and confirmed to render the ingestion UI (HTTP 200); the round-trip was
verified through the real client module rather than a headless browser, because no browser-automation
dependency was added (owner approval required).

## Troubleshooting

- **`docker compose up` fails on port bind** — another process owns the port. Check with `Get-NetTCPConnection -LocalPort <port> -State Listen`. Windows also reserves ranges (`netsh interface ipv4 show excludedportrange protocol=tcp`); pick ports outside them.
- **`/health/ready` returns 503** — a required dependency is down. The response body names it under `checks`: `"ollama": "unreachable"` (Ollama not running — start it with `ollama serve` or launch the app) and/or `"qdrant": "unavailable"` (Qdrant not running or not ready — `cd infra && docker compose up -d qdrant`). `GET /health` stays 200 regardless: it is a liveness probe and does not contact dependencies.
- **Ollama 404 on chat/embed** — model not pulled yet: `ollama pull <model>`.
- **Vector/document/chat endpoints return 503** — Qdrant is not running (or the collection could not be created). Start it: `cd infra && docker compose up -d qdrant`. Ingestion (`/documents/ingest`) also needs Ollama for embeddings, and `/chat/ask` needs Ollama for both embeddings and the chat model.
- **`POST /documents/upload` returns 413/415/422** — the file exceeded `UPLOAD_MAX_BYTES` (**413**), its content type is not in `UPLOAD_ALLOWED_MIME` (**415**), or it was empty, not valid UTF-8, or carried invalid `metadata` JSON (**422**). Only text-like types are accepted for now.
- **`POST /documents/url` returns 400/413/415/422/502** — the URL is invalid, uses a disallowed scheme, carries embedded credentials, points at a blocked host (`localhost`, `metadata.*`), or resolves to a **non-public** address (**400**); the body exceeded `FETCH_MAX_BYTES` (**413**); the content type is not in `FETCH_ALLOWED_MIME` (**415**); the page was empty/undecodable (**422**); or the upstream fetch failed/timed out/redirected too many times (**502**). Only `http`/`https` and text-like content are supported; private/loopback/link-local targets are never contacted by design.
- **`POST /documents/github` returns 400/404/413/502/503** — the `repository_url` is not a valid `github.com` repository URL / the `ref` is unsafe (**400**); the repository or ref does not exist (or is private) (**404**); a single file exceeded `GITHUB_MAX_FILE_BYTES` (**413** — that file is reported as skipped, the rest still process); GitHub was unreachable / returned an unexpected status / redirected too many times (**502**); or the unauthenticated API **rate limit** was hit (**503** — set `GITHUB_TOKEN` to raise it). Only `api.github.com` and `raw.githubusercontent.com` are ever contacted; no user-chosen host is fetched.
- **Jobs stay `queued` / `GET /jobs/{id}` returns 503** — a `queued` job that never advances means **no ARQ worker is running**: start one with `.\.venv\Scripts\python.exe -m arq app.worker.WorkerSettings` in `services/api`. A 503 on submission or status means Redis is unreachable — start it with `cd infra && docker compose up -d redis` and make sure `REDIS_URL` points at the Docker Redis (`redis://127.0.0.1:6379/0`; use `127.0.0.1`, not `localhost`, on Windows). A `404` just means the job id is unknown or its result has expired (results are kept for `JOB_RESULT_RETENTION_SECONDS`, default 1 h).
- **Slow responses** — expected with large models on GTX 1650. Use the recommended 3B chat model; see `docs/TECH_STACK.md`.
- **Out of memory** — 16 GB is tight with everything running. Stop unused containers (`docker compose stop`) when not needed.

## Documentation

- `docs/ARCHITECTURE.md` — system design and decisions
- `docs/ROADMAP.md` — phased implementation plan
- `docs/TECH_STACK.md` — audited hardware + stack rationale
- `docs/LEARNING_GUIDE.md` — what to learn at each phase
- `docs/PHASE_1_REPORT.md` — this phase's implementation report
