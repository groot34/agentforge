# Task 014 Report — Qdrant Readiness Integration

**Task:** Wire Qdrant availability into `GET /health/ready`.
**Date:** 2026-12-27
**Status:** Implementation, tests and documentation complete; **verified live**; **not committed**.
**Starting point (verified):** HEAD `92cfd74` (`docs: record Task 013 GitHub ingestion and versioning`),
feature commit `ab5b8b8` (`feat(api): add GitHub repository ingestion`), local `main` in sync with
`origin/main`, working tree clean.

---

## 1. Existing readiness behaviour (before this task)

- `GET /health` returned `{"status": "ok"}` (200) — a liveness probe, but it was not documented as such.
- `GET /health/ready` probed **Ollama only**: it called `GET {ollama_host}/api/version`, set
  `checks["ollama"] = "ok"` on success or `"unreachable"` on failure, and returned 200 `{"status": "ready",
  "checks": {...}}` or 503 `{"status": "degraded", checks: {...}}`.
- A Qdrant readiness capability already existed — `QdrantClient.is_ready()` (Task 008), which calls
  `GET /readyz` and returns a `bool` — and was unit-tested, but it was **not** wired into the route
  (recorded as a known gap in `docs/PROJECT_STATE.md` §8).
- Consequence: a Qdrant outage was invisible to readiness; it surfaced only when a vector/document/chat
  request failed with 503.

## 2. Implementation summary

1. **Reused, did not duplicate.** The Qdrant check calls `QdrantClient.is_ready()` — a single definition of
   "Qdrant is ready" (one place to change `/readyz`). No second probe was written.
2. **Bounded the probe.** `is_ready` gained an optional keyword-only `timeout: float | None = None`, threaded
   through `QdrantClient._send(..., timeout=...)` (which overrides the client's default request budget for
   that one call). The route passes `READINESS_TIMEOUT_SECONDS = 5.0` to both the Ollama `GET` and the
   Qdrant probe, so a hung dependency degrades readiness promptly instead of hanging it forever.
3. **Made the Qdrant probe safe against any response.** `is_ready` catches the `QdrantError` that `_send`
   raises on a transport failure/timeout and returns `False`; a non-success HTTP status is also `False`. It
   never raises, so a malformed/unhealthy Qdrant response cannot break the readiness route.
4. **Preserved the response shape.** The route still returns `{"status", "checks"}` and 200/503, adding a
   `"qdrant"` key beside `"ollama"` — a per-dependency status an operator can read directly.
5. **Kept `/health` a true liveness probe.** `GET /health` is untouched: it never contacts a dependency and
   returns 200 regardless of Ollama/Qdrant state.
6. **Used the existing lifecycle.** Both checks run through the FastAPI dependency-injected, lifespan-managed
   shared `httpx.AsyncClient` and the `QdrantClient` (`app/clients.py`), so a probe opens no connection pool
   of its own and tests can inject a mock transport.
7. **No writes.** The probe only reads: Ollama `GET /api/version` and Qdrant `GET /readyz`. It creates no
   collections, mutates no data and performs no writes.

**Semantics:** `GET /health` = *liveness* (process is up; 200 always). `GET /health/ready` = *readiness*
(every dependency the API needs is reachable; 200 only when Ollama **and** Qdrant are up, otherwise 503).
Postgres/Redis are **not** checked because their clients do not exist yet — a documented gap, not an
oversight.

## 3. New readiness response contract

| Probe | Status | Body |
|---|---|---|
| `GET /health` | always **200** | `{"status": "ok"}` |
| `GET /health/ready` | **200** if Ollama **and** Qdrant OK | `{"status": "ready", "checks": {"ollama": "ok", "qdrant": "ok"}}` |
| `GET /health/ready` | **503** if any dependency is down | `{"status": "degraded", "checks": {"ollama": "ok"|"unreachable", "qdrant": "ok"|"unavailable"}}` |

- `checks.ollama` ∈ `{"ok", "unreachable"}` — `unreachable` when `GET /api/version` fails (transport error
  or non-2xx) within the timeout.
- `checks.qdrant` ∈ `{"ok", "unavailable"}` — `unavailable` when `GET /readyz` fails, times out, or returns
  a non-success status.
- The keys are otherwise backward-compatible: `status` keeps its `ready`/`degraded` values and `checks`
  keeps `ollama`.

## 4. Changed files

Production:

- `services/api/app/services/qdrant.py` — `_send` gained an optional `timeout`; `is_ready` is now
  `async def is_ready(self, *, timeout: float | None = None) -> bool` (still never raises).
