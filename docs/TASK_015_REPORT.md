# Task 015 Report — Asynchronous ingestion with ARQ and Redis

**Date:** 2026-12-27
**Status:** Complete, reviewed, verified live (323 passed, 0 skipped), **committed and pushed** (`17e985a` feature + `3036cdf` docs; HEAD `3036cdf`).
**Owner-approved dependencies:** `arq`, `redis` (the only new dependencies).

This report follows the 14 items requested in the Task 015 specification.

---

## 1. Architecture and design decisions

Task 015 adds an **additional, asynchronous path** on top of the existing synchronous ingestion
services; it does not replace or change them. The synchronous `/documents/*` endpoints keep the exact
contracts and tests they had before.

- **A dedicated ARQ worker process** (`app/worker.py`) consumes jobs from the **already-running Redis 7**
  container on a namespaced queue (`agentforge:jobs`). The API and the worker share this queue name and
  the job-function names through `app/services/queue.py`, so they can never drift apart.
- **No ingestion logic is duplicated.** Both the synchronous routes and the background jobs call the
  same compositions in the new `app/services/ingest_tasks.py` (`ingest_url_source` /
  `ingest_github_source`), which in turn use the existing `url_fetch`, `github_fetch` and
  `IngestionService`. A source ingested in the background behaves identically to one ingested inline
  (same SSRF guard, same file selection, same deterministic ids, same failure-safe replacement and
  stale-file pruning).
- **Worker lifecycle.** `on_startup` builds the shared HTTP client, the dedicated fetch client and the
  Qdrant client **once**, and stores them plus the `IngestionService` in the job context; `on_shutdown`
  closes both HTTP clients. Clients are **not** rebuilt per job. ARQ itself owns the Redis connection
  (`ctx["redis"]`).
- **The queue name uses a namespace** (`agentforge:jobs`) so AgentForge jobs are isolated from any other
  user of the same Redis instance.
- **Job arguments stay small.** Only the source reference (URL / repository), an optional id and small
  metadata travel through Redis. **Uploaded file bytes are never enqueued**; async ingestion is offered
  for URL and GitHub only (the two sources whose fetching is safe to run detached from the request). No
  credentials or tokens are passed as job arguments.
- **Deterministic, deduplicated job ids.** The job id is a sha256 of the function name plus its
  canonical argument payload (`f"{function}:{digest}"`). ARQ refuses to enqueue a job whose id (or
  stored result) already exists, so re-submitting an identical request reuses the existing job instead
  of ingesting the source twice. The id is a hash, so no URL/token/metadata value is exposed in it.
- **Sanitised status view.** `app/services/queue.py::get_job_status` maps ARQ's internal states onto
  `queued` / `running` / `complete` / `failed` / `not_found` and **never returns a traceback or raw
  exception** — a structured `{"status": "failed", "reason": ...}` result surfaces the worker's own
  controlled reason, and an unexpected exception surfaces only a generic `"job failed"`.

## 2. Dependencies added

Added to `services/api/pyproject.toml` (range-pinned, as required):

```
arq>=0.26,<1.0
redis>=5.0,<6.0
```

- `arq` is the async job queue (on the approved stack in `AGENTS.md` §3); `redis` is ARQ's own
  transport client. Both were installed in `services/api/.venv` (arq 0.28.0, redis 5.3.1).
- No other dependency was added; no lockfile exists in this project, so none was changed.
- Justified in `docs/DECISIONS.md` (Task 015 entry).

## 3. Worker implementation and startup command

`services/api/app/worker.py` defines:

- `ingest_url(ctx, *, url, document_id=None, metadata=None)` and
  `ingest_github(ctx, *, repository_url, ref=None, document_id=None, metadata=None)` — the two job
  coroutines, registered under the shared names `ingest_url` / `ingest_github`.
