# Agent Handoff — AgentForge

Onboarding guide for a **completely new coding agent** (or human) joining this repository.
It assumes no access to previous conversations or account-specific memory. Everything you need is
in the repository.

---

## 1. What AgentForge is

An open-source, local-first AI knowledge and research platform. It will ingest GitHub repositories,
documentation URLs and uploaded files, index them locally, and answer questions with RAG and
autonomous AI agents. All inference runs locally via Ollama — no API keys, no cloud bills.

**Current stage:** Phase 1 (foundation) complete, plus Task 004 architectural corrections, Task 005
model verification, Tasks 006/007/010-push local-commit-and-push setup, **Task 008** (the first Phase 2
dependency — Qdrant vector storage, verified live by **Task 008A**), **Task 009** (text chunking +
document ingestion: split → embed → store, with document-level delete, exposed at `/documents/*`),
**Task 010** (Retrieval-Augmented Generation: a retrieval service + a grounded-generation RAG service
exposed at `POST /chat/ask`, with citations), **Task 011** (file-upload ingestion source: a validated
`POST /documents/upload` that decodes a text-like file and feeds the existing ingestion service) and
**Task 012** (URL ingestion source: `POST /documents/url`, which fetches a single URL behind an SSRF
guard — connection pinned to the validated IP — and feeds the same ingestion service), **Task 013**
(GitHub repository ingestion source: `POST /documents/github`, which resolves a public repository ref to an
immutable commit, lists its tree over the GitHub REST API, selects text/code files and feeds each one
through the same ingestion service — **approved GitHub hosts only**, reusing the Task 012 SSRF guard), plus
**Task 014** (Qdrant readiness integration: `GET /health/ready` now probes Ollama **and** Qdrant with a
per-dependency status and a bounded timeout, reusing `QdrantClient.is_ready`; `GET /health` stays a
dependency-free liveness probe) and **Task 015** (asynchronous ingestion: a dedicated **ARQ worker** on the
existing Redis runs **URL** and **GitHub** ingestion as background jobs submitted at
`POST /jobs/ingest/url` / `POST /jobs/ingest/github` and polled at `GET /jobs/{job_id}`; the worker reuses
the same `IngestionService` via `app/services/ingest_tasks.py`; `/health/ready` also probes Redis) and
**Task 016** (the first frontend product surface: a typed backend API client `apps/web/lib/api.ts`, an
ingestion form for pasted text / file / URL / GitHub, and a job-status panel + 2 s polling hook
`apps/web/lib/use-job-poll.ts` that follows a queued URL/GitHub job to a terminal state — implemented,
checked by lint + type-check + production build, and **verified live** against a real backend on
`127.0.0.1:8001` by a final reliability review; **committed and pushed** as `898263b` + `603b0f9`) and
**Task 017** (the Search / Ask surface: an `ask()` call in `apps/web/lib/api.ts` and a
`components/ask-form.tsx` that returns the grounded answer plus its citations, composed into the landing
page — implemented, checked the same way, and **verified live** against the API on `127.0.0.1:8001`;
**committed and pushed** as `bd2467b` + `ae9af7c`, with the publication-state docs commit `2818088`) and
**Task 018** (RAG retrieval quality audit: a deterministic evaluation `services/api/tests/test_retrieval_quality.py`
and a configurable relevance floor `Settings.rag_min_score`, default `0.3`, applied by
`RetrievalService._apply_relevance_floor` so weak/noise hits no longer ground answers and the honest
insufficient-context reply is reachable — **implemented, validated (335 passed / 0 skipped + Ruff clean),
reviewed, committed and pushed** as `7bf8395` + `3062d4a`) and **Task 019** (PostgreSQL metadata layer —
audit + foundation: an optional async engine/session lifecycle, the `documents`/`ingestion_jobs` models, a
transactional `MetadataStore` repository and an optional Postgres readiness check; the store is **not yet
wired into ingestion** — **implemented, tested, reviewed, committed and pushed** as `d1b9fca` +
`050d5ed`).
Multi-page crawling and async ingestion for raw text/uploaded files have not started.

