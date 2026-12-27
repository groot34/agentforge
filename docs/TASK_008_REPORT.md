# Task 008 Report — Qdrant Integration and Vector Storage

**Date:** 2026-12-27 (implementation) · live-verified by **Task 008A** on 2026-12-27.
**Status:** Complete in the working tree — **not committed, not pushed** (per instructions).
**Scope delivered:** An asynchronous Qdrant vector-storage layer in `services/api`, wired into the
FastAPI lifespan, with a thin `/vector/*` API, reusing the existing Ollama embedding service. No new
dependencies; no ingestion/fetchers/chunking, no RAG generation, no LangChain/LangGraph.

> **Task 008A update:** With Docker Desktop, Qdrant, PostgreSQL, Redis and Ollama all running, the full
> suite and the live round-trip were executed. **43 passed, 0 skipped**; every requested live step
> (embed → store → search → retrieve → delete → cleanup) was verified end to end against real services.
> See §4 and §5.

---

## 1. Files changed

**Created (application code):**

| File | Purpose |
|---|---|
| `services/api/app/services/qdrant.py` | Thin async Qdrant REST client (`QdrantClient`, `Point`, `ScoredPoint`, `QdrantError`). |
| `services/api/app/services/vector_store.py` | `VectorStore` — joins Ollama embeddings with the Qdrant client (`upsert_text`, `search`, `retrieve`, `delete`). |
| `services/api/app/routers/vector.py` | Thin HTTP layer: `POST /vector/points`, `POST /vector/search`, `GET /vector/points/{id}`, `DELETE /vector/points/{id}`. |

**Created (tests):**

| File | Purpose |
|---|---|
| `services/api/tests/test_qdrant_unit.py` | `MockTransport` unit tests for the Qdrant client. |
| `services/api/tests/test_vector_store.py` | Unit tests for the embed → store → search path (mocked transport). |
| `services/api/tests/test_vector_api.py` | API tests with the store dependency overridden (no live services). |
| `services/api/tests/test_qdrant_live.py` | Live round-trip against real Qdrant + Ollama (skips when absent). |

**Modified (application code):**

| File | Change |
|---|---|
| `services/api/app/config.py` | `qdrant_url` (now `http://localhost:6333`), `qdrant_collection` (`agentforge_chunks`), `qdrant_timeout_seconds`. |
| `services/api/app/clients.py` | `create_qdrant_client()` factory + `get_qdrant_client()` FastAPI dependency (lazy cache on `app.state`, mirrors `get_http_client`). |
| `services/api/app/main.py` | Lifespan creates the Qdrant client and runs a best-effort collection bootstrap; `QdrantError`→503 and `OllamaError`→503 handlers; `vector` router registered. |

