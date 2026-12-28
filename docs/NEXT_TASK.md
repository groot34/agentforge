# Next Task — Task 021 not yet approved

**Status:** No task is approved to execute right now. **Task 020 is implemented, tested, reviewed,
committed and pushed** (`a8d6f95` feature + `076655c` docs; local `main` is in sync with `origin/main`
at `076655c`). Do not begin Task 021 until the owner approves.

**Task 020** (PostgreSQL metadata integration + corrective fix) wired the Task 019 `MetadataStore` into
the runtime as a **best-effort, non-fatal `MetadataRecorder`** over an *optional* store: document
ingestion (`app/services/ingestion.py`), the four `/documents/*` routes (`app/routers/documents.py`),
the `/jobs/*` submit handlers (`app/routers/jobs.py`, `queued`) and the ARQ worker (`app/worker.py`,
`running` → `complete`/`failed`), with `source_type`/`source_uri` plumbed through
`app/services/ingest_tasks.py`. The recorder is a silent **no-op when `DATABASE_URL` is unset**, so
every existing installation behaves exactly as before; PostgreSQL, Qdrant and Redis share no distributed
transaction, so the catalogue is documented as **eventually consistent** (never atomic). **No new
dependency, no Alembic, no Qdrant→Postgres backfill, and no endpoint-contract change.** A blocking
ARQ retry-exhaustion defect was corrected: `_recorded_job` now detects the last permitted coroutine
invocation (`ctx["job_try"] >= max_tries`) and records `failed` before re-raising `Retry`; 6 regression
tests cover the boundary. Known limitations: abort-cancel leaves row `running` (ARQ bypass path, not
intercepted); `documents.ingestion_job_id` FK is always `NULL` via the recorder; no Qdrant→Postgres
backfill; no catalogue endpoint; no Alembic. See `docs/TASK_020_REPORT.md`.

**Task 019** (PostgreSQL metadata layer — audit + foundation) is **implemented, tested, reviewed,
committed and pushed** (`d1b9fca` feature + `050d5ed` docs + `77fc665` publication sync).

**Tasks 014–019** (Qdrant readiness, async ingestion, frontend ingestion, Search/Ask UI, RAG quality,
PostgreSQL metadata foundation) are all complete, verified live and **published**.

---

## Recall — what the owner must decide

1. **Approve the next task.** Local `main` is at `076655c` (Task 020 committed and pushed). The natural
   follow-ups are below.

---

## Candidate A — (recommended) Qdrant→PostgreSQL backfill + read-only document catalogue

**Objective:** close the two parts of Task 019/020 that were deliberately deferred.

- Add an **additive, idempotent backfill** for documents that exist only in Qdrant (scroll the
  `document_id` payloads and `upsert_document` the missing rows). Never destructive.
- Add a **minimal, typed, paginated read-only** document catalogue endpoint (`GET /documents`) backed
  by the existing `MetadataStore.list_documents`/`count_documents` — only once a consumer justifies it.
- Adopt **Alembic** if/when the schema must change on a populated database (the backfill/catalogue
  themselves need no new dependency).
- Backend-only otherwise; must keep ingestion, retrieval and the existing API working with Postgres
  **absent** (the store stays optional).

This candidate also has the smallest blast radius: it touches only the metadata layer and adds an
endpoint that is easy to verify in isolation.

## Candidate B — Hybrid / keyword retrieval + reranking

**Objective:** improve `/chat/ask` answer quality for the existing loop — add a keyword/BM25-style leg
and a reranker over the current dense-only retrieval; no new infrastructure, backend-only. Builds on the
Task 018 deterministic evaluation.

## Candidate C — Async ingestion for text + upload

**Objective:** extend the Task 015 job queue to the two remaining sources (currently synchronous). Note
the deliberate constraint that uploaded bytes / raw text are kept **out** of Redis.

## Candidate D — Frontend polish / filters on the Ask surface

**Objective:** extend the Task 017 Ask UI (e.g. an optional `document_id` filter or a `top_k` control).
Lower value than A–C.

---

## Common acceptance criteria (any candidate)

- `AGENTS.md` rules hold: no unnecessary dependency, no paid service, no secret in the client, no model
  download, no LangChain/LangGraph yet.
- Backend changes keep `pytest` + `ruff` green; frontend changes keep `npm run lint` + `npx tsc --noEmit`
  clean (and `npm run build` succeeding). **Never fabricate test results.**
- Live verification recorded with real observed output; anything not run is marked *unverified*.
- Handover docs (`PROJECT_STATE.md`, `WORK_LOG.md`, `NEXT_TASK.md`, `AGENT_HANDOFF.md`, `README.md`
  where appropriate, `DECISIONS.md` if a decision was made) updated to reflect the **actual** state.

## Dependencies & blockers

- **Blocked on:** owner approval of the next task.
- A live check needs the running stack (API + Qdrant + Ollama, plus a worker + Redis for job paths); the
  metadata live tests additionally need a Postgres DSN (`AGENTFORGE_TEST_DATABASE_URL`). The build/type
  checks need no services.
- Candidate A would additionally need an approved `alembic` dependency **only if** the schema must change
  on a populated database (the backfill/catalogue themselves need no new dependency).