The project runs two parallel **engineering tracks**: AI application engineering (the phased roadmap)
and AI model engineering (PyTorch/Transformers, LoRA/QLoRA, evaluation, quantisation) in free,
portable Colab/Kaggle notebooks. See `README.md` and `docs/ROADMAP.md`.

## 2. Where the repository is

```
D:\Project\AgentForge
```

Windows 11. Backend: `services/api` (Python 3.12). Frontend: `apps/web` (Node 24).
Infrastructure: `infra` (Docker Compose). Docs: `docs`.

## 3. Read these first (in order)

1. `AGENTS.md` — the rules you must follow (conventions, security, testing, git, dependency policy).
2. `docs/PROJECT_STATE.md` — what exists right now, what is tested, what is unverified, current blockers.
3. `docs/NEXT_TASK.md` — the only task you are allowed to work on next.
4. `docs/DECISIONS.md` — why the architecture is the way it is (read before proposing changes).
5. `docs/ARCHITECTURE.md` and `docs/ROADMAP.md` — system design and the phased plan.
6. `docs/PHASE_1_AUDIT.md` — findings that motivated Task 004.
7. `docs/WORK_LOG.md` — what previous tasks actually did.

## 4. How to understand current status

`docs/PROJECT_STATE.md` is authoritative. Key facts:

- Three infra containers (Qdrant, PostgreSQL 16, Redis 7) are expected to be healthy; Ollama runs
  natively on Windows at `127.0.0.1:11434`.
- **Both approved models are installed** (`qwen2.5:3b-instruct`, `nomic-embed-text`) and chat +
  768-dim embeddings have been verified end to end. `qwen3:14b` is also present but **not approved**.
- Backend tests: **335 passed, 0 skipped** (Task 018, live stack up — the live Ollama tests, the live
  Qdrant round-trip, the live document-ingestion round-trip, the live RAG round-trip, the live upload
  round-trip and the live GitHub round-trip all ran). When Ollama/Docker are down the live tests **skip**
  for that honest reason. With **Task 019** the suite is **346 passed, 8 skipped** when no test DSN is set
  (the 8 skips are the live-Postgres repository tests, skipped because `AGENTFORGE_TEST_DATABASE_URL` is
  unset), or **354 passed, 0 skipped** when that DSN is set and the `agentforge-postgres` container is up.
- **A Qdrant vector layer exists** and is **verified live** (`app/services/qdrant.py`,
  `app/services/vector_store.py`, `app/routers/vector.py`) with `/vector/*` endpoints, wired into the
  lifespan in `app/main.py`. Qdrant is reached over its REST API using the shared `httpx` client —
  **no new dependency**. The collection `agentforge_chunks` (768 dims, Cosine) is created at startup.
- **An ingestion layer exists** and is **verified live**: `app/services/chunking.py` (pure chunker),
  `app/services/ingestion.py` (`IngestionService`: chunk → embed → store, with rollback) and
  `app/routers/documents.py` (`POST /documents/ingest`, `DELETE /documents/{document_id}`). Chunk
  size/overlap come from `CHUNK_SIZE`/`CHUNK_OVERLAP` (defaults 800/100).
- **A RAG layer exists** and is **verified live**: `app/services/retrieval.py` (`RetrievalService`:
  embed the question → filtered top-k search, reusing `VectorStore`/`generate_embedding`),
  `app/services/rag.py` (`RagService`: controlled numbered prompt → grounded answer via the local
  `qwen2.5:3b-instruct`, with `Citation`s built from the retrieved chunks — never fabricated) and
  `app/routers/chat.py` (`POST /chat/ask`). Top-k / temperature come from `RAG_TOP_K` (default 4) and
  `RAG_TEMPERATURE` (default 0.0). **Task 018** added a relevance floor: `RAG_MIN_SCORE` (default `0.3`,
  `0.0` disables) drops retrieved chunks scoring below it (`RetrievalService._apply_relevance_floor`), so
  a question with no genuinely relevant context falls through to the fixed "insufficient" answer with no
  model call instead of being grounded in weak noise. No context (or every chunk below the floor) ⇒ the
  fixed "insufficient" answer, no model call.
