# Next Task — Task 009: Text chunking & document ingestion endpoint

**Status:** Proposed · **awaiting owner approval.** There is no other approved task at this time.
Do not commit or push. Task 008 (Qdrant integration & vector storage) is complete, **verified live**
(Task 008A), and committed as `5f3e29f` (**not pushed**).

---

## 1. Objective

Turn the Task 008 vector-store primitive into the first real ingestion step: split a body of text into
overlapping chunks and store each chunk (embedding + metadata) in Qdrant through the existing
`VectorStore`, exposed as a single ingestion endpoint. This proves the "document → chunks → searchable
embeddings" flow before any external fetchers (GitHub/URL/file) are built.

## 2. Background

- Task 008 added `app/services/qdrant.py` (thin REST client), `app/services/vector_store.py`
  (`upsert_text`, `search`, `retrieve`, `delete`) and the `/vector/*` router. Retrieval works on single
  chunks a caller submits by hand — there is **no chunker** yet.
- `docs/ROADMAP.md` Phase 2 lists chunking ("recursive splitter, metadata preserved") as the next step;
  Task 008 explicitly deferred chunking/ingestion.

## 3. Exact scope

1. Add a small, dependency-free chunker (e.g. `app/services/chunking.py`): split text on paragraph and
   sentence boundaries toward a target chunk size with a configurable overlap; keep it a pure function
   with typed inputs/outputs and unit tests. **Do not add LangChain** or a new dependency.
2. Add config for chunk size / overlap (e.g. `CHUNK_SIZE`, `CHUNK_OVERLAP`) via `Settings`, with sane
   defaults.
3. Add a service method that chunks text and upserts every chunk via the existing `VectorStore`,
   attaching per-chunk metadata (e.g. `chunk_index`, plus caller-supplied metadata) and returning the
   stored point ids.
4. Add one endpoint (e.g. `POST /ingest/text`) that accepts raw text + metadata and returns the created
   point ids / count, delegating to the service. Keep handlers thin.
5. Tests:
   - Unit tests for the chunker (boundaries, overlap, short/empty input).
   - Unit test(s) for the ingest service path with a mocked transport (no live services).
   - One live integration test (skips unless Qdrant + Ollama + the embedding model are available) that
     ingests a short document and searches it back.

## 4. Files likely to be modified

- `services/api/app/services/chunking.py` — new chunker.
- `services/api/app/services/vector_store.py` — add a chunk-and-store method.
- `services/api/app/routers/` — new ingest route (or extend `vector.py` if that reads better).
- `services/api/app/config.py` — chunk settings.
- `services/api/tests/` — new unit + integration tests.
- `README.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`.

## 5. Acceptance criteria

- Text is chunked with sensible boundaries + overlap; each chunk is embedded and stored with metadata.
- A phrase from an ingested document is returned by `/vector/search` as a top hit (live, when services run).
- `pytest -q` green; `ruff check app tests` clean; no new runtime dependency.
- No fetchers (GitHub/URL/file), no ARQ/Redis jobs, no Postgres schema, no RAG generation yet.

## 6. Testing requirements

- Unit tests must not require a live Qdrant/Ollama (mocked transport).
- The live integration test may skip only when a service is genuinely absent.
- Record actual observed output; never fabricate results.

## 7. Explicit non-goals

- No GitHub API / URL crawler / file-upload fetchers (those are later Phase 2 tasks).
- No ARQ/Redis job queue, no Postgres tables.
- No LangChain/LangGraph.
- No RAG prompt generation or chat endpoint (Phase 3).
- Do not use `qwen3:14b`; do not add paid services or new dependencies.

## 8. Dependencies & blockers

- **Blocked on:** owner approval of this task.
- Builds on Task 008 (vector store). Requires the running Qdrant container and the installed
  `nomic-embed-text` model for the live test (both available when Docker/Ollama are running).