- `_startup` / `_shutdown` — build and close the shared clients (see §1).
- `class WorkerSettings` — a plain class (ARQ's settings contract; there is no `WorkerSettings` base
  class): `functions`, `on_startup`, `on_shutdown`, `redis_settings`, `queue_name`, `max_jobs`,
  `job_timeout`, `keep_result`, `max_tries`, `retry_jobs=True`. Each function carries a per-function
  `max_tries`.

**Start the worker from `services/api`:**

```powershell
cd services\api
.\.venv\Scripts\python.exe -m arq app.worker.WorkerSettings
```

For a one-shot drain (used by the live check): pass `burst=True`.

## 4. Job submission and status API contracts

Thin HTTP layer in `services/api/app/routers/jobs.py` over `app/services/queue.py`.

**Submit (returns `202 Accepted`):**

- `POST /jobs/ingest/url` — body `{url (non-empty), document_id?, metadata?}`.
- `POST /jobs/ingest/github` — body `{repository_url (non-empty), document_id?, ref?, metadata?}`.

Response:

```json
{"job_id": "ingest_url:<sha256-hex>", "status": "queued", "deduplicated": false}
```

`deduplicated` is `true` when an identical job was already queued or its result is still retained.

**Status:**

- `GET /jobs/{job_id}` → `200`

```json
{"job_id": "...", "status": "queued|running|complete|failed", "result": {...}|null, "error": "..."|null}
```

- Unknown or expired id → `404` `{"detail": "job not found or result expired"}`.
- Redis unavailable during submission or status → `503` `{"detail": "job queue unavailable"}`.
- Invalid submission (blank/missing source) → `422` **before enqueueing** (nothing is queued).

Result summary when complete:
`{"status": "complete", "source": "url", "document_id": ..., "chunks": N}` or, for GitHub,
`{"status": "complete", "source": "github", "files_selected": ..., "files_processed": ...,
"files_skipped": ..., "files_failed": ..., "total_chunks": ...}`.

## 5. Supported async ingestion sources

- **URL** — `POST /jobs/ingest/url` (fetch behind the Task 012 SSRF guard, then ingest).
- **GitHub repository** — `POST /jobs/ingest/github` (resolve ref → list tree → per-file guarded fetch
  → ingest each file with replace-on-reingest and stale-file pruning).

Direct text and uploaded-file bytes are intentionally **not** queued (uploads remain synchronous), so
Redis job arguments stay small.

## 6. Retry, timeout and failure semantics

- **Permanent validation failures do not retry.** Invalid URL/scheme/credentials/non-public address,
  unsupported or oversize content, invalid repository reference, an empty extracted text — all return a
  controlled `{"status": "failed", "reason": ...}` result and are **not** retried (retrying bad input
  can never succeed).
- **Transient failures are retried with backoff.** A dependent-service failure (`OllamaError`,
  `QdrantError`) or an upstream `5xx` (`FetchError`/`GitHubError` with `status_code >= 500`) raises
  `arq.Retry(defer=job_retry_defer_seconds)`, so ARQ re-runs the job after a delay, up to
  `job_max_tries` (default 3). Only after the retries are exhausted is the job marked failed.
- **Zero-progress GitHub runs are transient, not "complete".** Because the shared composition
  (`ingest_github_source`) records per-file embed/store failures in the summary rather than raising, a
  repository run that ingested **no** file while at least one failed (`files_processed == 0` and
  `files_failed > 0`) raises `arq.Retry` — a total Ollama/Qdrant outage or a repeated upstream `5xx`
  is retried as a whole job (bounded by `job_max_tries`), so a job never reports a false `complete`
  for a run that ingested nothing. A run that processed **at least one** file still returns
  `complete` (a single bad file is not fatal), and a run with no selected files (0 processed, 0
  failed) also stays `complete`. See §15.
- **Unexpected exceptions are not retried** — ARQ records the job failed and the status endpoint
  reports it with a generic message (no traceback). A worker crash cannot report a job as completed:
  ARQ only writes the stored result after the coroutine returns successfully.