- **A file-upload source exists** and is **verified live** (Task 011): `app/services/uploads.py`
  (`read_bounded`: bounded chunked read → 413 without buffering the whole body; `extract_text`: fail-closed
  MIME policy → UTF-8 decode) and the `POST /documents/upload` multipart route on
  `app/routers/documents.py`, which delegates to the same `IngestionService`. Oversize → 413,
  disallowed/missing MIME → 415, empty/undecodable → 422; a rejected upload writes nothing to Qdrant.
  Policy comes from `UPLOAD_MAX_BYTES` (default 2 000 000) and `UPLOAD_ALLOWED_MIME`
  (default `text/plain,text/markdown,text/csv`). Requires **`python-multipart`** (the one Task 011
  dependency; see `docs/DECISIONS.md`). A focused security review (same task) hardened the size limit — the
  endpoint's memory use is now bounded by `UPLOAD_MAX_BYTES`; Starlette still spools the body before the
  route runs (see `docs/TASK_011_REPORT.md` §11 for the residual limitation).
- **A URL-ingestion source exists** and is **verified live** (Task 012): `app/services/url_fetch.py`
  (`validate_url`: scheme/credentials/host checks + DNS resolve-all with per-IP public-address validation;
  `fetch_text`: disabled auto-redirects with per-hop revalidation, streaming size cap, HTML → text via the
  standard **library**; `_pinned_target`: the request URL uses the **validated IP** as its host so the
  transport does no second DNS lookup — closing the DNS-rebinding TOCTOU — while the hostname is kept as the
  **`Host`** header and TLS **SNI**) and the `POST /documents/url` JSON route on `app/routers/documents.py`,
  which delegates to the same `IngestionService`. It uses a **dedicated, non-keep-alive** fetch client
  (`app/clients.py::create_fetch_client`, injected as `FetchClientDep`). Rejections: invalid/scheme/
  credentials/blocked-host/non-public IP → 400, oversize → 413, unsupported content type → 415,
  empty/undecodable → 422, upstream error/timeout → 502; a rejected fetch writes nothing to Qdrant. Policy
  comes from `FETCH_MAX_BYTES` (default 2 000 000), `FETCH_TIMEOUT_SECONDS` (10), `FETCH_MAX_REDIRECTS` (5),
  `FETCH_ALLOWED_SCHEMES` (`http,https`) and `FETCH_ALLOWED_MIME` (text types). **No new dependency**
  (standard library + existing `httpx`). See `docs/TASK_012_REPORT.md` §3a for the pinning fix and its
  verification.
