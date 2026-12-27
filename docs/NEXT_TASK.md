# Next Task — Task 014: Wire the Qdrant readiness probe into `/health/ready`

**Status:** Proposed · **awaiting owner approval.** There is no other approved task at this time.
Task 013 (GitHub repository ingestion source: `POST /documents/github` + `app/services/github_fetch.py`,
incl. the reliability/security and versioning reviews) is
complete, **verified live** (282 passed, 0 skipped) and **not committed** (the workspace holds the Task 013
change set). Task 012 (URL ingestion + SSRF guard + connection pinning) is complete, verified live and
**published** (`d35efa7` + `d95b0d0`). Task 011 (file upload) is complete, verified live and **published**
(`e8da3b0` + `c9fe25d`). Task 010 (retrieval + RAG + `POST /chat/ask`) is complete, verified live and
**pushed** (`03ad032` + `7f44cab`).

---

## 1. Objective

Make `GET /health/ready` report the **whole** dependency set, not just Ollama. Today readiness checks
Ollama alone even though the vector and document endpoints also depend on Qdrant; a Qdrant outage is only
discovered when a vector request fails with 503. Add a Qdrant readiness check so `/health/ready` returns
503 when Qdrant is unreachable, using the existing `QdrantClient.is_ready` probe that already exists but is
not wired in.

This is deliberately a **small, high-value** task: it closes an observability gap flagged since Task 008
(`docs/PROJECT_STATE.md` §8: "`/health/ready` checks Ollama only; the Qdrant readiness probe
(`QdrantClient.is_ready`) exists but is not yet wired into `/health/ready`"), adds no dependency like the
existing health checks, and touches only the health path plus its tests.

## 2. Background

- `app/routers/health.py` implements `GET /health` (liveness) and `GET /health/ready` (readiness). Readiness
  currently probes Ollama only; `app/services/qdrant.py::QdrantClient.is_ready` exists and is unit-tested
  (Task 008) but unused by the health route.
- `AGENTS.md` §8 requires unit tests to run without a live server (use `httpx.MockTransport`), so the new
  probes must be injectable/mockable. Keep the existing liveness semantics unchanged (liveness must **not**
  fail because a downstream dependency is down).
- Keep infra ports bound to `127.0.0.1`; add no new dependency and no paid service.

## 3. Exact scope

1. Extend `GET /health/ready` to also probe **Qdrant** (via `QdrantClient.is_ready`) and report each
   dependency's status in the response body. Failure of **any** required dependency ⇒ **503**; otherwise
   **200**.
2. Keep `GET /health` (liveness) unchanged in behaviour — it must stay independent of downstream services.
3. Wire the probe through the existing lifespan-managed client lifecycle (dependency injection), so unit
   tests can supply a mock transport without a live Qdrant.
4. Tests: unit/API tests for ready = 200 (all up), ready = 503 (Ollama down), ready = 503 (Qdrant down),
   and a liveness test proving `/health` stays 200 with dependencies down. Mock the transport; no live
   server required. Do not add a live-only test unless it can skip honestly when a service is absent.
5. Consider (only if trivially in scope): including a concise per-dependency status object in the response
   (e.g. `{"status": "ready", "checks": {"ollama": "ok", "qdrant": "ok"}}`).

## 4. Files likely to be modified

- `services/api/app/routers/health.py` — add the Qdrant readiness probe.
- `services/api/app/main.py` / `services/api/app/clients.py` — only if the probe needs a wiring change
  (it should reuse the existing Qdrant client dependency).
- `services/api/tests/test_health.py` — add the ready/liveness cases (mocked transport).
- `README.md`, `docs/ARCHITECTURE.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`,
  `docs/AGENT_HANDOFF.md` — reflect the new readiness semantics; a `docs/TASK_014_REPORT.md` if the owner
  asks for one.

## 5. Acceptance criteria

- `GET /health/ready` returns **200** only when Ollama **and** Qdrant are reachable, and **503** otherwise;
  `GET /health` remains **200** (liveness) regardless.
- The response body reports per-dependency status.
- `pytest -q` green; `ruff check app tests` clean; **no new dependency**; no change to the vector,
  document, upload, URL, GitHub or chat endpoints.
- No ARQ/Redis jobs, no Postgres schema, no changes to the ingestion or RAG pipeline.

## 6. Testing requirements

- Unit tests must not require a live server or downloaded models (use `httpx.MockTransport`).
- Any live test may skip only when a service is genuinely absent (Qdrant/Ollama).
- Record actual observed output; never fabricate results.

## 7. Explicit non-goals

- No LangChain/LangGraph.
- No ARQ/Redis job queue, no Postgres tables (a separate task).
- No PDF/DOCX/Office parsing or any new parsing dependency without explicit approval.
- No changes to the ingestion/RAG pipeline or any existing endpoint's contract.
- Do not use `qwen3:14b`; do not add paid services or paid APIs.

## 8. Dependencies & blockers

- **Blocked on:** owner approval of this task.
- Requires the running Qdrant container and Ollama for the manual verification; the unit tests need
  neither.
- **Alternative next tasks** if the owner prefers a different order: (a) the **ARQ/Redis job queue** so
  ingestion becomes asynchronous (larger; the natural next big step now that all three sources exist),
  (b) **hybrid/keyword retrieval + reranking** for answer quality, or (c) the **Postgres metadata layer**
  (sources/documents/jobs). Each is a separate, approvable task. Publishing Task 013 (feature + docs
  commits) is also still pending owner approval.