- **Bounded timeout and concurrency.** `job_timeout_seconds` (default 300) bounds a single job;
  `job_max_concurrency` (default 2) bounds how many run at once on the 4 GB-VRAM dev machine.
- **Duplicate prevention.** Deterministic job ids (see §1) prevent re-submitting the same source while
  its job is tracked by Redis, and the underlying deterministic document identity + failure-safe
  replacement prevents duplicate chunks if a source is ingested again by any path.
- **Delivery semantics.** "At-least-once" for transiently-retried jobs: a job that failed mid-way may
  be retried, and because ingestion replacement is failure-safe the retry converges on a single correct
  document. This is **not** exactly-once — a crash between writing chunks and returning is retried.

## 7. Redis health integration

- `GET /health` stays a **liveness** probe: it never contacts a dependency and always returns `200`.
- `GET /health/ready` now checks **Ollama, Qdrant and Redis**. Each is reported under its own key
  (`{"ollama": ..., "qdrant": ..., "redis": "ok"|"unavailable"}`) and the probe returns `503` if any is
  unavailable. The Redis check is `asyncio.wait_for(pool.ping(), timeout=READINESS_TIMEOUT_SECONDS)`
  through the lifespan-managed ARQ pool, so a hung Redis degrades readiness promptly.
- **What readiness verifies:** Redis is reachable, so a job can be enqueued. **What it cannot verify:**
  whether a worker process is actually running and consuming the queue. The probe deliberately does not
  conflate "Redis up" with "a worker alive" (documented in `app/routers/health.py`). Postgres is still
  not checked (no client yet).

## 8. Changed files

Created:

- `services/api/app/worker.py` — ARQ worker entry point + job functions + lifecycle.
- `services/api/app/services/queue.py` — enqueue/status wrapper, job names, dedupe ids, sanitised view.
- `services/api/app/services/ingest_tasks.py` — shared URL/GitHub ingestion compositions (used by API
  and worker).
- `services/api/app/routers/jobs.py` — submit/status endpoints.
- `services/api/tests/test_jobs_api.py`, `services/api/tests/test_worker.py` (new tests).

Modified:

- `services/api/app/clients.py` — `build_redis_settings`, `create_redis_pool`, `get_redis_pool`.
- `services/api/app/config.py` — Redis + `job_*` settings, `_validate_redis`, default `redis_url`
  switched to `127.0.0.1` (see §12).
- `services/api/app/main.py` — best-effort Redis pool in the lifespan, `QueueError` → 503 handler,
  `jobs` router registered.
- `services/api/app/routers/health.py` — Redis readiness check.
- `services/api/app/routers/documents.py` — URL/GitHub handlers now call the shared `ingest_tasks`
  compositions (no contract change).
- `services/api/tests/test_health.py` — rewritten with a Redis fake + timeout coverage.
- `services/api/pyproject.toml` — `arq` + `redis`.
- `services/api/.env.example`, `.env.example` (root) — Redis + `job_*` block; `REDIS_URL` uses
  `127.0.0.1`.
