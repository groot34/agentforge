# Next Task — Task 008: Qdrant integration & minimal embed-search vertical slice

**Status:** Proposed · **awaiting owner approval.** There is no other approved task at this time.
Do not start Phase 2 until this is approved. Do not commit or push.

> **Renumbered:** proposed first as "Task 006", then "Task 007"; those numbers are now taken by the
> GitHub baseline (Task 006) and the initial commit & push (Task 007). This Qdrant work is Task 008.

---

## 1. Objective

Land the first, smallest Phase 2 dependency: connect the backend to Qdrant so a piece of text can be
embedded and stored, then retrieved by similarity — entirely through the application service layer
(not by hand). This proves the retrieval primitive end to end before any fetchers/ingestion are built.

## 2. Background

- Task 005 verified that `nomic-embed-text` emits **768**-dim vectors and that a 768-dim cosine
  collection in the running Qdrant works (create/insert/search/delete) — but only over manual REST calls.
- There is still **no Qdrant (or Postgres/Redis) client code** in `services/api`.
- The lifespan in `app/main.py` is the established place to create/close app-scoped clients.

## 3. Exact scope

1. Decide (and record in `docs/DECISIONS.md`) the Qdrant client approach:
   - **Option A (recommended):** a thin REST client using the existing shared `httpx.AsyncClient`
     (no new dependency, consistent with the Ollama service).
   - **Option B:** add `qdrant-client` (a new dependency requiring explicit approval).
2. Add a Qdrant client factory + lifespan wiring (create on startup, close on shutdown), mirroring
   `app/clients.py` / `app/main.py`.
3. On startup, ensure the collection exists: 768-dim, **Cosine** distance, sized from
   `settings.ollama_embed_dim`.
4. Add a small service (e.g. `app/services/vector_store.py`) exposing `upsert_text(text, payload)` and
   `search(text, limit)` that reuses `generate_embedding()`.
5. Tests:
   - Unit tests with a mocked transport for the client/service (no live Qdrant needed).
   - One live integration test (skips if Qdrant is unreachable) covering upsert → search round trip,
     using a dedicated test collection that is cleaned up.

## 4. Files likely to be modified

- `services/api/app/config.py` — ensure `qdrant_url` / collection name settings are usable.
- `services/api/app/clients.py` and `services/api/app/main.py` — Qdrant client lifespan wiring.
- `services/api/app/services/vector_store.py` — new service.
- `services/api/tests/` — new unit + integration tests.
- `docs/DECISIONS.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`.

## 5. Acceptance criteria

- The collection is created idempotently on startup at 768 dims / Cosine.
- An end-to-end upsert → search round trip returns the inserted item as the top hit.
- `pytest -q` green (new tests included); `ruff check app tests` clean.
- No fetchers, chunkers, uploads, ARQ jobs, or Postgres/Redis code introduced.
- `docs/PROJECT_STATE.md` reflects Qdrant as an implemented+verified client.

## 6. Testing requirements

- Unit tests must not require a live Qdrant (use a mocked transport).
- The live integration test may skip when Qdrant is down, for that real reason only.
- Record actual observed output; never fabricate results.

## 7. Explicit non-goals

- No GitHub/URL/file fetchers, no chunking pipeline, no upload endpoints.
- No ARQ/Redis job queue, no Postgres schema.
- No LangChain/LangGraph.
- No new dependencies unless Option B is explicitly approved.
- Do not use `qwen3:14b`.

## 8. Dependencies & blockers

- **Blocked on:** owner approval of this task and of the Qdrant client approach (Option A vs B).
- The initial foundation commit (`9311346`) is done and pushed to `origin/main` (Task 007); no commit
  blocker remains.
- Requires the running Qdrant container and the installed `nomic-embed-text` model (both available).
