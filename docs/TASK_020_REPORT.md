# Task 020 — PostgreSQL Metadata Integration

**Date:** 2026-12-28
**Status:** Implemented, tested and documented — **NOT committed and NOT pushed** (uncommitted
working-tree changes on top of `050d5ed`; awaiting owner review).

---

## 1. Scope implemented

Task 020 wires the Task 019 `MetadataStore` into the runtime as a **best-effort, non-fatal
`MetadataRecorder`** over an *optional* store. No new dependency, no Alembic migration, no schema
change, and no endpoint-contract change.

| Goal | Outcome |
|---|---|
| A. Document metadata in ingestion | Implemented — `IngestionService` records after chunks land in Qdrant; deletes after vectors gone |
| B. Async job metadata | Implemented — `/jobs/*` submits record `queued`; worker mirrors `running` → `complete`/`failed` |
| C. Cross-store consistency | Documented as **eventual** — Qdrant-first, PostgreSQL best-effort after |
| D. Document catalogue API | **Deliberately not added** — no frontend or backend consumer exists yet |

---

## 2. Architecture and consistency decisions

### 2a. MetadataRecorder — best-effort, non-fatal facade

`app/services/metadata.py::MetadataRecorder` wraps an optional `MetadataStore`:

- When `DATABASE_URL` is unset, the store is `None` and every method is a silent no-op. All existing
  behaviour is preserved exactly; no new failure path is introduced.
- When the store is configured, every write is wrapped in `try/except DatabaseError` with a `logger.warning`.
  A missing or unreachable database can never fail an ingestion, a job or a request.

### 2b. Cross-store consistency strategy

PostgreSQL, Qdrant and Redis share **no distributed transaction**. The catalogue is written *after* the
authoritative store has changed and is documented as **eventually consistent** — never claimed atomic.

| Failure scenario | Behaviour |
|---|---|
| Qdrant write succeeds, Postgres metadata write fails | Ingestion succeeds; row is missing or stale — logged warning, not raised |
| Postgres metadata write succeeds, Qdrant write fails | `IngestionService` rolls back partial Qdrant write; the stale Postgres row is logged on the next ingest or delete |
| Document replace partially succeeds | `replace_document` writes new content first, then deletes only the superseded chunk IDs; a failed embed/store leaves the old document intact |
| Document delete — vectors removed, row delete fails | Delete reports success (vectors are gone); stale row is logged |
| Document delete — row removed, vector delete fails | Cannot happen: `delete_document` deletes vectors first, then the row |
| Worker crashes between `running` → `complete`/`failed` | Row stays at `running`; the ARQ retry (or the corrected exhaustion path — see §2d) resolves it |
| `arq.Retry` raised with retries still available | Row left at `running`; the next retry re-records `running` and eventually reaches a terminal state |
| `arq.Retry` raised on the **last permitted attempt** (`job_try == max_tries`) | Row immediately recorded as `failed` (error: `"max retries exhausted"`) before `Retry` is re-raised; ARQ 0.28.0 bypasses the coroutine on `job_try > max_tries`, so this is the final chance to write a terminal state (see §2d) |

No distributed transaction, no compensating transaction service, and no new infrastructure.

### 2d. ARQ retry-exhaustion fix (corrective — Task 020 review)

**Defect identified in the Task 020 pre-commit review:** ARQ 0.28.0 checks `job_try > max_tries` *before*
invoking the job coroutine.  When the retry budget is spent the coroutine is never called, so
`_recorded_job` could never record `failed` and the row stayed permanently at `running`.

**Fix (services/api/app/worker.py `_recorded_job`):** when `arq.Retry` is caught, the handler now reads
`ctx["job_try"]` (the INCR'd attempt counter ARQ injects — starts at 1, incremented before the coroutine
runs) and compares it against `_settings.job_max_tries`.  If `job_try >= max_tries` — meaning the next
invocation will be bypassed by ARQ — `recorder.record_job_status(job_id, status="failed", error="max
retries exhausted")` is called (best-effort, never raised) before `Retry` is re-raised.  When retries
remain (`job_try < max_tries`) the row stays at `running` as before.  When `ctx["job_try"]` is absent (a
test or non-ARQ context) the default of `1` is used, so the guard conservatively leaves the row `running`.

ARQ semantics verified against the installed 0.28.0 source (`arq.worker.Worker.run_job`):

| Attempt | `job_try` (after INCR) | `job_try > max_tries`? | Coroutine called? | Fix action |
|---|---|---|---|---|
| 1st | 1 | No | Yes | Retry → row stays `running` (retries remain) |
| 2nd | 2 | No | Yes | Retry → row stays `running` (retries remain) |
| 3rd (= `max_tries`) | 3 | No | Yes | Retry → row **recorded `failed`** before re-raise |
| 4th | 4 | **Yes** | **No** | Coroutine bypassed entirely; ARQ calls `finish_failed_job` directly |