- **A GitHub-repository source exists** and is **verified live** (Task 013): `app/services/github_fetch.py`
  (`parse_repository`: only `https://github.com/<owner>/<repo>` URLs / `/tree/<ref>[/subpath]` / `owner/repo`
  — no other host, no credentials, no traversal; `resolve_ref`; ref→**immutable commit SHA**;
  `list_repository_files`: one recursive-tree listing + `should_ingest` file selection; `fetch_file_text`:
  bounded raw-body read; `GitHubError` carries 400/404/502/503) and the `POST /documents/github` route on
  `app/routers/documents.py`, which delegates each selected file to the same `IngestionService`. It contacts
  **only** the configured GitHub hosts (`GITHUB_API_BASE` / `GITHUB_RAW_BASE`), validating and **IP-pinning
  every hop through the Task 012 `url_fetch` guard** (via the promoted `pinned_target`/`read_limited`
  helpers). Selection = extension allowlist (`GITHUB_ALLOWED_EXTENSIONS`) + excluded-dir denylist
  (`GITHUB_EXCLUDED_DIRS`) + a lockfile denylist, regular-file blobs only (symlinks/submodules skipped);
  caps = `GITHUB_MAX_FILES` (200) / `GITHUB_MAX_FILE_BYTES` (256 000) / `GITHUB_MAX_TOTAL_BYTES`
  (5 000 000) / `GITHUB_API_MAX_BYTES` (5 000 000). Each file is its own document with a
  **repository-scoped, commit-free** id (`github:<owner>/<repo>:<path>` — latest-state identity; the commit
  SHA lives in metadata, not the id), so two repositories never collide and a newer commit **replaces**
  (not duplicates) the earlier content; the replacement is **failure-safe** (old chunks are removed only
  after the new content is written), and after a **complete** listing files the commit removed/renamed away
  are **pruned** so they do not linger as stale results (a capped `limit_reached` listing is never pruned).
  Each chunk carries authoritative provenance metadata (`source_type`, `repository_url`, `repository_owner`,
  `repository_name`, `repository_ref`, `repository_commit`, `file_path`). A GitHub-**truncated** recursive
  tree is refused (502, incomplete knowledge is never ingested). Rate limit → 503, invalid reference → 400,
  not found → 404, upstream → 502, oversize file → 413 (that file is skipped). `GITHUB_TOKEN` is optional
  (public repos need none) and held as a `SecretStr`. **No new dependency.**
- **An async ingestion job queue exists** and is **verified live** (Task 015): a dedicated **ARQ worker**
  (`app/worker.py`) consumes jobs from the existing Redis and runs the *same* `IngestionService` as the
  synchronous routes through the shared `app/services/ingest_tasks.py` composition. `POST /jobs/ingest/url`
  and `POST /jobs/ingest/github` validate the request, enqueue a job with a **deterministic dedupe id**
  (`services/queue.py`) and return **202** `{"job_id", "status": "queued", "deduplicated"}`;
  `GET /jobs/{job_id}` returns a sanitised `{"job_id", "status", "result", "error"}` with `status` one of
  `queued`/`running`/`complete`/`failed` (`404` unknown/expired, `503` Redis down). Only **URL** and
  **GitHub** are queued — raw text and uploaded files stay synchronous (so Redis job args stay small, and
  no file bytes or tokens go through Redis). Failure semantics: a permanent validation error → a controlled
  `failed` result (never retried); a transient upstream failure → `arq.Retry` for a bounded number of
  attempts; unexpected exceptions propagate (recorded failed, not retried). Delivery is **at-least-once**,
  not exactly-once. Added dependencies: **`arq`** and **`redis`** (see `docs/DECISIONS.md`). The **worker
  is a separate process** (`python -m arq app.worker.WorkerSettings` in `services/api`) — start it next to
  the API; a queued job does not run without it. `REDIS_URL` must be `redis://127.0.0.1:6379/0` (not
  `localhost`) on Windows.
- **A PostgreSQL metadata foundation exists** but is **not yet wired into ingestion** (Task 019 —
  **implemented, tested, reviewed, committed and pushed** as `d1b9fca` + `050d5ed`): `app/db.py`
  (optional async engine/session lifecycle —
  `create_db_engine`, `create_session_factory`, `get_db_engine`, `get_session_factory`, `init_models`,
  `ping_database`, `DatabaseError`), `app/models.py` (`Base`, `Document`, `IngestionJob` — **no
  embeddings**; Qdrant remains the vector store), `app/services/metadata.py` (the transactional
  `MetadataStore` repository) and the create/bootstrap/dispose wiring in `app/main.py`. Postgres is
  **optional/opt-in**: with `DATABASE_URL` unset there is no engine, `GET /health/ready` reports no
  `postgres` key (so its shape is unchanged), and behaviour is identical to before. When `DATABASE_URL`
  is set **and** reachable at startup, the schema (`documents`, `ingestion_jobs`) is created additively and
  idempotently (`Base.metadata.create_all` — never destructive) and `/health/ready` adds a `postgres`
  check. Added dependencies: **`sqlalchemy[asyncio]`** and **`asyncpg`** (see `docs/DECISIONS.md`).
  `app/services/metadata.py` is **not called by any ingestion path yet**; wiring it in (+ an optional
  Qdrant backfill) is the proposed Task 020.