- `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `docs/PROJECT_STATE.md`,
  `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`, and this report.

## 9. Tests added and actual full pytest results

New/rewritten tests (all deterministic, no live Redis required — a hand-built in-memory fake ARQ pool
and `httpx.MockTransport` + a fake DNS resolver):

- `tests/test_jobs_api.py` (~15 tests): successful URL/GitHub submission (`202` + deterministic id,
  URL hidden from the body); deduplicated resubmission; blank/missing source rejected (`422`,
  **nothing enqueued**); `503` when Redis is unavailable at submission and at status; status
  `queued`/`running`/`complete`; failure hides the exception (`"job failed"`) and never leaks the raw
  detail; a structured worker reason is surfaced; unknown id → `404`.
- `tests/test_worker.py` (~14 tests): URL success (metadata `source_url`, shared composition);
  permanent failures (bad scheme, private address, `ValueError` "no usable content") **not** retried;
  transient failures (`ConnectError`, `OllamaError`, `QdrantError`) raise `Retry` with the configured
  defer; GitHub success (`document_id == "github:owner/repo:README.md"`); invalid reference permanent;
  upstream `5xx` retried; a **partial** failure (≥1 file ingested) completes while a **zero-progress**
  run retries (see §15); startup wires clients and shutdown closes them; `WorkerSettings` registers
  exactly `{ingest_url, ingest_github}` with the configured limits.
- `tests/test_health.py` (rewritten): `/health` stays `200` with all dependencies (incl. Redis) down;
  `/health/ready` healthy; Qdrant unavailable/timeout/unhealthy; Ollama unreachable; Redis unavailable
  and Redis timeout (monkeypatched 0.05 s budget); both down.

**Actual commands and output (from `services/api`):**

```
.\.venv\Scripts\python.exe -m pytest -q -rs
319 passed in 59.97s
```

(After the Task 015 reliability review in §15 the suite is **323 passed in 62.96s** — see §15.)

(Up from 289 in Task 014; all live Ollama/Qdrant/ingestion/RAG/upload/GitHub round-trips still ran,
0 skipped.)

## 10. Ruff results

```
.\.venv\Scripts\python.exe -m ruff check app tests
All checks passed!
```

## 11. Live integration results

Live infra was confirmed up (`agentforge-redis`/`agentforge-qdrant`/`agentforge-postgres` healthy;
approved Ollama models installed). A temporary one-shot end-to-end check was run from `services/api`
(real Redis + a real ARQ worker in `burst` mode + real Ollama embeddings + a real Qdrant write; only the
**untrusted external fetch** was mocked, so no arbitrary internet host was contacted). Actual output:

```
collection ensured: False
submitted: ingest_url:b7e931ead19049a6325257d490ec5a86 created: True
status: complete
result: {'status': 'complete', 'source': 'url', 'document_id': 'live-e2e-015', 'chunks': 1}
error: None
cleanup removed chunks: 1
```

This exercises the full path: API enqueue → Redis → ARQ worker pickup → guarded fetch (mocked upstream)
→ Ollama embedding → Qdrant upsert → status query → deletion of the written document. The temporary
script was deleted after the run (it is not part of the change set).

## 12. Known limitations

- **Async ingestion covers URL and GitHub only.** Uploaded-file bytes and direct text are not queued;
  uploads remain synchronous (no temp-file lifecycle was introduced).
- **"At-least-once", not exactly-once** (see §6).
- **A worker must be started separately.** `docker compose up` starts Redis but not the worker; the
  worker is a manual/one-off process (documented commands in the README).
- **Readiness does not verify a worker is running** (only that Redis is reachable).
- **No job-cancellation or progress endpoint**, no per-job logs, and no Postgres job table (jobs live
  in Redis; a completed job's result expires after `job_result_retention_seconds`, default 3600).
- **No retry-forever/dead-letter queue** — retries are bounded by `job_max_tries`.
- **Redis URL must use `127.0.0.1`, not `localhost`.** The Redis Docker service is bound to the IPv4
  loopback; on Windows `localhost` resolves to `::1` first and the IPv6 connect hangs, so the default
  was corrected to `redis://127.0.0.1:6379/0` (discovered during the live check). This is a real
  environment constraint on the documented dev machine, not a code defect.

## 13. Recommended next task

Two natural candidates (either is a separate, approvable task):

1. **Frontend ingestion + jobs UI** — a Next.js form to submit URL/GitHub ingestion and poll
   `GET /jobs/{id}`, surfacing queued/running/complete/failed. It makes the new async path demoable.
2. **Postgres metadata layer** (sources / documents / jobs) — persist catalogue state now that several
   ingestion sources and background jobs exist; would also give jobs a durable history beyond Redis's
   result-retention window.

`docs/NEXT_TASK.md` proposes option 1 and marks it awaiting owner approval.

## 14. Final Git status and confirmation