**Modified (docs / config examples):** `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`,
`.env.example`, `services/api/.env.example`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`,
`docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`. **Created:** `docs/TASK_008_REPORT.md` (this file).

---

## 2. Architecture & API decisions

**D1 — Qdrant over its REST API, no SDK (Option A).** The client speaks Qdrant's HTTP/JSON API directly
over the existing lifespan-managed `httpx.AsyncClient`. No `qdrant-client` dependency is added (respects
the dependency rules with no approval needed, one connection pool, one lifecycle location — consistent
with the Ollama service). Recorded in `docs/DECISIONS.md`.

**D2 — Storage logic lives in a service, not the router.** `VectorStore` owns *only* the join between
`generate_embedding()` (Ollama) and the Qdrant client; routers validate input, delegate, and shape the
response. The embedding implementation is reused, never duplicated.

**D3 — Collection is sized from the embedding contract.** The collection is created idempotently at
startup at `ollama_embed_dim` (**768**) with **Cosine** distance, named by `QDRANT_COLLECTION`
(default `agentforge_chunks`). Tying the width to the already-validated dimension contract makes a silent
model/collection mismatch impossible.

**D4 — Best-effort startup.** A Qdrant outage logs a warning and does **not** stop the API; the store is
only needed when a vector request arrives. Vector endpoints then fail cleanly (503).

**D5 — Explicit error types.** `QdrantError` wraps transport failures and non-2xx responses; both
`QdrantError` and `OllamaError` map to HTTP **503** via app-level exception handlers. Invalid input is
rejected as **422** by Pydantic, and dimension/limit violations raise `ValueError` in the client.

### API contract

| Method & path | Request body | Success | Notes |
|---|---|---|---|
| `POST /vector/points` | `{text: str (min 1), metadata?: object, point_id?: str}` | `201 {"point_id": "<uuid>"}` | Embeds `text`, stores the vector + metadata payload. |
| `POST /vector/search` | `{query: str (min 1), limit?: int (1–100, default 5)}` | `200 {"hits": [{"id", "score", "payload"}]}` | Semantic search; hits ranked by cosine similarity. |
| `GET /vector/points/{point_id}` | — | `200 {"id", "payload"}` | `404` when the point is absent. |
| `DELETE /vector/points/{point_id}` | — | `200 {"deleted": <int>}` | `deleted` is the number of ids requested. |

Failure mapping: `QdrantError`/`OllamaError` → **503**; empty text / out-of-range limit → **422**.

### Client/service surface

- `QdrantClient`: `collection_exists()`, `ensure_collection() -> bool`, `delete_collection()`,
  `upsert(points) -> int`, `search(vector, *, limit, with_payload) -> list[ScoredPoint]`,
  `retrieve(ids, *, with_payload) -> list[dict]`, `delete(ids) -> int`, `is_ready() -> bool`.
- `VectorStore`: `ensure_collection()`, `upsert_text(text, *, metadata, point_id) -> str`,
  `search(text, *, limit) -> list[ScoredPoint]`, `retrieve(ids)`, `delete(ids)`.

---

## 3. Commands needed to run the feature

```powershell
# 1. Infrastructure (Docker Desktop must be running) — Qdrant on :6333
cd infra
copy ..\.env.example .env    # first time only
docker compose up -d

# 2. Ollama (native) with the approved embedding model
ollama pull nomic-embed-text

# 3. Backend
cd services\api
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload --port 8000
# The collection is created idempotently at startup (768 dims, Cosine).

# 4. Try it
curl -X POST http://localhost:8000/vector/points -H "Content-Type: application/json" `
  -d '{"text":"The cat sat on the mat.","metadata":{"source":"demo"}}'
curl -X POST http://localhost:8000/vector/search -H "Content-Type: application/json" `
  -d '{"query":"a feline resting","limit":3}'
```

---

## 4. Tests executed and their actual results

### Live run — Task 008A, 2026-12-27 (all services up)

Command (in `services/api`), exact observed output:

```
.\.venv\Scripts\python.exe -m pytest -q -rs
...........................................                              [100%]
43 passed in 37.36s