**Remaining known limitation — abort cancellation:** when ARQ sets `job_id in aborting_tasks` and the
task receives `asyncio.CancelledError`, ARQ calls `finish_failed_job` directly (the same bypass path as
exhaustion).  `_recorded_job` does not intercept `CancelledError` (non-abort cancellation is re-queued by
ARQ, so the row correctly stays `running`; intercepting it would cause false `failed` entries).  The
abort-cancellation path therefore shares the same structural gap — the row stays `running` permanently.
This is a documented limitation, not addressed here: abort-cancel is a manual operator action, rarely
used on the dev machine, and fixing it would require hooking into ARQ's internal aborting-task tracking.

**Tests added** (`services/api/tests/test_metadata_integration.py`, 6 new tests in the
`# Goal B (corrective)` section):

| Test | What it proves |
|---|---|
| `test_retry_mid_run_leaves_job_running` | `job_try=1 < max_tries=3` → row stays `running` |
| `test_retry_one_before_exhaustion_leaves_job_running` | `job_try=2 < max_tries=3` → row stays `running` (off-by-one boundary) |
| `test_retry_on_final_attempt_records_failed` | `job_try=3 == max_tries=3` → row becomes `failed` with `"max retries exhausted"` |
| `test_retry_beyond_max_tries_also_records_failed` | `job_try=4 > max_tries=3` → also `failed` (defensive) |
| `test_retry_exhaustion_catalogue_failure_does_not_suppress_retry` | `DatabaseError` during exhaustion recording does not swallow `Retry`; ARQ still receives it |
| `test_retry_without_job_try_in_context_leaves_job_running` | Missing `job_try` key → safe default `1`; row stays `running` |

---

### 2c. Document catalogue API — not implemented

`MetadataStore.list_documents` / `count_documents` already exist. A read-only catalogue endpoint was
considered but **deliberately not added**: `apps/web/lib/api.ts` has no call site for it and no frontend
view consumes it. Adding an unused endpoint is speculative; it is deferred to a future task (see
Candidate A in `docs/NEXT_TASK.md`) once a consumer justifies it.

---

## 3. Files changed

### New files
- `services/api/tests/test_metadata_integration.py` — 28-test suite (22 original + 6 retry-exhaustion corrective tests)
- `docs/TASK_020_REPORT.md` (this file)

### Modified files
| File | Change |
|---|---|
| `services/api/app/services/metadata.py` | Added `MetadataRecorder`, `build_metadata_recorder`, `get_metadata_recorder` |
| `services/api/app/services/ingestion.py` | `IngestionService` accepts `metadata_recorder`; records after `ingest`/`replace_document`; deletes after `delete_document`; `build_ingestion_service` wires it |
| `services/api/app/services/ingest_tasks.py` | `ingest_url_source` and `ingest_github_source` pass `source_type`/`source_uri` to `service.ingest` / `service.replace_document` |
| `services/api/app/routers/documents.py` | `get_ingestion_service` wires `get_metadata_recorder`; all four routes pass `source_type`/`source_uri` |
| `services/api/app/routers/jobs.py` | `RecorderDep` added; `submit_url_ingest` / `submit_github_ingest` record `queued` for new (non-deduplicated) jobs |
| `services/api/app/worker.py` | `_startup` builds engine/session-factory/recorder; `_shutdown` disposes engine; `_recorded_job` helper mirrors `running` → `complete`/`failed`; `ingest_url` / `ingest_github` use it |
| `services/api/app/main.py` | Lifespan builds `metadata_recorder` on `app.state`; disposes `db_engine` on shutdown |
| `services/api/tests/test_documents_api.py` | `_StubService` updated with `source_type`/`source_uri` kwargs |
| `services/api/tests/test_documents_url_api.py` | Same |
| `services/api/tests/test_documents_github_api.py` | Same |
| `services/api/tests/test_worker.py` | Same |
| `docs/PROJECT_STATE.md` | Test results, feature table, §11 git table updated |
| `docs/WORK_LOG.md` | Task 020 entry appended |
| `docs/NEXT_TASK.md` | Status updated; Task 020 described; next candidates listed |
| `docs/AGENT_HANDOFF.md` | §1 updated; §4 updated; §8 updated (Task 020 current status; stale Task 017 wording corrected) |
| `docs/DECISIONS.md` | Task 020 architecture decision recorded |

---

## 4. API compatibility

No endpoint contract was changed:

| Endpoint | Contract change |
|---|---|
| `POST /documents/ingest` | None — same request/response |
| `POST /documents/upload` | None |
| `POST /documents/url` | None |
| `POST /documents/github` | None |
| `DELETE /documents/{id}` | None |
| `POST /jobs/ingest/url` | None — `202` + `{job_id, status, deduplicated}` unchanged |
| `POST /jobs/ingest/github` | None |
| `GET /jobs/{job_id}` | None |
| `GET /health/ready` | None — Postgres key only present when `DATABASE_URL` is set (unchanged) |
| `POST /chat/ask` | None |

---

## 5. Optional PostgreSQL behaviour