- The change set was committed and pushed to `origin/main` as two commits — `17e985a`
  (`feat(api): add asynchronous ingestion jobs`: `worker.py`, `services/queue.py`,
  `services/ingest_tasks.py`, `routers/jobs.py`, `tests/test_jobs_api.py`, `tests/test_worker.py`,
  `clients.py`, `config.py`, `main.py`, `routers/health.py`, `routers/documents.py`,
  `tests/test_health.py`, `pyproject.toml` and both `.env.example` files) and `3036cdf`
  (`docs: record Task 015 reliability review`). Clean fast-forward: `13a7709..3036cdf  main -> main`.
- No secrets were committed or exposed; no paid service was introduced; the existing synchronous
  ingestion behaviour was not changed.
- No destructive Git operations were used (no force-push, rebase, reset, clean or stash).
- Branch `main`, HEAD `3036cdf`; local `main` is **in sync** with `origin/main` and the working tree is
  clean. The post-implementation reliability review follows in §15.

## 15. Reliability review (post-implementation, 2026-12-27)

A final end-to-end reliability review was performed against the **actual ARQ source** (not
assumptions). Findings:

1. **Zero-progress GitHub runs reported a false `complete` (Medium — fixed).** `ingest_github_source`
   swallows per-file Ollama/Qdrant failures into the summary, so a total embedding/vector outage
   returned `{"status": "complete", "files_processed": 0}` — a success ARQ would never retry. Fixed:
   `app/worker.py::ingest_github` raises `arq.Retry` when `files_processed == 0 and files_failed > 0`
   (see §6 and `docs/DECISIONS.md`). A partial run (≥1 file ingested) still returns `complete`; a run
   with no selected files (0 processed, 0 failed) also stays `complete`. A stale test that asserted the
   old "always completes" behaviour was corrected.
2. **Deduplication, retry and retention semantics — verified correct (no change).** Confirmed from
   `arq/connections.py` / `arq/worker.py`:
   - `enqueue_job` performs a transactional `WATCH` on the job key and checks
     `exists(job_key, result_key)`; on any existing key it returns `None`, so **two simultaneous
     identical submissions cannot create two jobs** (a `WatchError` on the race also returns `None`).
   - Dedup holds while the job is **queued or running** (the job key exists) and while its **result is
     retained** (the result key carries the `keep_result` TTL); once the result expires a re-submission
     starts a fresh job. Distinct sources/metadata hash to distinct ids.
   - A raised `arq.Retry` is re-queued with the deferral; an unexpected exception finishes the job
     failed **without** retry; retries are exhausted once `job_try > max_tries`
     (`JobExecutionFailed`, `success=False` → status `failed`). `finish_job` / `finish_failed_job`
     delete the job key and set the result key with the retention TTL.
   - Ingestion is idempotent (deterministic, commit-free ids + failure-safe replacement), so a retry
     converges on the same documents — at-least-once delivery is safe.
   - The status view never exposes a traceback or upstream detail (a raw exception → `"job failed"`).
3. **Limitations (unchanged):** job status lives only in Redis (no Postgres job table, no
   cancellation/progress/long-term history); readiness verifies Redis reachability, not that a worker
   is alive; the dedupe id is deterministic but not a lock.

**Regression tests added** (`tests/test_worker.py`, `tests/test_jobs_api.py`): partial failure completes
vs. zero-progress retries (both asserting the configured `Retry` defer); concurrent identical
submissions queue one job; distinct sources are not deduplicated; a re-submission after the result
expires starts a fresh job.

**Actual review results** (from `services/api`):

```
.\.venv\Scripts\python.exe -m pytest tests/test_worker.py tests/test_jobs_api.py -q
32 passed in 4.53s

.\.venv\Scripts\python.exe -m pytest -q -rs
323 passed in 62.96s

.\.venv\Scripts\python.exe -m ruff check app tests
All checks passed!
```

At review time no commit and no push had been performed; the reviewed change set was subsequently
published (see §14). No destructive Git operations were used.
