# Next Task — Task 020 done (awaiting review); Task 021 not yet approved

**Status:** No task is approved to execute right now. **Task 020 is implemented, tested, corrected and
documented, but NOT committed and NOT pushed** — it exists only as uncommitted working-tree changes on
top of `050d5ed` and is **awaiting owner review**. Do not begin Task 021, commit or push until the owner
approves.

**Task 020** (PostgreSQL metadata integration + corrective fix) wires the Task 019 `MetadataStore` into
the runtime as a **best-effort, non-fatal `MetadataRecorder`** over an *optional* store: document
ingestion (`app/services/ingestion.py`), the four `/documents/*` routes (`app/routers/documents.py`),
the `/jobs/*` submit handlers (`app/routers/jobs.py`, `queued`) and the ARQ worker (`app/worker.py`,
`running` → `complete`/`failed`), with `source_type`/`source_uri` plumbed through
`app/services/ingest_tasks.py`. The recorder is a silent **no-op when `DATABASE_URL` is unset**, so
every existing installation behaves exactly as before; PostgreSQL, Qdrant and Redis share no distributed
transaction, so the catalogue is documented as **eventually consistent** (never atomic). **No new
dependency, no Alembic, no Qdrant→Postgres backfill, and no endpoint-contract change.** A minimal
read-only document catalogue endpoint was **considered and deliberately not added** (no consumer yet).

A **blocking defect** found in the pre-commit review — ARQ 0.28.0 bypasses the coroutine when
`job_try > max_tries`, leaving the PostgreSQL job row permanently at `running` after retry exhaustion
— was **corrected**: `_recorded_job` now detects the last permitted coroutine invocation
(`ctx["job_try"] >= max_tries`) and records `failed` before re-raising `Retry`. Six new deterministic
tests cover the exhaustion boundary and off-by-one behaviour. Two non-blocking limitations are
documented (abort-cancel bypass, `ingestion_job_id` FK always NULL) but not addressed in scope.

Backend `pytest` **364 passed, 18 skipped** (no test DSN; corrective run); Ruff clean.
Live-Postgres baseline: **368 passed, 8 skipped** (original Task 020 run, Postgres 16.14 live).
See `docs/TASK_020_REPORT.md`.

**Task 019** (PostgreSQL metadata layer — audit + foundation) is **implemented, tested, reviewed,
committed and pushed** (`d1b9fca` feature + `050d5ed` docs; local `main` in sync with `origin/main`).

**Task 018** (RAG retrieval quality audit) is **implemented, validated (335 passed, 0 skipped + Ruff
clean), reviewed, committed and pushed** (`7bf8395` feature + `3062d4a` docs; publication-state commit
`554c9f9`).

**Tasks 014–018** (Qdrant readiness, async ingestion, frontend ingestion, Search/Ask UI, RAG quality)
are all complete, verified live and **published**.

---

## Recall — what the owner must decide

1. **Review Task 020** — implemented, tested and documented; **uncommitted** on top of `050d5ed`.
   Approve a commit/push, request changes, or leave it uncommitted.
2. **Approve the next task.** Local `main` is at `050d5ed` (Task 020 not yet committed). After Task 020
   lands, the natural follow-ups are below.

---

## Candidate A — (recommended) Qdrant→PostgreSQL backfill + read-only document catalogue

**Objective:** close the two parts of Task 019/020 that were deliberately deferred.

- Add an **additive, idempotent backfill** for documents that exist only in Qdrant (scroll the
  `document_id` payloads and `upsert_document` the missing rows). Never destructive.
- Add a **minimal, typed, paginated read-only** document catalogue endpoint backed by the existing
  `MetadataStore.list_documents`/`count_documents` — only once a consumer (e.g. a small frontend view)
  justifies it.
- Adopt **Alembic** if/when the schema must change on a populated database.
- Backend-only otherwise; must keep ingestion, retrieval and the existing API working with Postgres
  **absent** (the store stays optional).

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

- **Blocked on:** owner review of Task 020 (implemented, tested, documented — but **uncommitted**) and
  owner approval of the next task.
- A live check needs the running stack (API + Qdrant + Ollama, plus a worker + Redis for job paths); the
  metadata live tests additionally need a Postgres DSN (`AGENTFORGE_TEST_DATABASE_URL`). The build/type
  checks need no services.
- Candidate A would additionally need an approved `alembic` dependency **only if** the schema must change
  on a populated database (the backfill/catalogue themselves need no new dependency).
