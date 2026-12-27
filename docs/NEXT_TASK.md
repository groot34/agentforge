# Next Task — Task 015: Asynchronous ingestion via an ARQ/Redis job queue

**Status:** Proposed · **awaiting owner approval.** There is no other approved task at this time.
Task 014 (Qdrant readiness integrated into `/health/ready`) is complete and **verified live**
(289 passed, 0 skipped) but **not committed** (the workspace holds the Task 014 change set). Task 013
(GitHub repository ingestion source) is complete, verified live (282 passed, 0 skipped) and **published**
(`ab5b8b8` + `92cfd74`). Task 012 (URL ingestion + SSRF guard + connection pinning) is complete, verified
live and **published** (`d35efa7` + `d95b0d0`).

---

## 1. Objective

Make ingestion **asynchronous**: accept an ingestion request, enqueue it as a job on Redis, and return a
job id immediately so the client can poll for status, instead of blocking the HTTP request until every
chunk is embedded and stored. This is the natural next big step now that all three ingestion sources
(GitHub, URL, upload) exist and a GitHub repository ingestion can hold a request open while it fetches and
embeds many files.

The existing synchronous endpoints and services stay intact and unchanged; the queue is an **additional**
path on top of them (`IngestionService` is reused, not rewritten), so nothing about current behaviour is
lost or altered.

## 2. Background

- `app/services/ingestion.py::IngestionService` already does chunk → embed → store with rollback and is
  reused by every source route. A worker can call the same service.
- Redis 7 is already running (infra Compose) but no client exists yet; `ARQ` is on the approved stack in
  `AGENTS.md` §3. Adding `arq`/`redis` clients is a **new dependency** and therefore must be justified in
  `docs/DECISIONS.md` and approved by the owner before this task begins.
- `AGENTS.md` §8 requires unit tests to run without a live server: the queue must be mockable and the tests
  must not need a live Redis.
- Keep infra ports bound to `127.0.0.1`; no new infrastructure beyond the already-running Redis.

## 3. Exact scope (proposed)

1. Add the Redis connection + ARQ worker settings, wired into the FastAPI lifespan the same way the HTTP and
   Qdrant clients are (one lifecycle location).
2. Add a job-enqueue path and a status endpoint (e.g. `POST /jobs/ingest` → `202` + `{"job_id": ...}` and
   `GET /jobs/{job_id}` → status/result), reusing the existing ingestion services.
3. A worker function that runs the existing ingestion service for a queued request.
4. Tests: enqueue (mocked queue), status transitions (queued → running → done/failed), worker runs the
   existing service, and a liveness/error path when the queue is unavailable. No live Redis required.
5. Reflect the new dependency + its justification in `docs/DECISIONS.md`.

**Explicitly out of scope:** changing the existing synchronous endpoints' contracts; LangChain/LangGraph;
new parsing formats; any paid service.

## 4. Files likely to be modified / created

- `services/api/app/clients.py` — Redis pool lifecycle (alongside the existing clients).
- `services/api/app/worker.py` (new) — ARQ worker settings + task functions.
- `services/api/app/services/queue.py` (new) — thin enqueue/status wrapper.
- `services/api/app/routers/jobs.py` (new) — enqueue + status endpoints.
- `services/api/app/config.py` — `redis_url` (+ any worker settings).
- `services/api/app/main.py` — lifespan wiring.
- `services/api/tests/test_jobs_api.py`, `services/api/tests/test_worker.py` (new).
- `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`,
  `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md` and a `docs/TASK_015_REPORT.md` if the owner asks for one.

## 5. Acceptance criteria (proposed)

- Ingestion can be submitted and polled without holding the HTTP request open.
- The existing synchronous endpoints and all their tests keep passing unchanged.
- `pytest -q` green; `ruff check app tests` clean; the new dependency is recorded in `docs/DECISIONS.md`
  and approved.

## 6. Testing requirements

- Unit tests must not require a live server, Redis or downloaded models (mock the queue / use
  `httpx.MockTransport`).
- Any live test may skip only when a service is genuinely absent.
- Record actual observed output; never fabricate results.

## 7. Dependencies & blockers

- **Blocked on:** owner approval — in particular approval of the new `arq`/`redis` dependency (per
  `AGENTS.md` §9, any new dependency needs explicit approval and a `docs/DECISIONS.md` entry).
- Requires the running Redis container for the manual/worker verification; the unit tests need it not.

## 8. Alternatives (if the owner prefers a different order)

- **(b) Hybrid/keyword retrieval + reranking** — improve answer quality for the existing RAG loop; no new
  infrastructure.
- **(c) Postgres metadata layer** (sources / documents / jobs) — persist catalogue state now that several
  ingestion sources exist.

Publishing Task 014 (feature + docs commits) is also still pending owner approval. Each option is a
separate, approvable task.