.\.venv\Scripts\python.exe -m ruff check app tests
All checks passed!
```

- **43 passed, 0 skipped.** The 4 previously-skipped live tests now ran: the 3 live Ollama tests
  (`test_ollama.py`) and the live Qdrant round-trip (`test_qdrant_live.py`).
- Environment at the time: `agentforge-qdrant` healthy at `127.0.0.1:6333` (`all shards are ready`),
  `agentforge-postgres`/`agentforge-redis` healthy, Ollama `0.34.4` with `nomic-embed-text:latest` and
  `qwen2.5:3b-instruct` installed.
- **ruff** — clean.

### Earlier run — Task 008 implementation, services down

`39 passed, 4 skipped` (the 4 live tests skipped because Docker/Qdrant and Ollama were not running). The
39 unit/API tests run with no service and are backed by `httpx.MockTransport`.

### What the unit/API tests assert

Collection create + idempotency (no-op when present); upsert request method/path/`wait=true`/body and
empty-list no-op; wrong-dimension `ValueError`; search request body + hit parsing; invalid `limit`
`ValueError`; retrieve parsing; delete body + count; HTTP-error → `QdrantError`; transport-error →
`QdrantError`; `is_ready` true/false; the embed→store→search path with metadata; `OllamaError`
propagation on a bad embedding dimension; `QdrantError` propagation on an unreachable Qdrant; API status
codes 201 / 200 / 404 / 422 / 503.

---

## 5. Manual verification results (Task 008A, live)

Backend started with the documented app (`uvicorn app.main:app`, bound to `127.0.0.1:8010` because host
port 8000 was occupied by an unrelated local container). Startup logs confirmed the collection bootstrap:

```
INFO app.services.qdrant Created Qdrant collection agentforge_chunks (768 dims, Cosine)
INFO app.main Qdrant collection 'agentforge_chunks' created
```

HTTP flow against the live stack (real HTTP requests, real Ollama embeddings, real Qdrant):

| Step | Request | Observed |
|---|---|---|
| Embed + store (1) | `POST /vector/points` `{"text":"The cat sat on the mat.","metadata":{"kind":"animal","_task":"008A"}}` | `201`, `point_id=c1d04387-...` |
| Embed + store (2) | `POST /vector/points` `{"text":"Astronauts orbit the Earth in spacecraft.","metadata":{"kind":"space","_task":"008A"}}` | `201`, `point_id=21ffd854-...` |
| Semantic search | `POST /vector/search` `{"query":"a feline resting on a rug","limit":2}` | cat `score=0.68072724` (rank 1), space `score=0.41195068` (rank 2) — correct ordering |
| Retrieve metadata | `GET /vector/points/{cat_id}` | `200` `{"id":..,"payload":{"kind":"animal","_task":"008A"}}` |
| Delete | `DELETE /vector/points/{cat_id}` | `200` `{"deleted":1}` |
| Verify deletion | `GET /vector/points/{cat_id}` | `404` |
| Cleanup (2nd point) | `DELETE /vector/points/{point_id2}` | `200` `{"deleted":1}` |
| Liveness | `GET /health` | `200` `{"status":"ok"}` |
| Readiness | `GET /health/ready` | `200` `{"status":"ready","checks":{"ollama":"ok"}}` |

Direct Qdrant inspection after cleanup:

```
Collections: agentforge_chunks
agentforge_chunks → status=green points_count=0 size=768 distance=Cosine
agentforge_chunks point count (exact): 0
agentforge_itest (live-test collection): absent (404)  → cleaned up by the test's finally block
```

**Cleanup confirmed:** the production collection holds **0** points after the run (both test points
deleted), the dedicated test collection `agentforge_itest` no longer exists, and no test data remains.
**No live verification step was skipped or faked.**

---

## 6. Known issues and limitations

- **Live Qdrant round-trip is now verified** (Task 008A): collection create, embed-upsert, semantic
  search, metadata retrieval and deletion all passed against the real stack (43 passed, 0 skipped).
- **`/health/ready` does not yet include Qdrant.** `QdrantClient.is_ready()` exists but is not wired into
  the readiness endpoint (it still reports Ollama only). This was out of Task 008 scope.
- **No ingestion/chunking.** `/vector/points` stores a single caller-supplied text as one point; there is
  no chunker yet, so long documents are not split.
- **No RAG generation.** Retrieval is exposed, but there is no prompt assembly or answer endpoint.
- `deleted` count in the delete response is the number of ids *requested*, not confirmed-removed
  (Qdrant's delete response does not report a per-id count here).
- No authentication; API binds `0.0.0.0` by default (dev-only, unchanged).

---

## 7. Next recommended task

**Task 009 — Text chunking & document ingestion endpoint** (proposed in `docs/NEXT_TASK.md`, awaiting
owner approval). Split text into overlapping chunks and store each via the existing `VectorStore`, with
a small dependency-free chunker and one `POST /ingest/text` endpoint. This extends the Task 008 primitive
into the first real Phase 2 ingestion step without adding fetchers, jobs or new dependencies.

---

## 8. Git status

- Branch `main`, tracking `origin/main` at `81f5545` (`docs: update AgentForge project handover and task
  history`). The Task 008 change set is **uncommitted**.
- `git status` (uncommitted):

```
	modified:   .env.example
	modified:   README.md
	modified:   docs/ARCHITECTURE.md
	modified:   docs/DECISIONS.md
	modified:   services/api/.env.example
	modified:   services/api/app/clients.py
	modified:   services/api/app/config.py
	modified:   services/api/app/main.py
	untracked:  services/api/app/routers/vector.py
	            services/api/app/services/qdrant.py
	            services/api/app/services/vector_store.py
	            services/api/tests/test_qdrant_live.py
	            services/api/tests/test_qdrant_unit.py
	            services/api/tests/test_vector_api.py
	            services/api/tests/test_vector_store.py
	            docs/TASK_008_REPORT.md
	            (plus the modified continuity docs)
```

- **Nothing was committed and nothing was pushed** — confirmed as required by the task.