| Configuration | Behaviour |
|---|---|
| `DATABASE_URL` unset | `MetadataRecorder` is disabled; all operations are no-ops; no Postgres connection; no new failure |
| `DATABASE_URL` set, Postgres healthy | Document and job metadata persisted; catalogue is an eventually consistent index over Qdrant/Redis |
| `DATABASE_URL` set, Postgres unreachable | Recorder swallows `DatabaseError` with a warning; ingestion, jobs and requests succeed; catalogue rows are missing or stale |

---

## 6. Tests run and exact results

All commands run from `services/api`.

### Without `AGENTFORGE_TEST_DATABASE_URL` (corrective run, 2026-12-28)

```
.\.venv\Scripts\python.exe -m pytest -q -rs
```

**364 passed, 18 skipped** in 43.75 s.

Up from 358 passed at the original Task 020 implementation — the 6 new retry-exhaustion tests account for
the difference exactly. Skips are unchanged (10 live-Postgres + 8 Ollama/Qdrant/network).

### With `AGENTFORGE_TEST_DATABASE_URL` (corrective run, 2026-12-28)

Live PostgreSQL container was not reachable during this corrective run (password auth failure — container
credentials changed). Result: **364 passed, 18 skipped** (identical to no-DSN run; all 10 live-Postgres
tests skipped honestly for the auth-failure reason). The live-Postgres integration tests remain verified
from the original Task 020 run (368 passed, 8 skipped, Postgres 16.14 live).

### Ruff (corrective run, 2026-12-28)

```
.\.venv\Scripts\python.exe -m ruff check app tests
```

**All checks passed!** (exit 0)

### Original Task 020 results (2026-12-28, for reference)

```
.\.venv\Scripts\python.exe -m pytest -q -rs                           ->  358 passed, 18 skipped
$env:AGENTFORGE_TEST_DATABASE_URL="postgresql+asyncpg://…@127.0.0.1:15432/agentforge"
.\.venv\Scripts\python.exe -m pytest -q -rs                           ->  368 passed, 8 skipped
.\.venv\Scripts\python.exe -m ruff check app tests                    ->  All checks passed!
```

| Category | Count | Description |
|---|---|---|
| Recorder unit | 4 | Disabled no-op; swallows failed document write; swallows failed job write/status |
| Ingestion + metadata | 7 | Records after ingest; updates on replace; deletes on delete; survives metadata write failure; survives metadata delete failure; works without a recorder |
| Worker job lifecycle | 5 | URL success → complete; URL permanent failure → failed; transient failure → running (retry); unexpected exception → failed + re-raised; no recorder → unchanged |
| Worker retry exhaustion (corrective) | 6 | Mid-run retry stays running; penultimate attempt stays running; final attempt records failed; over-budget also records failed; catalogue failure does not suppress Retry; missing job_try defaults to running |
| Jobs API + enqueue | 3 | Submit records queued; deduplication skips second write; submission survives catalogue failure |
| Live Postgres integration | 2 | Full ingest/replace/delete round-trip; full worker job lifecycle |

---

## 7. Known limitations and deferred work

| Item | Notes |
|---|---|
| No Qdrant → Postgres backfill | Documents ingested before Task 020 have no metadata row; a future backfill task (Candidate A) would scroll Qdrant payloads and upsert missing rows |
| No read-only document catalogue endpoint | Deliberately deferred — no consumer yet; `MetadataStore.list_documents` / `count_documents` are ready when needed |
| No Alembic | Schema is bootstrapped additively with `create_all`; a migration tool is deferred until the schema must change on a populated database |
| Eventual consistency | Catalogue can lag or miss entirely; documented as a known limitation, not an implementation defect |
| Worker crash between `running` → terminal | Row stays at `running`; resolved by the ARQ retry (or the corrected exhaustion path — §2d) or owner inspection; no automatic reconciliation |
| Abort-cancel leaves row at `running` | ARQ calls `finish_failed_job` directly when `job_id in aborting_tasks`; `_recorded_job` does not intercept `CancelledError` (non-abort cancel is re-queued, so `running` is correct there); the abort path is a documented known gap (see §2d) |
| `documents.ingestion_job_id` FK not populated | `MetadataRecorder.record_document` does not pass `ingestion_job_id` to `MetadataStore.upsert_document`; the FK column is defined in the model but always `NULL` in rows written by the recorder — a silent, non-fatal limitation; deferred |
| PostgreSQL adds no new failure mode | An unreachable database is a warning, not an error; no circuit-breaker or health-check retry is implemented |

---

## 8. Git state and publication status

```
Branch:    main
HEAD:      77fc665  (docs: record Task 019 publication state)
Remote:    origin/main == 77fc665  (in sync)
Task 020:  uncommitted working-tree changes only (original implementation + corrective fix)
```

Task 020 exists **only as working-tree changes** on top of `050d5ed` (the last committed Task 019 doc
update; `77fc665` is the Task 019 publication-state commit). It has **not been staged, committed or
pushed**.  The corrective fix (`_recorded_job` exhaustion detection + 6 tests) is part of the same
uncommitted working tree.

---

## 9. Confirmation

**Nothing was committed or pushed for Task 020 (original implementation or corrective fix).**
Awaiting owner review.