- `services/api/app/routers/health.py` — rewritten: `/health` documented as liveness;
  `/health/ready` probes Ollama **and** Qdrant with `READINESS_TIMEOUT_SECONDS = 5.0` and per-dependency
  `checks`.

Tests:

- `services/api/tests/test_health.py` — rewritten (8 tests) using a recording `httpx.MockTransport` + a real
  `QdrantClient` over that transport, injected via `app.dependency_overrides`.
- `services/api/tests/test_qdrant_unit.py` — added `test_is_ready_applies_timeout_override` and
  `test_is_ready_reports_transport_failure_as_not_ready`.

Documentation:

- `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`,
  `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`, and this report.

## 5. Tests and actual full-suite results

New/updated coverage (all mocked — no live server, Redis or models required):

- `/health` liveness stays **200** with both dependencies down.
- `/health/ready` **200** when Ollama and Qdrant are healthy (asserting each request billed a 5.0 s timeout).
- `/health/ready` **503** with `checks.qdrant == "unavailable"` when Qdrant is unreachable.
- `/health/ready` **503** with `checks.qdrant == "unavailable"` when Qdrant times out.
- `/health/ready` **503** with `checks.qdrant == "unavailable"` when Qdrant returns an unhealthy/malformed
  (503, non-JSON) response.
- `/health/ready` **503** when Ollama is unreachable while Qdrant is healthy.
- `/health/ready` **503** when both dependencies are unavailable.
- `is_ready` honours a per-call `timeout`; reports a transport failure as not ready.

Actual observed results (live stack up: Qdrant + Ollama):

```
# focused
services/api> .\.venv\Scripts\python.exe -m pytest tests/test_health.py tests/test_qdrant_unit.py -q -rs
23 passed in 0.68s

# full suite
services/api> .\.venv\Scripts\python.exe -m pytest -q -rs
289 passed in 68.26s
```

**289 passed, 0 skipped** — the live Ollama, Qdrant, ingestion, upload, RAG and GitHub round-trips all ran.
This is +7 vs. the Task 013 run (282). Nothing was skipped.

## 6. Ruff results

```
services/api> .\.venv\Scripts\python.exe -m ruff check app tests
All checks passed!
```

## 7. Live verification results

Live readiness check against the real stack (`uvicorn app.main:app --port 8010`, Qdrant + Ollama running):

- `GET /health` → **200** `{"status":"ok"}`.
- `GET /health/ready` → **200** `{"status":"ready","checks":{"ollama":"ok","qdrant":"ok"}}`.
- Direct dependency probes: `GET http://localhost:6333/readyz` → *"all shards are ready"*;
  `GET http://localhost:11434/api/version` → `{"version":"0.34.4"}`.

The live pass confirms the integrated probe reports both dependencies healthy when the stack is up. The
failure paths (Qdrant down/timeout/malformed) are covered by the mocked tests above; they were not induced
against the live stack to avoid disrupting the running services.

## 8. Known limitations

- **Probe-based, not deep.** Readiness verifies each dependency is *reachable* (Ollama `/api/version`,
  Qdrant `/readyz`); it does **not** verify that a specific model is pulled or that the target collection
  exists. A reachable-but-unconfigured dependency still reports `ok`.
- **Postgres and Redis are not checked** — their clients do not exist yet; they are added when the clients
  land (Phase 2). Recorded in `docs/PROJECT_STATE.md` §8.
- **Sequential checks.** Ollama is checked before Qdrant; a very slow-but-reachable first dependency delays
  the second by up to its timeout. Each check is bounded (5 s), so worst-case readiness latency is bounded.
- **No aggregation/retry** — one probe, no backoff. Acceptable for a local, single-instance deployment.

## 9. Recommended next task

**Task 015 — asynchronous ingestion via an ARQ/Redis job queue** (proposed in `docs/NEXT_TASK.md`, awaiting
owner approval). All three ingestion sources now exist and can hold a request open while many files are
fetched and embedded; a Redis-backed queue with a job-status endpoint is the natural next step. It adds the
`arq`/`redis` dependency, which per `AGENTS.md` §9 requires explicit owner approval and a `docs/DECISIONS.md`
entry. Alternatives: (b) hybrid/keyword retrieval + reranking, or (c) a Postgres metadata layer.

## 10. Final Git status and confirmation

- Task 014 changed 4 code/test files (all Task 014-owned) **plus** the documentation updates listed above.
- **No commit and no push were performed.** HEAD remains `92cfd74`; local `main` remains in sync with
  `origin/main`. No destructive Git operation (reset/clean/stash/force-push) was used.
- Task 014 is implemented, tested (289 passed, 0 skipped), Ruff-clean and documented, but **uncommitted**;
  publishing it (feature + docs commits) requires explicit owner approval.
