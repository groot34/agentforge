# Next Task — Task 019: proposed (awaiting owner approval)

**Status:** No task is approved to execute right now. The candidates below are **proposals only** and
require explicit owner approval before any work begins.

**Task 018** (RAG retrieval quality audit) is **implemented and validated but not committed** — owner
review pending. It added a configurable relevance floor (`Settings.rag_min_score`, default `0.3`; `0.0`
disables) applied by `RetrievalService._apply_relevance_floor`, a deterministic evaluation
(`services/api/tests/test_retrieval_quality.py`), three regression tests in
`services/api/tests/test_retrieval.py`, and documentation (`README.md`, `docs/DECISIONS.md`,
`docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`,
`docs/TASK_018_REPORT.md`). Backend `pytest` **335 passed, 0 skipped** (live) and Ruff clean. **No**
staging, commit or push was performed; HEAD remains `2818088`. No API contract changed and no dependency
was added. See `docs/TASK_018_REPORT.md`.

**Task 017** (Search / Ask UI: an `ask()` call added to the shared client `apps/web/lib/api.ts`, a
`components/ask-form.tsx` surface, composed into `apps/web/app/page.tsx`) is **implemented, checked**
(`npm run lint` + `npx tsc --noEmit` clean, `npm run build` succeeded), **verified live** (the real
`ask()` driven against the API on `127.0.0.1:8001` — relevant-context answer + citation, no-context path,
`422` validation and network-failure paths; test vectors cleaned up to 0 points) and **committed and
pushed** (`bd2467b` feature + `ae9af7c` docs, plus the publication-state docs commit `2818088`).

**Task 016** (frontend ingestion + job-status UI) and **Task 017** (Search / Ask UI) are committed and pushed
(`898263b` + `603b0f9`; `bd2467b` + `ae9af7c`; docs sync `2818088`). **Task 015** (asynchronous ingestion
via an ARQ/Redis job queue) is complete, reviewed, **verified live** (323 passed, 0 skipped + a real
end-to-end job) and **published** (`17e985a` + `3036cdf`). Task 014 (Qdrant readiness) is likewise
complete, verified live and **published** (`d563635` + `13a7709`).

---

## Recall — what the owner must decide

1. **Review Task 018** and decide whether to commit/publish it (it is implemented and validated but
   deliberately **uncommitted**).
2. **Approve the next task.** Local `main` is in sync with `origin/main` at `2818088` apart from the
   uncommitted Task 018 changes. Pick one of the candidates below (or a different task).

---

## Candidate A — (recommended) Postgres metadata layer

**Objective:** introduce the first PostgreSQL client and persist a durable **source / document / job
catalogue** so knowledge and job history survive a Redis flush (job status currently lives only in Redis
and expires after `JOB_RESULT_RETENTION_SECONDS`).

- Backend-only. Adds the `postgres`/`asyncpg` client (or `psycopg`) to the lifespan next to the existing
  HTTP/Qdrant/Redis clients; a `Settings.database_url` already exists (unused).
- A new dependency is required and must be justified in `docs/DECISIONS.md` and approved first.
- Extends the ingestion services to record documents/jobs; adds list/read endpoints; the frontend gains a
  small sources/jobs view.
- **Why first:** it is the missing Phase 2 infrastructure piece (`AGENTS.md` §2 lists Postgres as planned),
  `/health/ready` still lacks a Postgres check, and it unblocks a source catalogue and durable job history.

## Candidate B — Hybrid / keyword retrieval + reranking

**Objective:** improve `/chat/ask` answer quality for the existing loop — add a keyword/BM25-style leg and
a reranker over the current dense-only retrieval; no new infrastructure, backend-only. Additive to the
Task 010 RAG service, with new tests and a live re-check.
- **Note:** the Task 018 audit deliberately did **not** add reranking (out of scope then); this candidate
  would be the place to revisit it, and would build on the deterministic evaluation Task 018 introduced.

## Candidate C — Async ingestion for text + upload

**Objective:** extend the Task 015 job queue to the two remaining sources (currently synchronous). Note the
deliberate constraint that uploaded bytes / raw text are kept **out** of Redis (so job args stay small) —
this task must respect or revisit that decision explicitly.

## Candidate D — Frontend polish / filters on the Ask surface

**Objective:** extend the Task 017 Ask UI (e.g. an optional `document_id` filter or a `top_k` control, a
sources list, request history) — small, frontend-only, still no new dependency. Lower value than A–C.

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

- **Blocked on:** owner review of Task 018 and approval of the next task.
- A live check needs the running stack (API + Qdrant + Ollama, plus a worker + Redis for job paths); the
  build/type checks need no services.
- Candidate A additionally needs an approved new dependency before it can start.