- **A frontend ingestion UI and a Search / Ask surface exist** (Task 016 — committed and pushed as
  `898263b` + `603b0f9`; Task 017 — implemented, checked and **verified live**, but **not** committed):
  `apps/web/lib/api.ts` is the single typed backend client (base URL from `NEXT_PUBLIC_API_URL`, error
  normalisation, timeouts, `AbortSignal`); `apps/web/components/ingest-form.tsx`
  offers four sources (paste text / file upload → synchronous endpoints; URL / GitHub → async job endpoints);
  `apps/web/components/job-status.tsx` + `apps/web/lib/use-job-poll.ts` poll `GET /jobs/{job_id}` every 2 s,
  stop on a terminal state / 404 / network error / unmount, and never claim `complete` before the backend
  does. `apps/web/components/ask-form.tsx` (+ the client's `ask()`) posts a natural-language question to
  `POST /chat/ask` and renders the grounded answer with its citations (document id, chunk index, score,
  point id, primitive metadata), shows the honest no-context message (never invents citations) and cancels a
  stale request via `AbortController`. Both frontend tasks were verified against a **live** backend on
  `127.0.0.1:8001` — the real `api.ts` functions (compiled with `tsc`, run under Node) drove ingestion, a
  URL job, a GitHub job and the Ask call end to end; `404`/`422` responses were parsed correctly; **no
  frontend defect found**. There is **no frontend test framework** in the repo — there are no automated
  frontend tests; the UI is additionally checked by `npm run lint`, `npx tsc --noEmit` and `npm run build`.
- **The foundation, handover, vector-store, ingestion, RAG, GitHub, readiness, jobs, frontend-ingestion and
  search/ask commits are on `main`.** Commits `9311346`, `81f5545`, `5f3e29f`, `dd397c6`, `3d9ffb7`,
  `e271845`, `03ad032`, `7f44cab`, `e8da3b0`, `c9fe25d`, `d35efa7`, `d95b0d0`, `ab5b8b8`, `92cfd74`,
  `d563635`, `13a7709`, `17e985a`, `3036cdf`, `0e11be9`, `898263b`, `603b0f9`, `bd2467b`, `ae9af7c`,
  `2818088`, `7bf8395`, `3062d4a`, `554c9f9`, `d1b9fca` and `050d5ed` are on
  `https://github.com/groot34/agentforge` (public);
  local `main` is **in sync** with `origin/main` (remote HEAD `050d5ed`). **Tasks 017, 018 and 019 are
  committed and pushed.** **Task 019 is implemented, tested, reviewed, committed and pushed** (`d1b9fca`
  feature + `050d5ed` docs); the working tree was clean after publication.
- **Tasks 009–019 are committed and pushed** (`3d9ffb7`+`e271845`, `03ad032`+`7f44cab`, `e8da3b0`+`c9fe25d`,
  `d35efa7`+`d95b0d0`, `ab5b8b8`+`92cfd74`, `d563635`+`13a7709`, `17e985a`+`3036cdf`, plus the Task 015
  publication-state commit `0e11be9`, the Task 016 feature/docs commits `898263b`+`603b0f9`, the Task 017
  feature/docs commits `bd2467b`+`ae9af7c`, the Task 017 publication-state docs commit `2818088`, the
  Task 018 feature/docs commits `7bf8395`+`3062d4a`, the Task 018 publication-state docs commit
  `554c9f9`, and the Task 019 feature/docs commits `d1b9fca`+`050d5ed`).
  **Task 015 is complete, reviewed, verified live and published. Tasks 016, 017, 018 and 019 are committed and pushed.**
  **Task 018** (relevance floor + deterministic retrieval-quality evaluation) is **implemented, validated
  (335 passed, 0 skipped; Ruff clean), reviewed, committed and pushed** (`7bf8395` feature + `3062d4a` docs).
  **Task 019** (PostgreSQL metadata layer — audit + foundation) is **implemented, tested, reviewed,
  committed and pushed** (`d1b9fca` feature + `050d5ed` docs)
  (346 passed / 8 skipped with no test DSN; 354 passed / 0 skipped with the live Postgres DSN; Ruff clean;
  live Postgres 16.14 verified); the store remains a **tested foundation, not yet wired into ingestion**.
- The FastAPI API and the Next.js web app are **not** started by `docker compose`; run them manually.

## 5. How to run the project

**Infrastructure (Docker Desktop must be running):**
```powershell
cd infra
copy ..\.env.example .env   # first time only; edit if needed
docker compose up -d
```
Ports (localhost only): Qdrant 6333/6334, PostgreSQL **15432**, Redis 6379.

**Backend:**
```powershell
cd services\api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
pip install pytest pytest-asyncio ruff
uvicorn app.main:app --reload --port 8000
```
Endpoints: `GET /health` (liveness — never contacts a dependency), `GET /health/ready` (readiness — probes
**Ollama, Qdrant and Redis**, per-dependency status, 503 if any is down), the Task 008
vector API (`POST /vector/points`, `POST /vector/search`, `GET /vector/points/{id}`,
`DELETE /vector/points/{id}`), the Task 009 document API (`POST /documents/ingest`,
`DELETE /documents/{document_id}`), the Task 011 upload endpoint (`POST /documents/upload`, multipart),
the Task 012 URL endpoint (`POST /documents/url`, JSON), the Task 013 GitHub endpoint
(`POST /documents/github`, JSON), the Task 010 RAG endpoint (`POST /chat/ask`) and the Task 015 job
endpoints (`POST /jobs/ingest/url`, `POST /jobs/ingest/github`, `GET /jobs/{job_id}`).
Vector, document, upload, URL, GitHub and chat endpoints require Qdrant running; ingestion, upload, URL,
GitHub and chat also need Ollama (chat needs the chat model too); the URL and GitHub endpoints additionally
need outbound network (GitHub needs it for `api.github.com` / `raw.githubusercontent.com`). The job
endpoints need **Redis**; the queued URL/GitHub jobs also need a running **ARQ worker** to actually execute
(`.\.venv\Scripts\python.exe -m arq app.worker.WorkerSettings` in `services/api` — a separate process next
to the API; without it a submitted job stays `queued`). Redis must be reachable at
`redis://127.0.0.1:6379/0` (use `127.0.0.1`, not `localhost`, on Windows).

**Frontend:**
```powershell
cd apps\web
npm install
# create .env.local with NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev            # http://localhost:3000
```
The landing page hosts the **Task 016 ingestion UI** (a four-method form + a job-status panel) and the
**Task 017 Search / Ask** surface (a question box that returns a grounded answer + citations) below the
hero; both call the backend through `apps/web/lib/api.ts` using `NEXT_PUBLIC_API_URL`. Because the UI calls
the API from the browser, the backend's `CORS` setting must allow the web origin for a live check.

**Ollama (native):** must be running for `/health/ready` and any model call. **Qdrant** (Docker) must also
be running for `/health/ready`; readiness is 503 if either is unavailable.

## 6. How to execute tests

```powershell
cd services\api
.\.venv\Scripts\python.exe -m pytest -q          # live stack up: 335 passed, 0 skipped (346/8 without a Postgres DSN)
.\.venv\Scripts\python.exe -m ruff check app tests
```
```powershell
cd apps\web
npm run lint
npx tsc --noEmit
```
The **unit** tests (`test_health.py`, `test_ollama_unit.py`, `test_qdrant_unit.py`, `test_vector_store.py`,
`test_vector_api.py`, `test_chunking.py`, `test_ingestion.py`, `test_uploads.py`, `test_url_fetch.py`,
`test_github_fetch.py`, `test_documents_api.py`, `test_documents_url_api.py`, `test_documents_github_api.py`,
`test_jobs_api.py`, `test_worker.py`, `test_retrieval.py`, `test_retrieval_quality.py`, `test_rag.py`,
`test_chat_api.py`, `test_metadata.py`) use
`httpx.MockTransport` (the URL and GitHub tests
also mock DNS; the job tests mock Redis/ARQ; the retrieval-quality evaluation fakes only the vector store
and the chat HTTP call; `test_metadata.py` always runs its schema unit tests and **skips** its
live-Postgres repository tests unless `AGENTFORGE_TEST_DATABASE_URL` is set) and always run. The
live integration tests (`test_ollama.py`, `test_qdrant_live.py`, `test_ingestion_live.py`,
`test_upload_live.py`, `test_rag_live.py`, `test_github_live.py`) run when Ollama (and, for the
Qdrant/ingestion/upload/RAG/GitHub ones, Qdrant) is up and the approved models are installed; they skip
only for that reason.
**Report exactly what ran — never claim untested functionality works.**

## 7. What must not be changed

- Do not download models or run `qwen3:14b` without explicit approval.
- Do not introduce LangChain/LangGraph yet.
- Do not expand Phase 2 beyond the approved task, and do not add new infrastructure.
- Do not add unnecessary dependencies or any paid service.
- Do not downgrade Next.js.
- Do not delete existing documentation.
- Do not commit or push without explicit approval.
- Preserve the existing architecture and module boundaries; extend, don't rewrite.

## 8. The currently approved task

**No task is currently approved to execute.** **Task 019** (PostgreSQL metadata layer — audit +
foundation: `app/db.py`, `app/models.py` with `documents`/`ingestion_jobs`, the transactional
`MetadataStore` in `app/services/metadata.py`, the lifespan wiring, an optional `postgres` readiness check,
`services/api/tests/test_metadata.py` + readiness tests, and the `sqlalchemy[asyncio]`+`asyncpg`
dependencies) is **implemented, tested, reviewed, committed and pushed** (`d1b9fca` feature + `050d5ed`
docs) (backend `pytest` **346 passed, 8 skipped** with no test DSN /
**354 passed, 0 skipped** with the live Postgres DSN; Ruff `All checks passed!`; live Postgres 16.14
verified); the metadata store remains a **tested foundation, not yet wired into ingestion** with **no
backfill** — both are the proposed Task 020 (see `docs/NEXT_TASK.md`). **Task 018** (RAG retrieval quality
audit: a deterministic
evaluation `services/api/tests/test_retrieval_quality.py`, a configurable relevance floor
`Settings.rag_min_score` default `0.3` applied by `RetrievalService._apply_relevance_floor`, three
regression tests in `services/api/tests/test_retrieval.py`, and a `README`/`DECISIONS`/docs update) is
**implemented, validated** (backend `pytest` **335 passed, 0 skipped** live; Ruff `All checks passed!`),
reviewed and **committed and pushed** (`7bf8395` feature + `3062d4a` docs; remote HEAD `050d5ed`). **Task 017** (Search / Ask UI: the
`ask()` call in the typed
client `apps/web/lib/api.ts`, the surface `apps/web/components/ask-form.tsx` and the composition in
`apps/web/app/page.tsx`) is **implemented, checked** (`npm run lint` + `npx tsc --noEmit` clean, `npm run
build` succeeded) **and verified live** — the **real** `ask()` (compiled with `tsc`, run under Node) was
driven against a live backend on `127.0.0.1:8001` (API + Redis + Qdrant + Ollama): a no-context question
returned empty `sources` + the fixed insufficient message, a relevant question returned the grounded answer
with one citation, a whitespace-only question returned `422`, and an unreachable base URL returned
`ApiError status 0`; the test document was removed (collection back to 0 points) and `sentinel` on `:8000`
was untouched. Task 017 is **committed and pushed** (`bd2467b` feature + `ae9af7c` docs, plus the
publication-state docs commit `2818088`). **Task 016** (frontend ingestion +
job-status UI: the typed client `apps/web/lib/api.ts`, the polling hook `apps/web/lib/use-job-poll.ts`, the
ingestion form `apps/web/components/ingest-form.tsx` and the job-status panel
`apps/web/components/job-status.tsx`, composed into `apps/web/app/page.tsx`) is **implemented, checked and
verified live** (a final reliability review ran the real `api.ts` functions against a live backend on
`127.0.0.1:8001` — text ingest, file upload, a URL job and a GitHub job all reached a terminal state;
`404`/`422` parsed correctly; **no frontend defect found**) and is now **committed and pushed**
(`898263b` + `603b0f9`). Task 015 (asynchronous ingestion via an
ARQ/Redis job queue: the worker
`app/worker.py`, the shared `app/services/ingest_tasks.py` composition, the queue wrapper
`app/services/queue.py`, the `/jobs/*` API `app/routers/jobs.py`, the Redis/ARQ pool in `app/clients.py`, the
Redis readiness check and the `arq`+`redis` dependency, plus the Windows `localhost`→`127.0.0.1` Redis
default fix, plus its post-implementation reliability review) is **complete, reviewed and verified live
(323 passed, 0 skipped + a real end-to-end job)** and **published** (`17e985a` feature + `3036cdf` docs).
Task 014 (Qdrant readiness
integration) is likewise complete, verified live (289 passed, 0 skipped) and **published**
(`d563635` + `13a7709`). Task 013
(GitHub repository ingestion source, plus its reliability/security and versioning reviews) is complete,
verified live (282 passed, 0 skipped) and **published** (`ab5b8b8` + `92cfd74`). Tasks 012 (URL ingress with
an SSRF guard, incl. the connection-pinning fix — `d35efa7` + `d95b0d0`), 011 (file-upload ingestion, incl.
the size-limit hardening — `e8da3b0` + `c9fe25d`), 010 (Retrieval-Augmented Generation — `03ad032` +
`7f44cab`) and 009 (text chunking & document ingestion — `3d9ffb7` + `e271845`) are complete, verified live
and **pushed**. See `docs/NEXT_TASK.md` for the next proposed task (Task 020: wire the Postgres metadata
store into ingestion + optional Qdrant backfill), which is **proposed and awaiting owner approval**. Task
018 is implemented, validated, reviewed and **published**
(`7bf8395` + `3062d4a`). Task 019 is implemented, tested, reviewed, committed and **published**
(`d1b9fca` + `050d5ed`). Do not begin a new task,
commit, or push until the owner
approves.

## 9. How to update documentation after you finish

After completing a task:

1. Append an entry to `docs/WORK_LOG.md` (task id, date, work, files, commands, **real** results, problems, commit).
2. Update `docs/PROJECT_STATE.md` (phase, implemented/tested/unverified status, blockers).
3. Replace `docs/NEXT_TASK.md` with the next approved task.
4. Add an entry to `docs/DECISIONS.md` if you made an architectural decision.
5. Write `docs/TASK_<id>_REPORT.md` if the task requested a report.

Documentation must reflect the actual repository state — no aspirational or untested claims.

---

*If anything here conflicts with `AGENTS.md`, `AGENTS.md` wins. If reality conflicts with the docs,
report the discrepancy rather than silently "fixing" it.*
