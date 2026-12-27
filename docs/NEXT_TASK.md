# Next Task — Task 020: proposed (awaiting owner approval)

**Status:** No task is approved to execute right now. **Task 019 is implemented, tested, reviewed,
committed and pushed** (`d1b9fca` feature + `050d5ed` docs). The candidate below is a **proposal only**
and requires explicit owner approval before any work begins.

**Task 019** (PostgreSQL metadata layer — audit + foundation) is **implemented, tested, reviewed,
committed and pushed** (`d1b9fca` feature + `050d5ed` docs; local `main` in sync with `origin/main`). It
added the first PostgreSQL client: `app/db.py` (async engine/session
lifecycle, `init_models`, `ping_database`, `DatabaseError`), `app/models.py` (`documents`,
`ingestion_jobs`), `app/services/metadata.py` (a transactional `MetadataStore`), config
(`db_connect_timeout_seconds`, optional `database_url`), lifespan wiring in `app/main.py`, an **optional**
Postgres check in `/health/ready`, and tests (`services/api/tests/test_metadata.py`,
`services/api/tests/test_health.py`). Two dependencies were added — `sqlalchemy[asyncio]` (2.1.10) and
`asyncpg` (0.32.0) — justified in `docs/DECISIONS.md`. Backend `pytest` **346 passed, 8 skipped** without
a test DSN and **354 passed, 0 skipped** with the live Postgres DSN
(`AGENTFORGE_TEST_DATABASE_URL`); Ruff clean. Live Postgres **16.14** connectivity, schema creation,
CRUD and transaction/rollback were verified against the running container. **The metadata store is
deliberately not wired into any request or worker yet.** See `docs/TASK_019_REPORT.md`.

**Task 018** (RAG retrieval quality audit) is **implemented, validated (335 passed, 0 skipped + Ruff
clean), reviewed, committed and pushed** (`7bf8395` feature + `3062d4a` docs; publication-state commit
`554c9f9`). It added a configurable relevance floor (`Settings.rag_min_score`, default `0.3`; `0.0`
disables) applied by `RetrievalService._apply_relevance_floor` and a deterministic evaluation
(`services/api/tests/test_retrieval_quality.py`).

**Tasks 014–018** (Qdrant readiness, async ingestion, frontend ingestion, Search/Ask UI, RAG quality)
are all complete, verified live and **published**.

---

## Recall — what the owner must decide

1. **Task 019 is published** — implemented, tested, reviewed, committed and pushed (`d1b9fca` feature +
   `050d5ed` docs); local `main` is in sync with `origin/main` and the working tree was clean after
   publication. No further action is needed on it.
2. **Approve the next task.** Local `main` is at `050d5ed`. Pick the candidate below (or a different
   task).

---

## Candidate A — (recommended) Wire the metadata layer into ingestion + backfill

**Objective:** make PostgreSQL the durable source of truth for document metadata and the ingestion
lifecycle, building on the Task 019 foundation.

- Record documents as they are ingested (both the synchronous `/documents/*` routes/`IngestionService`
  and the ARQ worker) via the existing `MetadataStore`, and record ingestion jobs
  (`upsert_job` / `set_job_status`) from the queue/worker path so job history survives a Redis flush.
- Add a **backfill** for documents that exist only in Qdrant (enumerate the `document_id` payloads and
  create the missing `documents` rows) — additive, never destructive.
- Add list/read metadata endpoints (a small sources/documents catalogue) and, optionally, a small
  frontend view.
- Adopt **Alembic** if/when the schema must change on a populated database.
- Backend-only otherwise; must keep ingestion, retrieval and the existing API working with Postgres
  **absent** (the store stays optional).
- **Why next:** it is the point of the foundation — Postgres is currently written to by nothing, and the
  job-history gap (`PROJECT_STATE.md` §8) remains.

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

- **Blocked on:** owner approval of the next task (Task 019 is implemented, tested, reviewed, committed
  and pushed — nothing is pending on it).
- A live check needs the running stack (API + Qdrant + Ollama, plus a worker + Redis for job paths); the
  metadata live tests additionally need a Postgres DSN (`AGENTFORGE_TEST_DATABASE_URL`). The build/type
  checks need no services.
- Candidate A's Task 019 dependency is **satisfied** (the foundation is committed and pushed); it would
  additionally need an approved `alembic` dependency if the schema changes on a populated database.
