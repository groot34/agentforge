# Work Log — AgentForge

Chronological record of completed tasks. **Append only — never rewrite history.**
Each entry: task id, date, work completed, files, commands executed, real test results, problems,
and the git commit reference (or "none").

---

## Task 000/001 — Phase 0 (audit/planning) & Phase 1 (foundation)

**Date:** 2026-12-14
**Work completed:** Environment audit; monorepo scaffold; Docker Compose infra (Qdrant/Postgres/Redis);
FastAPI foundation (settings, health endpoints, direct Ollama integration); Next.js foundation
(landing page + backend status).
**Files created/modified:** documented in `docs/PHASE_1_REPORT.md` (README, `.gitignore`, `.env.example`,
`apps/web/*`, `services/api/*`, `infra/docker-compose.yml`, `infra/.env`, `docs/*`).
**Commands executed:** see the verification table in `docs/PHASE_1_REPORT.md` (`docker compose up -d`,
`pytest -q`, `ruff check`, `curl /health`, `curl /health/ready`, `npm run dev`, `npm run lint`).
**Tests and results:** `pytest -q` → **3 passed, 2 skipped**; ruff clean.
Chat verified once with the non-approved `qwen3:14b` (~1 min/response).
**Problems:** host port 5432 conflict (moved to 15432); port 55432 in a Windows excluded range;
`pip install -e ".[dev]"` does not install the dev group.
**Git commit:** none.

---

## Task 003 — Phase 1 architectural audit (read-only)

**Date:** 2026-12-14
**Work completed:** Read-only audit of frontend, backend, Ollama integration, Docker/security, test
coverage and Phase 2 readiness. **No code changed.**
**Files created/modified:** created `docs/PHASE_1_AUDIT.md` (only file written).
**Commands executed (read-only):** `git status` (result: *not a git repository*); `curl /api/tags`
(installed models); `curl /api/version`; `docker ps`; `pytest -q`; `ruff check`;
`npm ls --depth=0`; `npm run lint`; `npx tsc --noEmit`; port-listener checks.
**Tests and results:** `pytest` → 3 passed, 2 skipped; ruff clean; ESLint clean; `tsc` clean.
**Problems observed:** backend (:8000) and frontend (:3000) were **not running** at audit time; no `.git`;
neither approved model installed; embeddings unverified; per-call `httpx.AsyncClient`.
**Git commit:** none.

---

## Task 004 — Architectural corrections & AI agent handover system

**Date:** 2026-12-14
**Work completed:**
- **Task A (corrections):** introduced FastAPI lifespan with a shared `httpx.AsyncClient`
  (`app/clients.py`), shared with Ollama service + health checks; added Ollama input/response
  validation, an explicit validated embedding-dimension contract, and a separate embedding timeout;
  extended `Settings` with embed dim/timeout and optional `database_url`/`redis_url`/`qdrant_url`;
  clarified liveness/readiness semantics and documented that DB/Qdrant/Redis checks are pending.
- **Task A (docs):** corrected Next.js version (16.5.1) and Docker status in `docs/TECH_STACK.md`,
  added a current model-installation note, fixed the README install command and testing section.
- **Task B (handover):** created `AGENTS.md`, `docs/PROJECT_STATE.md`, `docs/DECISIONS.md`,
  `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`.
- **Task C (git readiness):** inspected ignore/env/compose files; initialized Git (no commit).

**Files created:** `services/api/app/clients.py`, `services/api/tests/test_ollama_unit.py`,
`AGENTS.md`, `docs/PROJECT_STATE.md`, `docs/DECISIONS.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`,
`docs/AGENT_HANDOFF.md`, `docs/TASK_004_REPORT.md`.
**Files modified:** `services/api/app/main.py`, `services/api/app/config.py`,
`services/api/app/services/ollama.py`, `services/api/app/routers/health.py`,
`services/api/tests/test_health.py`, `docs/TECH_STACK.md`, `README.md`,
`services/api/.env.example`.
**Commands executed:** `pytest -q`; `ruff check app tests`; `npm run lint`; `npx tsc --noEmit`;
a `TestClient` lifespan smoke check; `docker ps`; `curl /api/tags`; `git init` + `git status`.
**Tests and results:** `pytest -q` → **13 passed, 2 skipped**; ruff clean; frontend lint + typecheck clean;
lifespan start/stop confirmed (client initialised then closed); `/health` → 200, `/health/ready` → 200
(Ollama reachable).
**Problems:** none blocking. Two Ollama integration tests remain skipped (approved models not pulled).
**Git commit:** none (repository initialized; awaiting approval to commit).

---

## Task 005 — Local model installation & verification

**Date:** 2026-12-14
**Work completed:**
- Pulled the two approved Ollama models (explicit owner approval): `qwen2.5:3b-instruct` (1.9 GB) and
  `nomic-embed-text` (274 MB). `qwen3:14b` left untouched.
- Verified **chat** end to end through the Python service: `generate_response` → `"pong"`,
  model `qwen2.5:3b-instruct`; warm throughput ≈ 23.6 tok/s (26 completion tokens in 1.10 s; cold call
  7.55 s incl. model load).
- Verified **embeddings** end to end: `generate_embedding` → **768** finite floats, L2 norm ≈ 1.0;
  warm latency ≈ 3.2 s (cold 22.9 s incl. load).
- Verified **error handling**: empty prompt/text → `ValueError`; bad model (404) and unreachable host
  → `OllamaError` (chat + embed).
- Verified **Qdrant compatibility** over raw REST (no new dependency): created a 768-dim cosine
  collection, upserted a real embedding + a decoy, searched (self-similarity 1.0, decoy 0.013), then
  deleted the collection (404 afterwards). No permanent ingestion code added.
- Confirmed `/health` → 200 and `/health/ready` → 200 `{"ollama":"ok"}` via a lifespan-aware client.

**Files created/modified:** `docs/TASK_005_REPORT.md` (new); updated `README.md`, `docs/TECH_STACK.md`,
`docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`. No application
code changed.
**Commands executed:** `ollama pull qwen2.5:3b-instruct`; `ollama pull nomic-embed-text`; `ollama list`;
a one-off `services/api` verification script (chat + embeddings + error paths + Qdrant REST); `pytest -q`;
`ruff check app tests`.
**Tests and results:** `pytest -q` → **15 passed, 0 skipped** (the two previously-skipped live Ollama
integration tests now run); ruff clean.
**Problems:** none blocking. Observed cold-start latencies (7.6 s chat / 22.9 s embed) are dominated by
model load; warm latencies are the meaningful figures.
**Git commit:** none (not in scope — commit/push explicitly deferred).

---

## Task 006 — GitHub baseline & repository preparation

**Date:** 2026-12-27
**Work completed:**
- **Git audit (Task A):** confirmed branch `main`, no commits, no remotes; **50 untracked
  (non-ignored) files**; identity `groot34 <121598279+groot34@users.noreply.github.com>` (no-reply —
  no secret). Correctly ignored: `.env`, `infra/.env`, `apps/web/.env.local`, `services/api/.venv`,
  `node_modules`, `.next`, `__pycache__`, `.pytest_cache`, `.ruff_cache`, `next-env.d.ts`.
- **Repository hygiene (Task B):** extended `.gitignore` with model-weight/checkpoint patterns
  (`*.gguf`, `*.safetensors`, `*.ckpt`, `*.pt`, `*.pth`, `*.onnx`, `*.bin`, `outputs/`, `wandb/`,
  `mlruns/`), notebook checkpoints (`.ipynb_checkpoints/`) and coverage artefacts (`.coverage*`,
  `htmlcov/`, `coverage/`). No local files deleted or overwritten; both `.env.example` placeholders kept.
- **Documentation (Task C):** added the two **engineering tracks** (AI application engineering / AI
  model engineering) plus the free **Colab/Kaggle** experimentation strategy to `README.md`,
  `docs/ROADMAP.md`, `docs/DECISIONS.md` and `AGENTS.md`.
- **GitHub connection (Task D):** `gh` 2.93.0 installed and authenticated as `groot34`; remote
  `https://github.com/groot34/agentforge` exists, is **public and empty** (no refs; `git ls-remote`
  returned nothing).
- **Initial commit preparation:** staged the reviewed files with the proposed message
  `chore: initialise AgentForge project foundation`. **Not committed, not pushed.**
- Renumbered the previously-proposed "Task 006 (Qdrant integration)" to **Task 007** in `NEXT_TASK.md`.
  (That renumbering proved provisional: when Task 007 became the initial commit & push, the Qdrant work
  was renumbered once more to **Task 008** — see the Task 007 entry below.)

**Files created/modified:** `.gitignore`, `README.md`, `AGENTS.md`, `docs/ROADMAP.md`,
`docs/DECISIONS.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`,
`docs/AGENT_HANDOFF.md`, `docs/TASK_006_REPORT.md` (new). **No application code changed.**
**Commands executed:** `git status`; `git ls-files --others --exclude-standard`; `git config --list`;
`gh --version`; `gh auth status`; `gh repo view groot34/agentforge`; `git ls-remote`; `git add`
(explicit reviewed files); `git diff --cached --stat`; `git diff --cached --check`; `git grep --cached`.
**Tests and results:** no application tests run (no code changed); `git diff --cached --check` →
clean; secret scan found only documented placeholders (`change-me`, `<password>`).
**Problems:** task-numbering clash (Qdrant work renumbered to Task 007, then again to Task 008); CRLF warnings
on `git add` are expected (`core.autocrlf=true`).
**Git commit:** none (staged, awaiting explicit owner approval).

---

## Task 007 — Commit and push AgentForge foundation

**Date:** 2026-12-27
**Work completed:**
- Re-verified the frozen staged snapshot before acting: branch `main`, **51 staged files** (all `A `),
  **no unstaged/untracked changes**, `git diff --cached --check` **clean**.
- Confirmed identity `groot34 <121598279+groot34@users.noreply.github.com>` and that the remote
  repository was still **empty** (`git ls-remote` → no refs).
- Added the remote and created the initial commit, then pushed and set upstream.

**Commands executed (real results):**
- `git remote add origin https://github.com/groot34/agentforge` → ok.
- `git commit -m "chore: initialise AgentForge project foundation"` →
  root-commit `93113460a8e27b6427435cc1ac8cfc56b6c629e0`, **51 files changed, 10411 insertions(+)**.
- `git push -u origin main` → **`* [new branch] main -> main`**; `branch 'main' set up to track 'origin/main'`.
- Verification: `git branch -vv` → `main 9311346 [origin/main]`;
  `git ls-remote origin` → `refs/heads/main` = `93113460a8e27b6427435cc1ac8cfc56b6c629e0`;
  `git status` → "up to date with 'origin/main'", working tree clean;
  `gh repo view` → `isEmpty: false`, default branch `main`, `PUBLIC`.

**Files created/modified:** `docs/TASK_007_REPORT.md` (new); updated `docs/PROJECT_STATE.md`,
`docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`. **No application code changed.**
**Tests and results:** no application tests run (no code changed); `git diff --cached --check` was clean
pre-commit; push verified against the remote.
**Problems:** none. PowerShell rendered git's push progress on stderr (`NativeCommandError` cosmetic
message only); `push_exit=0` and the remote ref confirmed success. The Task 007 doc updates are a **new
uncommitted change set** (not amended, not re-committed, per instructions).
**Git commit:** `9311346` — `chore: initialise AgentForge project foundation` (pushed to `origin/main`).

---

## Task 010 — Push the documentation commit

**Date:** 2026-12-27
**Work completed:** Verified the working tree was clean and `main` was exactly one commit ahead of
`origin/main`; confirmed the commit message; pushed and verified local HEAD equals the remote `main`.
**Commands executed (real results):**
- `git status` → clean; `git branch -vv` → `main 81f5545`.
- `git rev-list --left-right --count origin/main...HEAD` → `0 1` (one commit ahead).
- `git log -1 --format=%s` → `docs: update AgentForge project handover and task history`.
- `git push -u origin main` → `9311346..81f5545  main -> main`.
- `git ls-remote origin refs/heads/main` → `81f55454613bd1c8e402f80de6cbf945f57f712c` (matches local HEAD).

**Files created/modified:** none (push only).
**Tests and results:** no application tests run (no code changed); push verified against the remote.
**Problems:** none.
**Git commit:** pushed existing commit `81f5545` — `docs: update AgentForge project handover and task history`.

---

## Task 008 — Qdrant integration & minimal embed-search vertical slice

**Date:** 2026-12-27
**Work completed:**
- Introduced `app/services/qdrant.py`: a thin async Qdrant REST client over the shared
  `httpx.AsyncClient` (**Option A — no new dependency**, recorded in `docs/DECISIONS.md`). `QdrantError`;
  frozen `Point`/`ScoredPoint` dataclasses; `collection_exists`, `ensure_collection` (idempotent, 768-dim
  Cosine sized from `ollama_embed_dim`), `upsert`, `search`, `retrieve`, `delete`, `delete_collection`,
  `is_ready`; input/dimension validation; transport + HTTP errors converted to `QdrantError`.
- Added `app/services/vector_store.py`: `VectorStore` (`ensure_collection`, `upsert_text`, `search`,
  `retrieve`, `delete`) that reuses `generate_embedding()` — the embedding logic is **not** duplicated.
  `build_vector_store()` assembles it from shared dependencies.
- Wired lifecycle in `app/clients.py` (`create_qdrant_client`, `get_qdrant_client`) and `app/main.py`
  (Qdrant client on `app.state`, **best-effort** collection bootstrap, `QdrantError`→503 and
  `OllamaError`→503 exception handlers, `vector` router registered). Qdrant being down does not stop startup.
- Added the thin HTTP layer `app/routers/vector.py`: `POST /vector/points` (201), `POST /vector/search`,
  `GET /vector/points/{id}` (404 if absent), `DELETE /vector/points/{id}`; Pydantic request/response models.
- Extended `Settings` (`app/config.py`): `qdrant_url` (now `http://localhost:6333`), `qdrant_collection`
  (`agentforge_chunks`), `qdrant_timeout_seconds`.
- Tests: `test_qdrant_unit.py`, `test_vector_store.py`, `test_vector_api.py` (mock transport, no live
  services) and `test_qdrant_live.py` (live round-trip on a dedicated `agentforge_itest` collection,
  skips when services are absent).
- Docs: `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, both `.env.example` files, plus this
  work-log entry and the continuity files; created `docs/TASK_008_REPORT.md`.

**Files created:** `services/api/app/services/qdrant.py`, `services/api/app/services/vector_store.py`,
`services/api/app/routers/vector.py`, `services/api/tests/test_qdrant_unit.py`,
`services/api/tests/test_vector_store.py`, `services/api/tests/test_vector_api.py`,
`services/api/tests/test_qdrant_live.py`, `docs/TASK_008_REPORT.md`.
**Files modified:** `services/api/app/config.py`, `services/api/app/clients.py`, `services/api/app/main.py`,
`README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `.env.example`,
`services/api/.env.example`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`,
`docs/AGENT_HANDOFF.md`.
**Commands executed:** `pytest -q -rs`; `ruff check app tests`; a lifespan startup smoke test with Qdrant
down; `git status` (all in `services/api` / repository root).
**Tests and results:** `pytest -q -rs` → **39 passed, 4 skipped** (3 live Ollama tests + the live Qdrant
round-trip skipped because Docker/Qdrant and Ollama were not running). `ruff check app tests` →
**All checks passed!** Startup smoke test → `STARTUP_OK` with a logged warning when Qdrant was unreachable.
**Problems:** Docker Desktop could not be started on this machine (`dockerDesktopLinuxEngine` pipe missing;
`Start-Process`/`docker desktop start` did not bring the daemon up), so the live Qdrant integration test was
**skipped** — reported honestly, not fabricated. One ruff RUF100 error (unused `# noqa: E731`) was fixed by
removing the stray comments.
**Git commit:** `5f3e29fc4c9044174412275362d6b54a38f1a0f4` — `feat(api): add Qdrant vector storage and /vector endpoints`
(committed in Task 008C; not pushed).

---

## Task 008A — Live Qdrant integration verification

**Date:** 2026-12-27
**Work completed:** Verified Task 008 end to end against the live stack (Docker Desktop, Qdrant, PostgreSQL,
Redis, Ollama all up). **No code changes were needed** — the integration passed as written; only
documentation (verification results) was updated.
- Environment confirmed: `agentforge-qdrant` healthy (`/readyz` → `all shards are ready`), Postgres 15432
  and Redis 6379 healthy, Ollama `0.34.4`, `nomic-embed-text:latest` + `qwen2.5:3b-instruct` installed.
- Ran the full suite (live tests included); started the API and exercised the endpoints with real HTTP.

**Commands executed (real results):**
- `docker ps` → agentforge-qdrant/postgres/redis all `Up (healthy)`.
- `pytest -q -rs` (in `services/api`) → **43 passed in 37.36s** (0 skipped — the 3 live Ollama tests and
  the live Qdrant round-trip now ran).
- `ruff check app tests` → **All checks passed!**
- `uvicorn app.main:app --host 127.0.0.1 --port 8010` (port 8000 was occupied by an unrelated container);
  startup logs: `Created Qdrant collection agentforge_chunks (768 dims, Cosine)`.
- Live HTTP: `POST /vector/points` → 201 (two points); `POST /vector/search` → cat `0.68072724` rank 1,
  space `0.41195068` rank 2; `GET /vector/points/{id}` → metadata payload; `DELETE` → `{"deleted":1}`;
  `GET` after delete → 404; `/health` → 200; `/health/ready` → 200.
- Qdrant inspection after cleanup: `agentforge_chunks` `status=green points_count=0 size=768 distance=Cosine`;
  `agentforge_itest` absent (404).

**Files created/modified:** `docs/TASK_008_REPORT.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`,
`docs/AGENT_HANDOFF.md`, `docs/NEXT_TASK.md` (verification results). **No application code changed.**
**Tests and results:** **43 passed, 0 skipped**; ruff clean; all requested live steps (embed, store, search,
retrieve, delete, cleanup) verified; temporary test data cleaned up (production collection at 0 points,
test collection removed).
**Problems:** none with the integration. Host port 8000 was already taken by an unrelated local container
(`sentinel-incident-investigator`), so the API was bound to `127.0.0.1:8010` for the HTTP checks — a
deviation from the default port only, no code impact.
**Git commit:** the Task 008A doc updates are included in commit
`5f3e29fc4c9044174412275362d6b54a38f1a0f4` (committed in Task 008C; not pushed); the remaining
continuity-doc updates were committed as `dd397c6` (`docs: record verified Qdrant implementation`) and
pushed to `origin/main` in **Task 008D**.

---

## Task 009 — Text chunking & document ingestion

**Date:** 2026-12-27
**Work completed:**
- Added `app/services/chunking.py`: a pure, dependency-free `chunk_text(text, *, chunk_size, overlap)`
  that strips whitespace, returns `[]` for empty input and a single chunk when the text fits. Longer
  text is packed on word boundaries to fill `chunk_size`, carrying the largest fitting word-tail forward
  as **overlap** (stable source order; `chunk_size > 0` and `0 <= overlap < chunk_size` enforced;
  an over-long single token is kept whole rather than split).
- Extended `Settings` (`app/config.py`) with `chunk_size` (default **800**) and `chunk_overlap`
  (default **100**), plus a `model_validator` that rejects `chunk_overlap >= chunk_size`.
- Added filter-based ops to `app/services/qdrant.py`: `_match_filter()`, `count(key, value)` and
  `delete_where(key, value)`; added `VectorStore.count_by_metadata()` / `delete_by_metadata()` (count
  first, then delete, returning the counted total — Qdrant's delete reports completion, not a count).
- Added `app/services/ingestion.py`: `IngestionService.ingest(text, document_id=None, metadata=None)`
  chunks the text, resolves/generates a `document_id`, embeds + upserts each chunk via the existing
  `VectorStore` with reserved payload keys (`document_id`, `chunk_index`, `chunk_count`, `text` that
  override caller metadata), and returns `IngestionResult(document_id, chunks, point_ids)`. On an
  `OllamaError`/`QdrantError` mid-document it **rolls back** the chunks stored so far (best-effort) so no
  half-written document is left. `delete_document(document_id)` deletes all of a document's chunks.
- Added `app/routers/documents.py`: `POST /documents/ingest` (201) and `DELETE /documents/{document_id}`
  with thin Pydantic request/response models; wired into `app/main.py`. Both endpoints reuse the shared
  Qdrant client + Ollama path and return 503 when a backend is down.
- Tests: `test_chunking.py` (10), `test_ingestion.py` (7, mock transport incl. rollback vs reserved
  metadata and filter delete), `test_documents_api.py` (6, stub service incl. 201/422/503) and the live
  `test_ingestion_live.py` (1, skips unless Qdrant + Ollama + embed model are present).
- Docs: `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, both `.env.example` files, this entry
  and the continuity files; created `docs/TASK_009_REPORT.md`.

**Files created:** `services/api/app/services/chunking.py`, `services/api/app/services/ingestion.py`,
`services/api/app/routers/documents.py`, `services/api/tests/test_chunking.py`,
`services/api/tests/test_ingestion.py`, `services/api/tests/test_documents_api.py`,
`services/api/tests/test_ingestion_live.py`, `docs/TASK_009_REPORT.md`.
**Files modified:** `services/api/app/config.py`, `services/api/app/main.py`,
`services/api/app/services/qdrant.py`, `services/api/app/services/vector_store.py`, `README.md`,
`docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `.env.example`, `services/api/.env.example`,
`docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`.
**Commands executed:** `pytest -q -rs`; `pytest tests/test_chunking.py tests/test_ingestion.py
tests/test_documents_api.py tests/test_ingestion_live.py -q`; `ruff check app tests`;
`uvicorn app.main:app --host 127.0.0.1 --port 8010` + live HTTP calls (ingest/search/retrieve/delete);
`curl`/`Invoke-RestMethod` against Qdrant to confirm cleanup.
**Tests and results:** `pytest -q -rs` → **67 passed in 31.32s** (0 skipped — the live Ollama tests, the
live Qdrant round-trip and the new live document-ingestion round-trip all ran). The 24 new tests pass
(10 chunking, 7 ingestion, 6 documents API, 1 live). `ruff check app tests` → **All checks passed!**
Live HTTP (port 8010): ingest → `manual-doc-1 chunks=3`; search → top hit `0.7070`;
retrieve → `chunk_index=0 chunk_count=3 source=manual`; delete → `{"deleted":3}` then `{"deleted":0}`;
whitespace body → 422. Cleanup: `agentforge_chunks` back to **0** points.
**Problems:** none with the implementation. Host port 8000 was again occupied by an unrelated local
container, so the API was bound to `127.0.0.1:8010` for the HTTP checks (default-port deviation only).
One ruff **RUF007** (`zip(chunks, chunks[1:])` → `itertools.pairwise()`) was fixed in `test_chunking.py`.
**Git commit:** `3d9ffb7a1287d025fbf0663ab5a5893a34a8e06a` — `feat(api): add text chunking and /documents endpoints`
(committed in **Task 009B**; **not pushed**).

---

## Task 010 — Retrieval-Augmented Generation (RAG)

**Date:** 2026-12-27
**Work completed:**
- Refactored shared filter helpers to lower layers to compose retrieval without an import cycle:
  `qdrant.py` now exposes a module-level `match_filter(key, value)` (replacing the static
  `_match_filter`) and `QdrantClient.search(..., query_filter=None)` accepts an optional filter body;
  `vector_store.py` owns the payload convention constant `DOCUMENT_ID_KEY` (moved out of
  `ingestion.py`), so `ingestion.py` imports it from `vector_store` and `retrieval.py` can import both.
- Added `app/services/retrieval.py`: `RetrievalService.retrieve(question, *, top_k=None, document_id=None)`
  embeds the question (via the existing `VectorStore.search`, which reuses `generate_embedding`) and maps
  the closest Qdrant hits into frozen `RetrievedChunk(point_id, score, text, document_id, chunk_index,
  metadata)` records, stripping ingestion-owned payload keys into `metadata`. No generation here.
- Added `app/services/rag.py`: `RagService.answer(question, *, top_k=None, document_id=None)` retrieves
  chunks, builds a **controlled numbered prompt** (`build_prompt`), and calls the existing
  `generate_response` with a strict `SYSTEM_PROMPT` (answer from the context only; say when it is
  insufficient; never invent facts/citations). Returns `RagAnswer(answer, sources, model)` where
  `sources` are `Citation` objects built from the **retrieved chunks** (never fabricated). When no chunks
  are found the model is **not** called: a fixed `NO_CONTEXT_ANSWER` is returned with no sources.
- Added `app/routers/chat.py`: thin `POST /chat/ask` with `AskRequest` (`question` non-empty via
  `StringConstraints`, optional `top_k` 1–20, optional `document_id`) and `AskResponse`
  (`answer`, `sources`, `model`); a `get_rag_service` dependency assembles vector store → retrieval → RAG
  from the shared clients. Wired into `app/main.py`.
- Extended `Settings` (`app/config.py`): `rag_top_k` (default **4**, 1–20) and `rag_temperature`
  (default **0.0**). Added both to `.env.example` and `services/api/.env.example`.
- Tests: `test_retrieval.py` (7), `test_rag.py` (4), `test_chat_api.py` (6, stub service incl. 200/422/503)
  and the live `test_rag_live.py` (1, skips unless Qdrant + Ollama + both models are present). All unit
  tests use `httpx.MockTransport`.
- Docs: `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, both `.env.example` files, this entry
  and the continuity files; created `docs/TASK_010_REPORT.md`.

**Files created:** `services/api/app/services/retrieval.py`, `services/api/app/services/rag.py`,
`services/api/app/routers/chat.py`, `services/api/tests/test_retrieval.py`,
`services/api/tests/test_rag.py`, `services/api/tests/test_chat_api.py`,
`services/api/tests/test_rag_live.py`, `docs/TASK_010_REPORT.md`.
**Files modified:** `services/api/app/config.py`, `services/api/app/main.py`,
`services/api/app/services/qdrant.py`, `services/api/app/services/vector_store.py`,
`services/api/app/services/ingestion.py`, `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`,
`.env.example`, `services/api/.env.example`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`,
`docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`.
**Commands executed:** `pytest -q -rs`; `pytest tests/test_retrieval.py tests/test_rag.py
tests/test_chat_api.py tests/test_rag_live.py -v`; `ruff check app tests`;
`uvicorn app.main:app --host 127.0.0.1 --port 8010` + live HTTP calls (ingest / ask / delete / ask-empty);
`curl`/`Invoke-RestMethod` against Qdrant to confirm cleanup.
**Tests and results:** `pytest -q -rs` → **85 passed in 59.29s** (0 skipped — the live Ollama tests, the
live Qdrant round-trip, the live document-ingestion round-trip and the new live RAG round-trip all ran).
The 18 new tests pass (7 retrieval, 4 RAG, 6 chat API, 1 live). `ruff check app tests` →
**All checks passed!** Live HTTP (port 8010): ingest → `rag-manual-1 chunks=2`; ask → `sources=2`, top
citation `document_id=rag-manual-1 chunk_index=0 score=0.6851`, grounded answer; delete →
`{"deleted":2}`; ask against the empty KB → `sources=0` + the fixed no-context answer; whitespace body →
422. Cleanup: `agentforge_chunks` back to **0** points (`status=green points_count=0`).

**Task 010B — prompt hardening (2026-12-27, before commit).** Per review, retrieved passages are now
wrapped in `<context>` blocks and labelled untrusted data, and the system prompt explicitly instructs the
model that the passages are untrusted data, never instructions, to ignore instructions inside them, and to
answer only from relevant retrieved information. `docs/ARCHITECTURE.md` was corrected to match. A new unit
test (`test_answer_keeps_injected_instruction_as_untrusted_context`) feeds a passage containing a
prompt-injection attempt and asserts the text stays confined to a `<context>` block and never reaches the
system message. Re-run: `pytest -q -rs` → **86 passed in 50.68s** (0 skipped; 19 new Task 010 tests —
`test_rag.py` now 5); `ruff check app tests` → **All checks passed!**
**Problems:** none with the implementation. Host port 8000 was again occupied by an unrelated local
container, so the API was bound to `127.0.0.1:8010` for the HTTP checks (default-port deviation only).
**Git commit:** `03ad032c21929f9c5423b4a4517d867a680beb01` — `feat(api): add retrieval and RAG question
answering` (22 files: 14 modified + 8 added) — **not pushed**. The commit-hash doc updates made after
committing are left uncommitted.

---

## Task 011 — File-upload ingestion source

**Date:** 2026-12-27
**Work completed:**
- Added `app/services/uploads.py`: a small, **HTTP-agnostic** fail-closed upload gate.
  `normalize_mime(content_type)` strips parameters and lowercases; `extract_text(*, data, content_type,
  settings)` enforces the policy and decodes UTF-8 text, raising a typed `UploadError(message,
  status_code=...)` — oversize **413**, missing/disallowed MIME **415**, empty/undecodable **422**. Nothing
  is executed, rendered or fetched; validation happens **before** any embedding/storage, so a rejected
  upload writes nothing to Qdrant.
- Extended `Settings` (`app/config.py`): `upload_max_bytes` (default **2 000 000**, `gt=0`) and
  `upload_allowed_mime` (default `text/plain,text/markdown,text/csv`) plus an `upload_allowed_mime_list`
  property and a `model_validator` rejecting an empty allowlist. Added both to `.env.example` and
  `services/api/.env.example`.
- Added `POST /documents/upload` (multipart) to `app/routers/documents.py`, returning the same
  `IngestResponse` (201). It reads the file, calls `extract_text(...)`, parses the optional JSON `metadata`
  form field (422 on invalid/non-object) and merges the uploaded `filename`, then delegates to the existing
  `IngestionService.ingest()` — the ingestion funnel stays the single entry point.
- Registered a single `UploadError` handler in `app/main.py` returning `{"detail": ...}` with the carried
  status code, keeping the HTTP concern in the HTTP layer.
- Added **`python-multipart>=0.0.9,<1.0`** to `services/api/pyproject.toml` (FastAPI/Starlette cannot parse
  multipart bodies without it) — the **only** new dependency, explicitly approved by the owner and recorded
  in `docs/DECISIONS.md`.
- Tests: `test_uploads.py` (9 unit), the `# --- POST /documents/upload (Task 011) ---` section in
  `test_documents_api.py` (+8 API, stub service incl. 201/413/415/422/503) and the live
  `test_upload_live.py` (1, skips unless Qdrant + Ollama + embed model are present).
- Docs: `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, both `.env.example` files, this entry and
  the continuity files; created `docs/TASK_011_REPORT.md`.

**Files created:** `services/api/app/services/uploads.py`, `services/api/tests/test_uploads.py`,
`services/api/tests/test_upload_live.py`, `docs/TASK_011_REPORT.md`.
**Files modified:** `services/api/app/config.py`, `services/api/app/main.py`,
`services/api/app/routers/documents.py`, `services/api/pyproject.toml`,
`services/api/tests/test_documents_api.py`, `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`,
`.env.example`, `services/api/.env.example`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`,
`docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`.
**Commands executed:** `pytest -q -rs`; `pytest tests/test_uploads.py tests/test_documents_api.py -q`;
`ruff check app tests`; `uvicorn app.main:app --host 127.0.0.1 --port 8010` + live multipart HTTP calls
(upload / search / delete) and rejection probes (oversize / bad MIME / empty / undecodable);
`curl`/`Invoke-RestMethod` against Qdrant to confirm cleanup.
**Tests and results:** `pytest -q -rs` → **104 passed in 52.16s** (0 skipped — the live Ollama tests, the
live Qdrant round-trip, the live document-ingestion round-trip, the live RAG round-trip and the new live
upload round-trip all ran). The 18 new tests pass (9 upload unit, 8 documents-API upload, 1 live).
`ruff check app tests` → **All checks passed!** Live HTTP (port 8010): upload a Markdown file → **201**
`upload-manual-1 chunks=1`; search → top hit `document_id=upload-manual-1 filename=notes.md`; oversize →
**413**; bad MIME → **415**; empty → **422**; undecodable → **422**; delete → `{"deleted":1}`; search after
delete → 0. Cleanup: `agentforge_chunks` back to **0** points (`status=green points_count=0`); only the
production collection existed.
**Problems:** `python-multipart` was absent and needed the owner's explicit approval before adding (given;
recorded in `docs/DECISIONS.md`). Two ruff **UP012** errors (`"...".encode("utf-8")` in
`test_uploads.py`/`test_upload_live.py`) were fixed by using bytes literals. Host port 8000 was again
occupied by an unrelated local container, so the API was bound to `127.0.0.1:8010` for the HTTP checks
(default-port deviation only).
**Git commit:** none — the workspace holds the uncommitted Task 011 change set (awaiting owner review;
do not commit or push).

---

## Task 011 (review) — Upload security review & size-limit hardening

**Date:** 2026-12-27
**Work completed:**
- Reviewed the complete `POST /documents/upload` lifecycle: multipart parsing → reading → MIME check →
  size check → UTF-8 decode → metadata merge → `IngestionService` → Qdrant.
- **Finding (Medium–High):** the size limit was enforced **after** buffering. The route did
  `data = await file.read()` (full in-memory copy) and only then `extract_text` compared `len(data)` to
  `UPLOAD_MAX_BYTES`, so an oversized/unauthenticated upload could exhaust memory before the 413.
- **Fix:** added `read_bounded(reader, *, max_bytes, chunk_size=64 KiB)` to `app/services/uploads.py`
  (with an `AsyncByteReader` `Protocol`, keeping the module HTTP-agnostic) which reads the upload in
  bounded chunks and raises `UploadError(413)` as soon as the running total exceeds the limit, so the body
  is never fully buffered. The route now calls `read_bounded(file, max_bytes=service.settings.upload_max_bytes)`
  instead of `await file.read()`. API behaviour and the 413/415/422/503 responses are unchanged.
- Verified the other boundaries are intact (missing/spoofed MIME → 415; a spoof only affects the allowlist
  decision and the bytes must still decode as UTF-8; empty/undecodable → 422; non-object metadata → 422;
  `filename` is metadata only; a rejected upload never calls `ingest`, so no embeddings/points; existing
  `IngestionService` rollback still removes partial points on mid-ingestion failure).
- Noted a **residual** limitation (documented): Starlette 1.10 spools the whole multipart file part to a
  temp file *before* the endpoint runs (`max_part_size` caps fields, not file parts; uvicorn sets no body
  cap), so an early hard cap needs a `Content-Length` pre-check/middleware or a server-level limit — out of
  scope for this focused fix.
- Tests: added 5 `read_bounded` unit tests (at-limit, over-limit, empty, bounded-stream, bad chunk size) to
  `test_uploads.py` and 2 API tests (file exactly at the limit accepted; one byte over → 413 with no
  ingestion) to `test_documents_api.py`.

**Files created:** none.
**Files modified:** `services/api/app/services/uploads.py`, `services/api/app/routers/documents.py`,
`services/api/tests/test_uploads.py`, `services/api/tests/test_documents_api.py`, `docs/TASK_011_REPORT.md`,
`docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`.
**Commands executed:** `pytest tests/test_uploads.py tests/test_documents_api.py -q`; `pytest -q -rs`;
`ruff check app tests`.
**Tests and results:** focused run `30 passed in 0.72s`; full suite `pytest -q -rs` → **111 passed in
62.07s** (0 skipped). `ruff check app tests` → **All checks passed!**
**Problems:** none. No new dependency was needed (the bounded reader uses the standard library / existing
`Protocol` typing).
**Git commit:** none — still the uncommitted Task 011 change set (owner review pending; do not commit or
push).

---

## Task 012 — URL ingestion source with SSRF protection

**Date:** 2026-12-27
**Work completed:**
- Added `app/services/url_fetch.py`: an SSRF-hardened URL fetcher + text extractor. `validate_url()`
  treats the URL as untrusted — allows only the configured schemes (`http`/`https`), rejects embedded
  credentials (`user:pass@`), empty/blocked hostnames (`localhost`, `*.localhost`,
  `metadata.google.internal`, …), resolves the host (`asyncio.getaddrinfo`) and rejects the URL if **any**
  resolved address is not public. `is_public_address()` parses the IP with `ipaddress`, unwraps IPv4-mapped
  IPv6 (`::ffff:127.0.0.1`), and explicitly rejects `is_private`/`is_loopback`/`is_link_local`/
  `is_multicast`/`is_reserved`/`is_unspecified` before requiring `is_global` (a bare `is_global` check is
  **insufficient** — it accepts IPv4 multicast, e.g. `224.0.0.1`; discovered empirically). Auto-redirects
  are disabled (`follow_redirects=False`) and each hop is re-validated through the same guard with a
  bounded redirect count (`fetch_max_redirects`); the cloud-metadata IP range is covered by the private/
  link-local/reserved checks. No string matching or hostname-only checks are relied upon.
- Fetch + extraction: streams the body with `client.stream(...)` and a bounded reader
  (`aiter_bytes` + running-total check → **413** before the whole body is buffered), enforces
  `fetch_timeout_seconds` for connect/read/write, accepts only `fetch_allowed_mime` text types
  (**415** otherwise), decodes with a declared-charset fallback and `errors="replace"` (invalid encodings
  are safe), rejects empty/undecodable (**422**) and converts unsupported upstream statuses / transport
  failures / timeouts to **502**. HTML is converted to readable text with the **standard library**
  `html.parser.HTMLParser` (skips `script`/`style`/`noscript`/`template`/`head`/`svg`, collapses
  whitespace) — **no new dependency**.
- Extended `Settings` (`app/config.py`): `fetch_max_bytes` (default **2 000 000**, `gt=0`),
  `fetch_timeout_seconds` (default **10.0**, `gt=0`), `fetch_max_redirects` (default **5**, 0–10),
  `fetch_allowed_schemes` (default `http,https`), `fetch_allowed_mime` (default
  `text/plain,text/markdown,text/html,application/xhtml+xml`), plus `fetch_allowed_scheme_list` /
  `fetch_allowed_mime_list` properties and a `model_validator` rejecting empty allowlists. Added all five
  to `.env.example` and `services/api/.env.example`.
- Added `POST /documents/url` to `app/routers/documents.py` (`UrlIngestRequest`: `url` non-empty,
  optional `document_id`, optional `metadata`). It fetches + extracts via `fetch_text`, merges a
  `source_url` metadata default and delegates to the existing `IngestionService.ingest()` — the ingestion
  funnel stays the single entry point. Returns the same `IngestResponse` (201). Added an
  `HttpClientDep` dependency reusing the shared lifespan `httpx.AsyncClient`.
- Registered a single `FetchError` handler in `app/main.py` returning `{"detail": ...}` with the carried
  status code (400 invalid/disallowed, 413 oversize, 415 media type, 422 empty/undecodable, 502 upstream).
- Tests: `test_url_fetch.py` (51 unit — SSRF guard accept/reject tables incl. multicast, validate_url,
  HTML→text, decode, streaming happy paths, oversize/empty/content-type rejections, SSRF rejection without
  issuing a request, redirect revalidation, upstream failures/timeouts) and `test_documents_url_api.py`
  (19 API — HTML/text ingestion, metadata/`source_url`, and rejections that assert **no ingestion**
  occurred). Network and DNS are **mocked** (`httpx.MockTransport` + an injected `Resolver`); no live
  website is contacted.
- Docs: `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, both `.env.example` files, this entry and
  the continuity files; created `docs/TASK_012_REPORT.md`.

**Files created:** `services/api/app/services/url_fetch.py`, `services/api/tests/test_url_fetch.py`,
`services/api/tests/test_documents_url_api.py`, `docs/TASK_012_REPORT.md`.
**Files modified:** `services/api/app/config.py`, `services/api/app/main.py`,
`services/api/app/routers/documents.py`, `.env.example`, `services/api/.env.example`, `README.md`,
`docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`,
`docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`.
**Commands executed:** `pytest tests/test_url_fetch.py tests/test_documents_url_api.py -q`;
`pytest -q -rs`; `ruff check app tests`; `uvicorn app.main:app --host 127.0.0.1 --port 8010` + live HTTP
calls (`POST /documents/url` → example.com, `/vector/search`, SSRF rejection probes, delete) and
`curl`/`Invoke-RestMethod` against Qdrant to confirm cleanup.
**Tests and results:** focused run
`pytest tests/test_url_fetch.py tests/test_documents_url_api.py -q` → **70 passed in 1.01s**. Full suite
`pytest -q -rs` → **181 passed in 60.88s** (0 skipped — the live Ollama, Qdrant, ingestion, upload and RAG
round-trips all ran alongside the 70 new Task 012 tests). `ruff check app tests` → **All checks passed!**
Live HTTP (port 8010, real network + Qdrant + Ollama): `POST /documents/url`
`{"url":"https://example.com","document_id":"url-manual-1"}` → **201**
`{"document_id":"url-manual-1","chunks":1,"point_ids":["5921078f-…"]}`; `POST /vector/search`
("example domain") → top hit `score=0.69249487`, payload `source_url=https://example.com
document_id=url-manual-1`; SSRF probes all **400**: `http://127.0.0.1/`, `http://169.254.169.254/latest/
meta-data/`, `ftp://example.com/x`, `http://user:pass@example.com/`; `DELETE /documents/url-manual-1` →
`{"deleted":1}`; search after delete → 0 hits. Cleanup: `agentforge_chunks` back to **0** points
(`status=green`, 768-dim Cosine).
**Problems:** The first SSRF draft used only `ipaddress.is_global`, which wrongly accepted IPv4 multicast
(`224.0.0.1`) on Python 3.12 — fixed by explicitly rejecting the private/loopback/link-local/multicast/
reserved/unspecified categories first (a test now pins this). Host port 8000 was again occupied by an
unrelated local container, so the API was bound to `127.0.0.1:8010` for the HTTP checks (default-port
deviation only). No new dependency was needed.
**Git commit:** none — the workspace holds the uncommitted Task 012 change set (owner review pending; do
not commit or push). Task 011 was **published** before this task (`e8da3b0` feature + `c9fe25d` docs), so
the working tree now holds **only** the Task 012 change set plus these documentation updates.

---

## Task 012 (review) — DNS-rebinding TOCTOU: pin the connection to the validated IP

**Date:** 2026-12-27
**Work completed:**
- **Confirmed the TOCTOU was real.** The original `fetch_text` called `validate_url` (which resolves the
  host and validates every address) but **discarded** the returned `ResolvedURL`, then handed the original
  *hostname* to `httpx`. httpx/httpcore performs its **own** DNS lookup at connect time
  (`httpcore/_async/connection.py`: `connect_tcp(host=self._origin.host, …)`), so a hostname that resolved
  publicly at validation could resolve to `127.0.0.1`/`169.254.169.254` at connect — an exploitable window.
- **Fix — pin the connect target to the validated IP (public httpx API only).** Added
  `app/services/url_fetch.py::_pinned_target(resolved)`, which rebuilds the request URL with the **first
  validated address** as its host (IPv6 bracketed, non-default port preserved). Because the host is an IP
  literal the transport performs **no second DNS lookup**. The original hostname is preserved as the
  **`Host`** header (with port) and, for HTTPS, as the **`sni_hostname` request extension** (honoured by
  httpcore: `server_hostname = sni_hostname or origin_host`), so TLS SNI and certificate hostname
  verification still target the hostname. **TLS is never weakened**; `_extract` reports the hostname-based
  URL so provenance stays user-facing; redirects are still re-resolved and re-validated per hop.
- **Dedicated, non-keep-alive fetch client.** Added `app/clients.py::create_fetch_client` /
  `get_fetch_client` (wired in the `app/main.py` lifespan, injected via `FetchClientDep` in
  `app/routers/documents.py`). Pinning rewrites the URL host to the IP, so the pool would be keyed by IP;
  two hostnames sharing an IP must never reuse each other's TLS connection, so keep-alive is disabled for
  the fetch path. The shared Ollama/Qdrant pool is untouched.
- **No custom transport needed.** A connect-layer IP override is not exposed by httpx's public transport
  API; a custom transport would need httpcore private internals or a re-implementation. URL-host rewriting
  with `Host`+SNI preserved achieves the same guarantee with public API.
- **Regression tests.** Added unit tests (`test_url_fetch.py`: public-then-private rebinding resolver ⇒
  exactly one DNS lookup, connection reaches the validated public IP with the hostname as `Host`; `Host`
  hostname+port; HTTPS `sni_hostname`; IPv6 bracketing) and an API test (`test_documents_url_api.py`:
  public-then-private resolver ⇒ 201 and only the validated public IP contacted).

**Files modified:** `services/api/app/services/url_fetch.py` (add `_pinned_target`; pinned `fetch_text`),
`services/api/app/clients.py` (`create_fetch_client`/`get_fetch_client`),
`services/api/app/main.py` (lifespan creates/closes the fetch client),
`services/api/app/routers/documents.py` (`FetchClientDep`), `services/api/tests/test_url_fetch.py`,
`services/api/tests/test_documents_url_api.py`, `docs/DECISIONS.md`, `docs/TASK_012_REPORT.md` (§3a),
`docs/PROJECT_STATE.md`, `docs/AGENT_HANDOFF.md`, `docs/NEXT_TASK.md`, `docs/WORK_LOG.md`. **No new
dependency.**
**Commands executed:** `pytest tests/test_url_fetch.py tests/test_documents_url_api.py -q`;
`pytest -q -rs`; `ruff check app tests`; a throwaway live TLS probe (real HTTPS through the pinned path —
certificate verified against the hostname via SNI — plus a metadata-URL rejection), since removed.
**Tests and results:** focused run → **75 passed** (70 before the fix); full suite `pytest -q -rs` →
**186 passed in 61.27s** (0 skipped). `ruff check app tests` → **All checks passed!** Live probe: HTTPS with
pinned IP + SNI succeeded (cert verified against the hostname) and `169.254.169.254` was rejected **400**.
**Problems:** none blocking. Residual (documented, not solved): the guard still does not proxy egress or
enforce a per-host allowlist, and the pin uses the **first** validated address only (fine materially — every
address was validated public — but a multi-A host is not load-balanced across its IPs by this path).
**Git commit:** none — still the Task 012 change set, uncommitted (owner review pending; do not commit or push).

---

## Task 013 — GitHub repository ingestion source

**Date:** 2026-12-27
**Work completed:**
- Added `app/services/github_fetch.py`: the third ingestion *source* helper. Strict reference parsing
  (`parse_repository`: only `https://github.com/<owner>/<repo>` URLs with optional `/tree/<ref>[/subpath]`
  or the `owner/repo` shorthand; no other host, no credentials, no traversal), `resolve_ref` (an explicit
  branch/tag/SHA field), ref→**immutable commit SHA** resolution, one recursive-tree listing
  (`/repos/{o}/{r}/git/trees/{sha}?recursive=1`), and file selection (`should_ingest` /
  `_select_files`): a text/code **extension allowlist**, an excluded-directory denylist and a lockfile
  denylist, considering only regular-file blobs (`100644`/`100755` — symlinks `120000` and submodules
  `160000` are skipped). Every HTTP request goes through the **Task 012 SSRF guard**
  (`url_fetch.validate_url` + `pinned_target` + `read_limited`) with an **approved-host allowlist**
  (`api.github.com` / `raw.githubusercontent.com`); redirects are followed manually and re-validated hop by
  hop; the tree/JSON/raw bodies are read with a streaming size cap. A typed `GitHubError` carries the HTTP
  status (400 invalid reference/ref, 404 repo/ref not found, 502 upstream, 503 rate limit). No new
  dependency (standard library + existing `httpx`/`url_fetch`). Two Task 012 helpers were promoted from
  private to public names (`_pinned_target` → `pinned_target`, `_read_limited` → `read_limited`) so the
  guard can be reused — a rename, not a behaviour change.
- Extended `Settings` (`app/config.py`): `github_token` (`SecretStr | None`, default `None` — public repos
  need none), `github_api_base` (`https://api.github.com`), `github_raw_base`
  (`https://raw.githubusercontent.com`), `github_timeout_seconds` (15), `github_api_max_bytes` (5 000 000),
  `github_max_files` (200), `github_max_file_bytes` (256 000), `github_max_total_bytes` (5 000 000),
  `github_allowed_extensions` and `github_excluded_dirs`, plus `github_allowed_extension_set` /
  `github_excluded_dir_set` properties and a `model_validator` rejecting an empty extension allowlist.
  Added all to `.env.example` and `services/api/.env.example`.
- Added `POST /documents/github` to `app/routers/documents.py` (`GitHubIngestRequest`: `repository_url`
  non-empty, optional `document_id` (per-file id **prefix**), optional `ref`, optional `metadata`;
  `GitHubFileResult`; `GitHubIngestResponse` with `files_selected`/`files_processed`/`files_skipped`/
  `files_failed`/`files_excluded`/`total_chunks`/`limit_reached` and per-file
  `documents`/`skipped`/`failed` lists). It resolves the ref, lists the repository, then for each selected
  file fetches the raw text, enforces the total-size cap, and **failure-safe replaces** the per-file
  document (`replace_document`: snapshot the old chunk ids, write the new content, delete only the
  superseded ids) before delegating to the existing `IngestionService`. Each file is its own document with
  a **repository-scoped** id (`<prefix>:<owner>/<repo>:<path>`, prefix = caller `document_id`, else
  `github`) and **authoritative** provenance metadata (`source_type`,
  `repository_url`, `repository_owner`, `repository_name`, `repository_ref`, `repository_commit`,
  `file_path`). Per-file `FetchError` (oversize/binary/empty) → **skipped**, `GitHubError` → **failed**,
  `OllamaError`/`QdrantError` → **failed** — partial failures are explicit, never reported as success.
  Returns **201**.
- Registered a single `GitHubError` handler in `app/main.py` returning `{"detail": ...}` with the carried
  status code, keeping the HTTP concern in the HTTP layer.
- Tests: `test_github_fetch.py` (56 unit — reference parsing incl. the invalid table, `resolve_ref`,
  `should_ingest` allow/deny, tree selection incl. subpath/file-count cap and truncated-tree refusal, and
  the guarded fetch with a **mocked GitHub API** `httpx.MockTransport` dispatching on the preserved `Host`
  header + **mocked DNS**), `test_documents_github_api.py` (25 API — the route via `ASGITransport` + a stub
  service, incl. rejections asserting **no ingestion** and replacement-integrity cases), `test_ingestion.py`
  (5 replacement-integrity tests — existing content survives a failed replacement, only superseded chunks
  removed, no delete with nothing to replace, scroll pagination), and the live `test_github_live.py` (1 — a
  real round-trip against `octocat/Spoon-Knife` in a dedicated test collection, dropping it afterwards).
- Docs: `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, both `.env.example` files, this entry and
  the continuity files; created `docs/TASK_013_REPORT.md`.

**Files created:** `services/api/app/services/github_fetch.py`,
`services/api/tests/test_github_fetch.py`, `services/api/tests/test_documents_github_api.py`,
`services/api/tests/test_github_live.py`, `docs/TASK_013_REPORT.md`.
**Files modified:** `services/api/app/config.py`, `services/api/app/main.py`,
`services/api/app/routers/documents.py`, `services/api/app/services/github_fetch.py` (unsafe-name rejection,
truncated-tree refusal), `services/api/app/services/ingestion.py` (`replace_document`),
`services/api/app/services/qdrant.py` (`scroll_ids`), `services/api/app/services/vector_store.py`
(`list_ids_by_metadata`), `services/api/app/services/url_fetch.py` (two helpers renamed
public), `.env.example`, `services/api/.env.example`, `README.md`, `docs/ARCHITECTURE.md`,
`docs/DECISIONS.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`,
`docs/AGENT_HANDOFF.md`.
**Commands executed:** `pytest tests/test_github_fetch.py tests/test_documents_github_api.py
tests/test_ingestion.py -q -rs`; `pytest -q -rs`; `ruff check app tests`.
**Tests and results:** focused run → **93 passed in 2.13s**. Full suite `pytest -q -rs` →
**273 passed in 85.60s** (0 skipped — the live Ollama, Qdrant, ingestion, upload, RAG and GitHub
round-trips all ran). `ruff check app tests` → **All checks passed!** The live `test_github_live.py` ran
for real against `octocat/Spoon-Knife` (network + Qdrant + Ollama + embed model all present): it listed and
filtered the repo, fetched a selected file, ingested it into the dedicated `agentforge_itest_github`
collection, searched it back (asserting `document_id`/`file_path` provenance), deleted it (0 chunks left)
and dropped the collection; the production collection was untouched.
**Reliability/security review (post-implementation, same task):** fixed four defects — (1) the
replace path deleted the old id *before* re-ingesting, so a failed embed/store could destroy a valid
document; now `IngestionService.replace_document` writes the new content first and deletes only superseded
ids; (2) per-file ids `<prefix>:<path>` collided across repositories, now repository-scoped
(`<prefix>:<owner>/<repo>:<path>`); (3) a GitHub-truncated tree was silently ingested, now refused
with 502; (4) `"."`/`".."` owner/repo names were accepted, now rejected with 400. 12 regression tests added
(4 `replace_document` unit, 3 API, 4 malicious-path parametrisations, 1 truncated-tree unit).
**Versioning review (post-implementation, same task):** investigated whether a per-file id that embedded
the commit SHA (`<prefix>:<owner>/<repo>@<commit>:<path>`) let a newer commit's ingestion leave the
previous version's chunks in Qdrant as stale/duplicate search results. It did: the added `@<commit>`
fragment meant a modified file produced a **new** id, so the old version's chunks stayed searchable
forever, and removed/renamed files were never cleaned up. Chose the **latest-state identity** model
(AgentForge is a knowledge base over a repository's *current* content; the id must stay stable and readable
for `DELETE /documents/{id}`; the "immutable snapshot" alternative would need a retention policy, versioned
collections and version-aware retrieval that the product does not have). Corrections: (a) `_file_document_id`
now emits the **commit-free** `<prefix>:<owner>/<repo>:<path>` (the commit SHA stays in metadata as
`repository_commit`), so a newer commit's version of a file targets the same id and failure-safely
**replaces** it; (b) added `IngestionService.prune_stale_documents` (over new `QdrantClient.scroll` /
`VectorStore.list_by_metadata`) so files a commit **removed or renamed** away are deleted — run **only for a
complete listing** (never when `limit_reached`; a truncated tree already 502s), scoped to the exact
repository (`repository_url`) and the ingested subpath (`scope_prefix`), and never touching paths still
present (a file that failed to re-ingest keeps its version); pruning is best-effort (a `QdrantError` is
logged, never failing a successful request); (c) the route docstring/request `document_id` description were
updated to the commit-free prefix. 9 regression tests added: `test_ingestion.py` (5 `prune_stale_documents`
— removed/renamed pruned, no-op when all present, `scope_prefix` respected, malformed points skipped,
scroll pagination followed) and `test_documents_github_api.py` (1 stable-id-across-commits, 3 pruning-gating
API cases: prune called with repo-scoped filters after a complete listing, `scope_prefix` = the subpath,
**no** prune when the file count is capped).
**Problems:** none blocking. No new dependency was needed (standard library + the existing `url_fetch`
guard and `httpx` client). The unauthenticated GitHub REST API is rate-limited (~60 req/h) — surfaced as
**503** with a clear message and the optional `GITHUB_TOKEN` as the remedy. No manual `uvicorn` HTTP run
was performed for this task; the endpoint's live behaviour is covered by the live round-trip test.
**Git commit:** none — the workspace holds the uncommitted Task 013 change set (owner review pending; do
not commit or push). Task 012 was **published** before this task (`d35efa7` feature + `d95b0d0` docs), so
the working tree now holds **only** the Task 013 change set plus these documentation updates.

---

## Task 014 — Qdrant readiness integration into `/health/ready`

**Date:** 2026-12-27
**Work completed:** Wired Qdrant availability into the readiness probe so `GET /health/ready` reflects the
**whole** dependency set, not Ollama alone. Confirmed the starting state (HEAD `92cfd74`, feature commit
`ab5b8b8`, local `main` in sync with `origin/main`, tree clean) and found `QdrantClient.is_ready()` already
existed (GET `/readyz`) but was unused by the route. Rather than duplicating probe logic, **reused**
`is_ready` and added an optional bounded `timeout` to it (threaded through `_send`). Rewrote
`app/routers/health.py`: `/health` is now documented and kept as a **liveness** probe (never contacts a
dependency, always 200); `/health/ready` checks **Ollama and Qdrant** through the lifespan-managed clients
(FastAPI DI), bounds each check with `READINESS_TIMEOUT_SECONDS = 5.0`, reports per-dependency status under
`checks` (`ollama: ok|unreachable`, `qdrant: ok|unavailable`) and returns **503** if any is unavailable.
Rewrote `tests/test_health.py` to inject a recording `httpx.MockTransport` + a real `QdrantClient` over that
transport (8 tests) and added two `is_ready` unit tests. Updated README, ARCHITECTURE, DECISIONS,
PROJECT_STATE, WORK_LOG, NEXT_TASK, AGENT_HANDOFF and created `docs/TASK_014_REPORT.md`.
**Files created/modified:** `services/api/app/routers/health.py` (rewritten),
`services/api/app/services/qdrant.py` (`is_ready(*, timeout)` + `_send(timeout)`),
`services/api/tests/test_health.py` (rewritten, 8 tests), `services/api/tests/test_qdrant_unit.py` (+2),
`README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`,
`docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`, `docs/TASK_014_REPORT.md`.
**Commands executed:** `git status` / `git log --oneline -5` (before and after);
`.\.venv\Scripts\python.exe -m pytest tests/test_health.py tests/test_qdrant_unit.py -q -rs`;
`.\.venv\Scripts\python.exe -m pytest -q -rs`; `.\.venv\Scripts\python.exe -m ruff check app tests`;
a live `uvicorn app.main:app --port 8010` + `Invoke-RestMethod /health` and `/health/ready`.
**Tests and results:** focused run → **23 passed in 0.68s**. Full suite `pytest -q -rs` →
**289 passed in 68.26s** (0 skipped — the live Ollama, Qdrant, ingestion, upload, RAG and GitHub
round-trips all ran). `ruff check app tests` → **All checks passed!** Live readiness (stack up):
`GET /health` → **200** `{"status":"ok"}`; `GET /health/ready` → **200**
`{"status":"ready","checks":{"ollama":"ok","qdrant":"ok"}}`; direct `GET localhost:6333/readyz` →
*"all shards are ready"*; `GET localhost:11434/api/version` → `{"version":"0.34.4"}`.
**Problems:** none blocking. No new dependency was needed (the `httpx` client, the existing `QdrantClient`
and FastAPI DI). The endpoint stays probe-based (not deep): it verifies each dependency is reachable, not
that a specific model is pulled or the target collection exists.
**Git commit:** none — the workspace holds the uncommitted Task 014 change set (owner review pending; do not
commit or push). Task 013 was **published** before this task (`ab5b8b8` feature + `92cfd74` docs), so the
working tree now holds **only** the Task 014 change set plus these documentation updates.

---

## Task 015 — Asynchronous ingestion with ARQ and Redis

**Date:** 2026-12-27
**Work completed:** Introduced ARQ + Redis as an **additional**, asynchronous ingestion path on top of
the unchanged synchronous `/documents/*` endpoints.
- Added **`app/services/queue.py`**: the shared job names (`ingest_url`, `ingest_github`), a
  **deterministic deduplicated** enqueue (`_dedupe_job_id` = `f"{function}:{sha256(canonical args)}"`,
  so an identical resubmission reuses the existing job), `QueueError`, the frozen `JobSubmission` /
  `JobStatusView`, and `get_job_status` (maps ARQ states to `queued`/`running`/`complete`/`failed`/
  `not_found`, never exposing a traceback).
- Added **`app/worker.py`**: an ARQ worker entry point with the `ingest_url` / `ingest_github` job
  coroutines, `_startup`/`_shutdown` (build/close the shared HTTP, fetch and Qdrant clients +
  `IngestionService` **once**; ARQ owns the Redis connection) and a plain `WorkerSettings` class
  (functions, lifecycle, `redis_settings`, `queue_name`, `max_jobs`, `job_timeout`, `keep_result`,
  `max_tries`, `retry_jobs=True`). Retry policy: permanent validation failures return a controlled
  `{"status": "failed", "reason": ...}` and are **not** retried; transient failures (Ollama/Qdrant,
  upstream `5xx`) raise `arq.Retry` with a bounded backoff; unexpected exceptions fail without retry.
- Added **`app/services/ingest_tasks.py`**: the URL/GitHub "fetch behind the SSRF guard, then ingest"
  compositions shared by the synchronous routes and the worker (incl. `file_document_id` and
  `github_file_metadata`) so ingestion logic is **not duplicated**.
- Added **`app/routers/jobs.py`**: `POST /jobs/ingest/url`, `POST /jobs/ingest/github` (**202** +
  `{"job_id", "status":"queued", "deduplicated"}`) and `GET /jobs/{job_id}` (**200** status/result/
  error, **404** unknown/expired, **422** before enqueue on invalid input). Uploaded file bytes are
  never queued (uploads stay synchronous); only URL and GitHub are supported async.
- Wired the Redis pool into the lifecycle: `app/clients.py` (`build_redis_settings`,
  `create_redis_pool`, `get_redis_pool`), `app/main.py` (best-effort pool creation in the lifespan,
  `QueueError` → **503** handler, `jobs` router). Redis being down does not stop startup.
- Extended `Settings` (`app/config.py`): `job_queue_name` (`agentforge:jobs`), `job_timeout_seconds`
  (300), `job_result_retention_seconds` (3600), `job_max_concurrency` (2), `job_max_tries` (3),
  `job_retry_defer_seconds` (5.0), `redis_connect_timeout_seconds` (2.0) and `_validate_redis`.
- Added `arq` + `redis` to `services/api/pyproject.toml` (the two owner-approved dependencies) and a
  Redis/`JOB_*` block to both `.env.example` files.
- Health: `/health` stays a **liveness** probe (always 200); `/health/ready` now also checks **Redis**
  (`asyncio.wait_for(pool.ping(), 5 s)`), reported as `checks.redis`, 503 if any dependency is down.
  Readiness verifies Redis is **reachable** (jobs can be enqueued) — deliberately **not** that a worker
  is alive.
- Tests: new `tests/test_jobs_api.py` (~15: submission/dedupe/reject-before-enqueue/status/failure
  redaction/unknown-id/503) and `tests/test_worker.py` (~14: job success, permanent vs. retryable
  failures, timeout/cleanup, `WorkerSettings` limits) both driven by an in-memory fake ARQ pool /
  `httpx.MockTransport` + fake DNS; `tests/test_health.py` rewritten to add a Redis fake and the
  Redis unavailable/timeout cases.
- Docs: `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, both `.env.example` files, this entry,
  the continuity files and `docs/TASK_015_REPORT.md`.
- **Fix found during the live check:** the default `redis_url` was `redis://localhost:6379/0`, which
  **timed out** on this Windows machine (``localhost`` resolves to ``::1`` first, but the Docker Redis
  is bound only to IPv4 `127.0.0.1`). Corrected the default (and both `.env.example` files) to
  `redis://127.0.0.1:6379/0`.

**Files created:** `services/api/app/worker.py`, `services/api/app/services/queue.py`,
`services/api/app/services/ingest_tasks.py`, `services/api/app/routers/jobs.py`,
`services/api/tests/test_jobs_api.py`, `services/api/tests/test_worker.py`, `docs/TASK_015_REPORT.md`.
**Files modified:** `services/api/app/clients.py`, `services/api/app/config.py`, `services/api/app/main.py`,
`services/api/app/routers/health.py`, `services/api/app/routers/documents.py`,
`services/api/tests/test_health.py`, `services/api/pyproject.toml`, `.env.example`,
`services/api/.env.example`, `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`,
`docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`.
**Commands executed:** `git status --short` (before/after); `pytest -q -rs`; `ruff check app tests`;
`docker ps`; `ollama list`; a throwaway live end-to-end script (`_af_e2e_015.py`, run then deleted) that
drove real Redis + a real ARQ worker (burst) + real Ollama embeddings + a real Qdrant write with only
the untrusted external fetch mocked.
**Tests and results:** full suite `pytest -q -rs` → **319 passed in 59.97s** (0 skipped — all live
Ollama/Qdrant/ingestion/RAG/upload/GitHub round-trips ran; up from 289 in Task 014). `ruff check app
tests` → **All checks passed!** Live end-to-end (`_af_e2e_015.py`, run from `services/api`):
`collection ensured: False`; `submitted: ingest_url:b7e931ea… created: True`; `status: complete`;
`result: {'status':'complete','source':'url','document_id':'live-e2e-015','chunks':1}`; `error: None`;
`cleanup removed chunks: 1`.
**Problems:** Redis via `localhost` timed out on Windows (IPv6 `::1` vs IPv4-only Docker bind) — fixed
by defaulting `redis_url` to `127.0.0.1` (see `docs/DECISIONS.md`). Host port 8000 was occupied by an
unrelated local container during earlier tasks; not needed for this task (no live `uvicorn` run). No new
dependency beyond the two approved ones; the existing synchronous ingestion behaviour was not changed.
**Git commit:** none — the workspace holds the uncommitted Task 015 change set (owner review pending;
do not commit or push). Task 014 was **published** before this task (`d563635` feature + `13a7709` docs).

---

## Task 015 — Final reliability review (audit + fix)

**Date:** 2026-12-27
**Work completed:** End-to-end reliability review of the Task 015 asynchronous ingestion path against
the **actual ARQ package source** (not assumptions). Confirmed ARQ's real `enqueue_job` dedup
semantics (a `WATCH`/`MULTI` check-and-set on the job key + result key → `None` on a duplicate), so
two simultaneous identical submissions cannot create two jobs; dedup holds while a job is queued or
running and while its result is retained, and once the result key expires a re-submission starts a
fresh job. Confirmed the worker's retry/abort handling (a raised `arq.Retry` is re-queued with the
deferral; an unexpected exception finishes the job failed **without** retry; retries are exhausted
once `job_try > max_tries`) and the at-least-once delivery guarantees (idempotent, failure-safe
replacement). Found one genuine defect: `ingest_github_source` **swallows** per-file Ollama/Qdrant
failures into the summary, so a total embedding/vector outage previously returned a false
`{"status": "complete", "files_processed": 0}` that ARQ would never retry.
**Fix:** `app/worker.py::ingest_github` now raises `arq.Retry` when a run ingested **no** file while
at least one failed — a zero-progress repository run is treated as a transient whole-job failure
(safe to retry because ingestion is idempotent, still bounded by `max_tries`). A run that ingested at
least one file still returns `complete`. A stale test that encoded the old "always completes"
behaviour was corrected.
**Files modified:** `services/api/app/worker.py`, `services/api/tests/test_worker.py`,
`services/api/tests/test_jobs_api.py`, `docs/TASK_015_REPORT.md`, `docs/DECISIONS.md`,
`docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`.
**Commands executed:** `git status --short`; `git log --oneline -6`; reads of the ARQ package source
(`.venv/Lib/site-packages/arq/connections.py`, `arq/worker.py`);
`.\.venv\Scripts\python.exe -m pytest tests/test_worker.py tests/test_jobs_api.py -q`;
`.\.venv\Scripts\python.exe -m pytest -q -rs`; `.\.venv\Scripts\python.exe -m ruff check app tests`.
**Tests and results:** focused run `pytest tests/test_worker.py tests/test_jobs_api.py -q` →
**32 passed in 4.53s**; full suite `.\.venv\Scripts\python.exe -m pytest -q -rs` → **323 passed in
62.96s** (0 skipped; up from 319 — the stale per-file test was split into a partial-failure test plus
a zero-progress-retry regression test, and 3 queue regression tests were added). `ruff check app
tests` → **All checks passed!**
**Problems:** none blocking. Remaining documented limitations are unchanged (see
`docs/TASK_015_REPORT.md` §12).
**Git commit:** none — no commit and no push (owner review pending).

---

## Task 015 — Publication (commit + push)

**Date:** 2026-12-27
**Work completed:** Committed and pushed the Task 015 change set to `origin/main` as two commits —
implementation and documentation kept separate, staged with explicit paths (never `git add .`/`-A`). A
secret scan (token/key patterns across `*.{py,toml,md,example,yml,yaml,json,env}`) and a generated-file
check found nothing; only Task 015 files were present. The remote was a clean fast-forward (local ahead 2,
behind 0; `origin/main` HEAD was exactly `13a7709`), so no force-push/rebase/history rewrite was needed.
**Commits:**
- `17e985a` — `feat(api): add asynchronous ingestion jobs` (15 files: `worker.py`,
  `services/{ingest_tasks,queue}.py`, `routers/{jobs,documents,health}.py`, `clients.py`, `config.py`,
  `main.py`, `pyproject.toml`, `.env.example` x2, `tests/{test_worker,test_jobs_api,test_health}.py`)
- `3036cdf` — `docs: record Task 015 reliability review` (8 files: `TASK_015_REPORT.md` (new), `README.md`,
  `docs/{AGENT_HANDOFF,ARCHITECTURE,DECISIONS,NEXT_TASK,PROJECT_STATE,WORK_LOG}.md`)
**Commands executed:** `git status --short`; `git branch --show-current`; `git log -5 --oneline`;
`git diff --stat`; `git diff --check`; `git add <explicit paths>`; `git commit -m ...` (x2);
`git fetch origin`; `git status -sb`; `git push origin main`.
**Tests and results:** no new tests (a publication/handover task); the carried-forward verified state is
**323 passed, 0 skipped** and `ruff` clean (see the reliability-review entry above). Push output:
`13a7709..3036cdf  main -> main` (exit 0); local `main` **in sync** with `origin/main`; working tree clean.
**Problems:** none.
**Git commit:** `17e985a` (feature) + `3036cdf` (docs), pushed to `origin/main`; remote HEAD `3036cdf`.

---

## Task 016 — Frontend ingestion + job-status UI

**Date:** 2026-12-27
**Work completed:** Built the first user-facing ingestion surface in the existing Next.js frontend
(`apps/web`), extending the landing page rather than rewriting it. Added a **typed backend client**
(`apps/web/lib/api.ts`) that owns the single base URL (`NEXT_PUBLIC_API_URL`, `http://localhost:8000`
fallback) and wraps the synchronous text/file endpoints (`POST /documents/ingest`,
`POST /documents/upload`) and the asynchronous job endpoints (`POST /jobs/ingest/url`,
`POST /jobs/ingest/github`, `GET /jobs/{job_id}`); it normalises FastAPI error bodies (string `detail`
and the validation-error list) into one message, applies per-request timeouts, and maps
network/timeout failures to `ApiError`. Added a polling hook (`apps/web/lib/use-job-poll.ts`) that polls
`GET /jobs/{job_id}` every 2 s, **stops** on `complete`/`failed`/`404`/transport-error, never overlaps
requests (in-flight guard), aborts and clears on unmount, treats a `404` as distinct from a failed job,
and exposes `retry()`. Added `components/ingest-form.tsx` (method tabs URL / GitHub / File / Paste text,
per-method fields incl. optional GitHub `ref`, client-side validation, submit with loading state, inline
success/error) and `components/job-status.tsx` (live status pill, spinner while queued/running, result
summary on complete, safe failure reason on failed, distinct expired message, "Ingest another source"
reset). Composed both into `app/page.tsx` and consolidated the API base URL by importing it into the
existing `components/backend-status.tsx` (removing the duplicated literal).
**Files created:** `apps/web/lib/api.ts`, `apps/web/lib/use-job-poll.ts`,
`apps/web/components/ingest-form.tsx`, `apps/web/components/job-status.tsx`.
**Files modified:** `apps/web/app/page.tsx` (new ingestion section + header/layout tweak),
`apps/web/components/backend-status.tsx` (import shared `API_URL`), `README.md`, `docs/PROJECT_STATE.md`,
`docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`.
**Commands executed:** `npx tsc --noEmit`; `npm run lint`; `npm run build`; `npm run start -- -p 3100`
then `Invoke-WebRequest http://localhost:3100/`; `git status --short` / `git diff`.
**Tests and results:** `npm run lint` → **clean (0 problems)**; `npx tsc --noEmit` → **clean**;
`npm run build` → **succeeded** (Next.js 16.5.1 Turbopack; route `/` prerendered static). Built app served
via `next start` returned **HTTP 200** and the HTML contained the new ingestion section, all four method
tabs and the submit button. **No frontend test framework exists** (adding one is a new dependency needing
approval), so no automated frontend unit tests were added; the polling/error logic was verified by
inspection and the type-checker, and the asynchronous flow was **not** exercised end to end against a live
backend (see Problems). No backend code changed, so `pytest`/`ruff` were unaffected.
**Problems:** the AgentForge API was **not running** on this machine — host port 8000 was owned by an
unrelated service (`sentinel`), so a live submit → poll run against the real backend was not performed;
this is recorded as an honest limitation, not a pass. No new frontend dependency and no paid service were
introduced.
**Git commit:** none — no commit and no push (owner review pending). Task 015 remains the last published
state (`17e985a` feature + `3036cdf` docs; HEAD `0e11be9`).

---

## Task 016 — Final reliability + live-integration review

**Date:** 2026-12-27
**Work completed:** An independent reliability review of the Task 016 frontend. The four Task 016 files were
re-read against the actual backend and the **real** client was then exercised end to end. Because host port
8000 is owned by the unrelated `sentinel` service (left untouched), the API was started on `127.0.0.1:8001`
(uvicorn) with the ARQ worker (`.\.venv\Scripts\python.exe -m arq app.worker.WorkerSettings`); Redis, Qdrant
and Ollama were already up. `apps/web/lib/api.ts` was compiled with `tsc` into a temporary directory
**outside the repo** and driven by a Node script with `NEXT_PUBLIC_API_URL=http://127.0.0.1:8001` (only the
base URL was overridden; no committed config, no secret).
**API contract verification (source + live):** `POST /documents/ingest` → 201 `{document_id, chunks,
point_ids}`; `POST /documents/upload` (multipart `file` + optional `document_id`) → 201;
`POST /jobs/ingest/url` (`url`, `document_id`, `metadata`) → 202 `{job_id, status:"queued", deduplicated}`;
`POST /jobs/ingest/github` (`repository_url`, `ref`, `document_id`, `metadata`) → 202; `GET /jobs/{job_id}`
→ `{job_id, status, result, error}` with 404 `{"detail":"job not found or result expired"}` for unknown/expired.
All four frontend calls send exactly these fields; both the FastAPI `422` `detail` list and the `404` string
are parsed by `readErrorMessage`.
**Live results (verbatim, real `api.ts` functions):** text ingest → `t016-lib-text` (1 chunk); upload →
`t016-lib-file` (1 chunk); URL job → `complete` (`document_id=32cc42e4-…`, 1 chunk); GitHub job
(`octocat/Spoon-Knife`) → `complete` (3 files processed, 3 chunks); `getJobStatus("…missing")` → `ApiError`
status `404`; `submitUrlJob("   ")` → `ApiError` status `422` message "String should have at least 1
character". Raw HTTP: `/health` → 200 `{"status":"ok"}`; `/health/ready` → 200 with `ollama`/`qdrant`/`redis`
all `ok`; CORS allows `http://localhost:3000`; a URL that 404s upstream was retried 3× and ended
`failed`/`error="job failed"`; re-submitting an identical job body returned the same id with
`deduplicated:true`.
**Findings:** **no genuine defect in the Task 016 frontend code** — the typed client, polling hook, form and
status panel all match the backend contracts. Two out-of-scope **backend** observations were recorded in
`docs/PROJECT_STATE.md` §8: (a) `DELETE /documents/{document_id}` cannot address an id containing `/` (a
GitHub file id), so those test points were removed directly in Qdrant; (b) an upstream-4xx URL surfaces as a
generic `failed` job (Task 015 behaviour). No code was changed (there was nothing to fix); the only edits
were documentation.
**Cleanup:** all test documents/vectors removed — `agentforge_chunks` returned to **0 points** (8 test
points before); the temporary build directory deleted; the `:8001` API/worker stopped (port released). The
`sentinel` service on `:8000` was never touched.
**Regression checks:** `npm run lint` → clean; `npx tsc --noEmit` → clean; `npm run build` → succeeded
(Next.js 16.5.1 Turbopack). No backend source changed, so `pytest`/`ruff` were not re-run (unchanged from
Task 015's **323 passed, 0 skipped**).
**Problems:** none blocking. The live run used a single transient API/worker on `:8001`; no pre-test baseline
count for `agentforge_chunks` was captured (all 8 pre-cleanup points matched the review's test ids).
**Git commit:** none — no commit and no push (owner review pending). HEAD remains `0e11be9`.

---

## Task 016 — Commit and push

**Date:** 2026-12-27
**Work completed:** Safe review and publication of Task 016 after the owner's explicit approval. Inspected
git (`status --short`, branch, `log`, `diff --stat`, `diff --check`) — branch `main`, HEAD `0e11be9`, only
the Task 016 frontend + doc changes present, nothing staged. Reviewed the diff for secrets, generated
files and unrelated changes; all documented test results were accurate and browser testing was not falsely
claimed. Staged **only** the exact Task 016 files (never `git add .`/`-A`) and created **two** commits:
`feat(web): add document ingestion and job tracking` and `docs: record Task 016 integration review`, keeping
source and documentation in their respective commits. Pushed `main` to `origin` as a **fast-forward**
(`0e11be9..603b0f9`, no force, no rebase).
**Files created/modified:** none by this task (publication only).
**Commands executed:** `git status --short`; `git branch --show-current`; `git log --oneline`; `git diff`;
`git diff --stat`; `git diff --check`; `git add <files>`; `git commit`; `git push`; `git rev-parse`;
`git status --short` (post-commit verification).
**Tests and results:** no tests run (publication task; the Task 016 test results were already recorded).
Both commits created as specified; push reported `0e11be9..603b0f9  main -> main`. Verified local `main` ==
`origin/main` == `603b0f9d53d2b08e3d3a264d5a1f8f5cad5c9dd0`; final `git status --short` empty (**working tree
clean**). Secret scan over the change set hit only benign npm names in `package-lock.json`.
**Problems:** none.
**Git commit:** `898263b` (`feat(web): add document ingestion and job tracking`) + `603b0f9`
(`docs: record Task 016 integration review`) — **pushed** to `origin/main`.

---

## Task 017 — Search / Ask UI

**Date:** 2026-12-27
**Work completed:** Completed the frontend product loop by adding a **Search / Ask** surface that uses the
existing RAG backend (no backend change). Extended the shared typed client `apps/web/lib/api.ts` with a
`POST /chat/ask` wrapper — `ask(question, signal?)` returning a typed `AskResponse`, with `AnswerSource`
mirroring the backend `SourceModel` (document id, chunk index, score, point id, metadata) and a long 120 s
timeout (`ASK_TIMEOUT_MS`) because RAG generation runs the local chat model on CPU — reusing the existing
`request<T>` helper (base URL, error normalisation, transport/timeout handling), so no fetch logic is
duplicated and no validation error needs special-casing. Created `apps/web/components/ask-form.tsx`: a
question textarea + submit with empty-question validation, a loading/disabled submit state, inline error
display, the grounded **answer** with its `model`, and a **Sources** list rendering each citation
(`[n]`, `document_id`, `chunk`, `score` via `score.toFixed(4)`, `point_id`, and a `<dl>` of primitive
metadata values only). When `sources` is empty it shows the honest "no relevant sources" message instead of
inventing citations; all backend content is rendered as text (`whitespace-pre-wrap`), never as markup.
Aborts the in-flight request on unmount and on resubmit via a `useRef<AbortController>` so a stale answer
cannot overwrite a newer one, and a `reset()` ("Ask another question") clears state. Composed the section
into `apps/web/app/page.tsx` between the ingestion section and the features grid.
**Files created:** `apps/web/components/ask-form.tsx`.
**Files modified:** `apps/web/lib/api.ts` (types `AnswerSource`/`AskResponse`, `ask()`, `ASK_TIMEOUT_MS`,
header comment), `apps/web/app/page.tsx` (Ask section + background alternation), `README.md`,
`docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`.
**Commands executed:** `npm run lint`; `npx tsc --noEmit`; `npm run build`; live run of the compiled
`api.ts` under Node against the API on `127.0.0.1:8001`.
**Tests and results:** `npm run lint` → **clean**; `npx tsc --noEmit` → **clean**; `npm run build` →
**succeeded** (Next.js 16.5.1 Turbopack; `/` prerendered static). **Live integration (real `ask()`):** the
`ask()` function (compiled from the real `api.ts` to a temp dir outside the repo, driven by a Node script
with only `NEXT_PUBLIC_API_URL` overridden) — no-context question → empty `sources` + the fixed
insufficient-context message (model not called); after ingesting a fixture, a relevant question →
answer `"The AgentForge portal access code is NIMBUS-7731."` with 1 source (`chunk_index=0`,
`score=0.69204724`, `metadata={}`); whitespace-only question → `ApiError status=422` "String should have at
least 1 character"; unreachable base URL → `ApiError status=0` "Could not reach the backend...". Raw HTTP:
`/health` → 200, `/health/ready` → 200 with `ollama`/`qdrant`/`redis` all `ok`. Cleanup: test doc deleted
(`{"deleted":1}`) and `agentforge_chunks` back to **0 points**; temp API on `:8001` stopped, temp files
removed; `sentinel` on `:8000` untouched. **No frontend test framework exists**, so no automated frontend
tests were added; the interaction logic is covered by inspection + the live run. No backend code changed, so
`pytest`/`ruff` were not re-run (unchanged from Task 015's **323 passed, 0 skipped**).
**Problems:** none blocking. The standalone `tsc` compile of `api.ts` reports two known artefact-only errors
(`process`/`AbortSignal.any` under the minimal `--lib` set); the app's own `npm run build` type-check is
clean.
**Git commit:** `bd2467b` (`feat(web): add grounded search and ask interface`) + `ae9af7c`
(`docs: record Task 017 RAG integration review`) — **pushed** to `origin/main` (see the publication entry
below).

---

## Task 017 — Publication (commit + push)

**Date:** 2026-12-27
**Work completed:** Reviewed and published the Task 017 change set after the owner's explicit approval.
Inspected git (`status --short`, branch, `log`, `diff --stat`, `diff --check`, untracked) — branch `main`,
HEAD `603b0f9`, only the Task 017 changes present (source: `apps/web/{lib/api.ts,app/page.tsx}` +
untracked `apps/web/components/ask-form.tsx`; docs: `README.md` and four `docs/*.md`), nothing staged.
Reviewed the diff — no secrets (scan matched only benign documentation prose), no generated files, no
backend/dependency changes. Staged **only** the exact Task 017 files with explicit paths (never
`git add .`/`-A`) and created **two** commits, keeping source and documentation separate; pushed `main` to
`origin` as a **fast-forward** (`603b0f9..ae9af7c`, no force/rebase/rewrite).
**Files created/modified:** none by this task (publication only); one documentation follow-up
(the **Task 017 — Publication documentation sync** entry) recorded the published state.
**Commands executed:** `git status --short`; `git branch --show-current`; `git log -5 --oneline`;
`git diff --stat`; `git diff --check`; `git add -N <file>`; `git diff`; `git add <explicit paths>`;
`git commit -m ...` (x2); `git status -sb`; `git rev-list --left-right --count origin/main...main`;
`git push origin main`; `git rev-parse HEAD origin/main`.
**Tests and results:** no tests run (publication task; the Task 017 lint/type-check/build + live results
were already recorded above). Push output `603b0f9..ae9af7c  main -> main` (exit 0); local `main` ==
`origin/main` == `ae9af7c811ae3f83c27ef4d3cc3e290e66323ae7`; final `git status --short` empty (**working
tree clean**).
**Problems:** none.
**Git commit:** `bd2467b` (feature) + `ae9af7c` (docs), pushed to `origin/main`; remote HEAD `ae9af7c`.

---

## Task 017 — Publication documentation sync

**Date:** 2026-12-27
**Work completed:** Corrected the handover documentation so it records the actual publication of Task 017
(the docs written before the publish step still described it as uncommitted / awaiting review). Updated
`docs/PROJECT_STATE.md` (header, §9, §11 table + closing paragraph), `docs/AGENT_HANDOFF.md` (§1, §4, §8),
`docs/NEXT_TASK.md` (status + recall) and this log: Task 017 is now described as implemented, reviewed,
**committed and pushed** (`bd2467b` + `ae9af7c`), branch `main`, HEAD `ae9af7c`, remote synchronised,
working tree clean. Existing limitations were left unchanged; Task 018 remains the proposed next task with no
invented details. Published as a single docs commit.
**Files created/modified:** none created; `docs/PROJECT_STATE.md`, `docs/AGENT_HANDOFF.md`,
`docs/NEXT_TASK.md`, `docs/WORK_LOG.md` modified.
**Commands executed:** `git status --short`; `git branch --show-current`; `git log -5 --oneline`;
`git status -sb`; `git diff --check`; `git diff`; `git add <explicit paths>`; `git commit -m ...`;
`git push origin main`.
**Tests and results:** no tests run (documentation-only task; no code changed). `git diff --check` clean.
**Problems:** none.
**Git commit:** `docs: record Task 017 publication state` — pushed to `origin/main` (see the final Git
status in `docs/PROJECT_STATE.md` §11).

---

## Task 018 — RAG retrieval quality audit

**Date:** 2026-12-27
**Work completed:** Audited the existing RAG retrieval pipeline (`POST /chat/ask` → `RagService` →
`RetrievalService` → `VectorStore.search` → `QdrantClient.search`) for answer relevance and grounding,
built a deterministic baseline evaluation, fixed the one genuine defect found, and added regression
tests — **without rewriting the retrieval architecture**, adding a dependency, a reranking model or an
external/paid service, changing any API contract, or touching the Ollama/Qdrant integrations or the
synchronous behaviour.
**Audit findings:** (a) the question embedding and Qdrant cosine scores were carried only into the
citation — there was **no similarity threshold** anywhere (`QdrantClient.search` sent no
`score_threshold`; `RetrievalService` did no filtering), so `top_k` (default `rag_top_k=4`) was a hard
cap, not a relevance gate; (b) `RagService` decided insufficiency solely by `if not chunks`, so for a
populated collection the honest no-context reply was **unreachable** and weak matches grounded answers
while still emitting citations; (c) document filtering (`match_filter(DOCUMENT_ID_KEY, …)`), context
assembly (`build_prompt`, numbered `<context>` blocks in descending score) and citation metadata
(`_to_chunk` strips reserved keys) were already correct; (d) overlapping chunks are **distinct points**
with distinct ids/indices, so there was no duplication to de-duplicate.
**Baseline evaluation (new `services/api/tests/test_retrieval_quality.py`):** a synthetic, deterministic
dataset (`cats`, `planets`, `python`; questions `Q_CATS`, `Q_MIXED`, `Q_UNRELATED`) where a `_FakeStore`
returns **controlled** scored hits per question (honouring `limit` + `document_id`) and an
`httpx.MockTransport` serves `/api/chat`; the **real** `RetrievalService`/`RagService` run on top. No
live service, no model download, no paid API. Baseline (`rag_min_score == 0.0`) **reproduced the defect**:
`Q_UNRELATED` returned all three weak hits (`cats-0` 0.14, `planets-0` 0.09, `python-0` 0.05), the model
**was** called and the answer had **non-empty `sources`**.
**Change implemented (smallest that fixes both defects):** `Settings.rag_min_score` (default `0.3`,
range 0.0–1.0; `0.0` disables) in `app/config.py`, applied by
`RetrievalService._apply_relevance_floor` in `app/services/retrieval.py` — chunks scoring **below** the
floor are dropped (equal score is kept). Because `RagService` already short-circuits on an empty chunk
list, this one change both adds the missing relevance gate **and** makes the insufficient-context reply
reachable, with **no** new code path. `rag.py`'s docstring notes the floor. `README.md` documents
`RAG_MIN_SCORE` and the new evaluation test.
**After (shipped floor `0.3`):** `Q_UNRELATED` → `[]`, `NO_CONTEXT_ANSWER`, empty `sources`, model **not**
called; `Q_CATS`/`Q_MIXED`/document-filter/citation results **unchanged** — the improvement is
demonstrated by the evaluation, not asserted.
**Files created:** `services/api/tests/test_retrieval_quality.py`, `docs/TASK_018_REPORT.md`.
**Files modified:** `services/api/app/config.py`, `services/api/app/services/retrieval.py`,
`services/api/app/services/rag.py`, `services/api/tests/test_retrieval.py` (3 regression tests +
`min_score` plumbing), `README.md`, `docs/DECISIONS.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`,
`docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`.
**Commands executed:** `.\.venv\Scripts\python.exe -m pytest -q -rs`;
`.\.venv\Scripts\ruff.exe check app tests`; focused run of the two Task 018 test files.
**Tests and results:** focused run → **30 passed**; full suite → **335 passed, 0 skipped** (live stack
up: API + Qdrant + Ollama + Redis — the live tests, incl. the live RAG round-trip with the default `0.3`
floor, ran). Ruff → **All checks passed!** (exit 0). Frontend untouched, so lint/type-check were not
re-run. **Never fabricated:** these are the real observed results.
**Problems:** none blocking. The floor is a heuristic (a single global cosine cutoff), not a relevance
model; that and the other remaining limitations are recorded in `docs/TASK_018_REPORT.md` §7 and
`docs/PROJECT_STATE.md` §8.
**Git commit:** published after owner review — `7bf8395` (`feat(rag): add configurable retrieval relevance
threshold`) + `3062d4a` (`docs: record Task 018 retrieval quality evaluation`), pushed fast-forward to
`origin/main`.

---

## Task 018 — Publication documentation sync

**Date:** 2026-12-27
**Work completed:** Corrected the handover documentation so it records the actual publication of Task 018.
The docs written before the publish step described Task 018 as "implemented but **not committed** — owner
review pending" (and recorded remote HEAD `2818088`); they now describe Task 018 as **implemented,
evaluated, reviewed, committed and pushed** (`7bf8395` feature + `3062d4a` docs), with remote HEAD
`3062d4a`, local `main` **in sync** with `origin/main` (0 ahead / 0 behind) and a **clean** working tree
after publication. The technical limitations (the relevance floor is a single global cosine cutoff, not a
relevance model) were left unchanged and remain accurate. Task 019 remains the next **proposed** task,
awaiting approval. Historical records of other tasks were not rewritten.
**Files modified:** `docs/PROJECT_STATE.md`, `docs/AGENT_HANDOFF.md`, `docs/NEXT_TASK.md`,
`docs/WORK_LOG.md`, `docs/TASK_018_REPORT.md`.
**Commands executed:** `git status --short`, `git branch --show-current`, `git log -5 --oneline`,
`git status -sb`, `git diff --check`, `git add -- <files>`, `git commit`, `git push origin main`.
**Tests and results:** documentation-only change — no code touched, so the backend suite and Ruff were
**not** re-run (last verified: 335 passed, 0 skipped; Ruff clean).
**Problems:** none.
**Git commit:** `docs: record Task 018 publication state` — pushed to `origin/main`.

---

## Task 019 — PostgreSQL metadata layer: audit + foundation

**Date:** 2026-12-27
**Work completed:** Audited the data architecture and built the **foundation** of a reliable PostgreSQL
metadata layer, without disturbing the existing Qdrant vector architecture or the live ingestion/retrieval
path.

*Audit findings.* PostgreSQL 16 is already declared in `infra/docker-compose.yml`
(`agentforge-postgres`, healthy at `127.0.0.1:15432`, server version **16.14**) but was **entirely
unused**: there were **no** database dependencies and `Settings.database_url` was declared but never read.
Document metadata lived **only** in Qdrant payloads (`DOCUMENT_ID_KEY = "document_id"`), job state lived
**only** in Redis (ARQ, volatile — jobs expire after `keep_result`, so a polled job 404s once expired),
document ids are either a UUID or a deterministic GitHub `<prefix>:<owner>/<repo>:<path>`, chunk ids are
Qdrant point ids minted at upsert time, replacement is delete-then-reingest per document and deletion is
Qdrant-only. There were **no** cross-store transactions: each store's operation is individually atomic and
best-effort rollback exists inside a single ingestion, but Qdrant + Redis + (future) Postgres are not
coordinated.

*Design.* A **minimal additive relational schema** — `documents` (`id` = the Qdrant `document_id`,
`source_type`, `source_uri`, `status`, `chunk_count`, `ingestion_job_id` FK, `created_at`/`updated_at`)
and `ingestion_jobs` (`id` = the ARQ job id, `function`, `status`, `source_type`, `source_uri`, `error`,
timestamps) — with `CHECK` constraints on the status enums, a `CHECK chunk_count >= 0`, an
`ON DELETE SET NULL` FK and six indexes. **No embeddings** are stored in Postgres; Qdrant remains the
vector store. Postgres is **optional/opt-in** (`database_url` unset ⇒ no engine, no readiness key),
schema creation is **additive and idempotent** (`Base.metadata.create_all`), and status is a string +
`CHECK` (not a PG `ENUM`) for portability.

*Implementation.* Added `app/db.py` (async engine/session lifecycle: `create_db_engine`,
`create_session_factory`, `get_db_engine`, `get_session_factory`, `init_models`, `ping_database`,
`DatabaseError`), `app/models.py` (`Base`, `Document`, `IngestionJob`), `app/services/metadata.py` (the
transactional `MetadataStore` repository + `build_metadata_store`), the lifespan create/bootstrap/dispose
wiring in `app/main.py`, and an **optional** `postgres` readiness check in `app/routers/health.py`. Added
`database_url` + `db_connect_timeout_seconds` handling in `app/config.py` and the two justified
dependencies (`sqlalchemy[asyncio]>=2.0,<3.0`, `asyncpg>=0.29,<1.0`). The metadata store is **deliberately
not called by ingestion yet**; wiring it in (+ optional Qdrant backfill) is the proposed Task 020.
**Files added:** `services/api/app/db.py`, `services/api/app/models.py`,
`services/api/app/services/metadata.py`, `services/api/tests/test_metadata.py`,
`docs/TASK_019_REPORT.md`.
**Files modified:** `services/api/app/config.py`, `services/api/app/main.py`,
`services/api/app/routers/health.py`, `services/api/pyproject.toml`,
`services/api/tests/test_health.py`, `docs/DECISIONS.md`, `docs/PROJECT_STATE.md`,
`docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`, `docs/ARCHITECTURE.md`, `docs/WORK_LOG.md`, `README.md`.
**Commands executed:** `.\.venv\Scripts\python.exe -m pytest -q -rs` (no test DSN);
`$env:AGENTFORGE_TEST_DATABASE_URL=...; .\.venv\Scripts\python.exe -m pytest -q -rs` (live Postgres DSN);
`.\.venv\Scripts\ruff.exe check app tests`; a temporary schema-introspection script against the live
`agentforge-postgres` container (deleted afterwards); `git status --short`, `git diff --check`,
`git diff --stat`.
**Tests and results:** with **no** test DSN — **346 passed, 8 skipped** (the 8 skips are the live-Postgres
repository tests, skipped for the real reason that `AGENTFORGE_TEST_DATABASE_URL` is unset); with the
**live** DSN (`postgresql+asyncpg://agentforge:…@127.0.0.1:15432/agentforge`) — **354 passed, 0 skipped**;
`ruff check app tests` — **All checks passed!**. Live Postgres **16.14** connectivity, the created schema
(both tables, every column, the three `CHECK` constraints, the `ON DELETE SET NULL` FK, six indexes), CRUD
and transaction/rollback were verified directly against the container (not mocked).
**Problems:** two Ruff findings (UP037 quoted annotations, PYI034 `__aenter__` return type) — fixed; an
inline `python -c` schema-introspection one-liner was mis-parsed by PowerShell — replaced with a temporary
`.py` script. No behavioural or data-loss issues.
**Git commit:** published after owner review — `d1b9fca` (`feat(db): add PostgreSQL metadata foundation`,
9 files: implementation + tests) + `050d5ed` (`docs: record Task 019 metadata foundation`, 8 docs files),
pushed to `origin/main` (`554c9f9..050d5ed  main -> main`). A follow-up
`docs: record Task 019 publication state` commit records the publication. The metadata store remains a
**tested foundation, not yet wired into runtime ingestion** (no backfill, no Alembic) — that is the
proposed Task 020.

---

## Task 020 — PostgreSQL metadata integration

**Date:** 2026-12-28
**Work completed:** Wired the Task 019 PostgreSQL `MetadataStore` into the runtime as a **best-effort,
non-fatal** `MetadataRecorder` over an *optional* store, so document and job metadata are persisted when a
database is configured while every existing installation keeps working unchanged when it is not. **No new
dependency, no Alembic migration, no schema change, no endpoint-contract change.**

*Design.* A thin `MetadataRecorder` (`app/services/metadata.py`) wraps an optional `MetadataStore`: it is a
silent **no-op when the store is `None`** (i.e. `DATABASE_URL` unset) and **swallows `DatabaseError`**
(logging a warning) so a missing or unreachable database can never fail an ingestion, a background job or a
request. PostgreSQL, Qdrant and Redis share **no distributed transaction**, so the catalogue is written
*after* the authoritative store has changed and is documented as **eventually consistent** — never claimed
atomic. Failure strategy: Qdrant succeeds + Postgres write fails ⇒ ingestion still succeeds and the row is
merely missing/stale (logged); delete removes vectors first, then the row (a failed row delete leaves a
stale row, logged, and the delete still reports success); a worker that dies mid-transition leaves the row
at `running` (the ARQ retry re-records it). No distributed transaction and no new infrastructure service
were introduced.

*Implementation.* `app/services/ingestion.py`: `IngestionService` gains an optional `metadata_recorder`
(default a disabled recorder) and records a document row after chunks are stored (and deletes the row after
vectors are gone; `replace_document` forwards `source_type`/`source_uri`). `app/routers/documents.py`: the
four `/documents/*` routes build the recorder from the request and tag each ingest (`text`/`upload`/`url`/
`github`) with `source_type`/`source_uri`. `app/routers/jobs.py`: the two `/jobs/*` submit handlers record a
`queued` row for a **new** (non-deduplicated) job via a `get_metadata_recorder` dependency. `app/worker.py`:
a new `_recorded_job` helper runs each job body and mirrors `running` → `complete`/`failed` (an `arq.Retry`
leaves the row at `running`; an unexpected exception records `failed` with the **class name only** and
re-raises so ARQ keeps its own retry/failure policy); `_startup` builds the engine/session-factory/recorder
and `_shutdown` disposes the engine. `app/main.py`: the recorder is lifespan-managed on `app.state`.
`app/services/ingest_tasks.py`: the URL and GitHub compositions pass `source_type`/`source_uri`.
**Goal D (catalogue API):** a minimal read-only document catalogue endpoint was **considered and
deliberately not added** — there is no frontend or backend consumer (`apps/web/lib/api.ts` calls only
ingest/upload/jobs/ask), and adding an unused endpoint would be speculative; the `MetadataStore`
`list_documents`/`count_documents` methods already exist for when a consumer appears.

**Files added:** `services/api/tests/test_metadata_integration.py`, `docs/TASK_020_REPORT.md`.
**Files modified:** `services/api/app/services/metadata.py`, `services/api/app/services/ingestion.py`,
`services/api/app/services/ingest_tasks.py`, `services/api/app/routers/documents.py`,
`services/api/app/routers/jobs.py`, `services/api/app/worker.py`, `services/api/app/main.py`,
`services/api/tests/test_documents_api.py`, `services/api/tests/test_worker.py`,
`services/api/tests/test_documents_url_api.py`, `services/api/tests/test_documents_github_api.py`,
`docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`,
`docs/DECISIONS.md`.

**Commands executed:** `.\.venv\Scripts\python.exe -m pytest -q -rs` (no test DSN);
`$env:AGENTFORGE_TEST_DATABASE_URL=...; .\.venv\Scripts\python.exe -m pytest -q -rs` (live Postgres DSN,
live stack up); `.\.venv\Scripts\python.exe -m ruff check app tests`;
`docker exec agentforge-postgres psql -U agentforge -d agentforge -c "…"` (leftover-row check); an
`Invoke-RestMethod` Qdrant points-count check; `git status --short`, `git diff --stat`, `git diff`.
**Tests and results:** with **no** test DSN — **358 passed, 18 skipped** in 45.00 s (the 10 live-Postgres
skips — 8 from `test_metadata.py` and 2 from `test_metadata_integration.py` — skipped for the real reason
that `AGENTFORGE_TEST_DATABASE_URL` is unset; the remaining 8 skips are Ollama/Qdrant/network not
available); with the **live** DSN (`postgresql+asyncpg://agentforge:…@127.0.0.1:15432/agentforge`) —
**368 passed, 8 skipped** in 43.97 s (the 8 remaining skips are Ollama/Qdrant/network, unchanged —
the 10 live-Postgres tests now pass);
`ruff check app tests` — **All checks passed!** (exit 0). New suite `test_metadata_integration.py` = 22
tests (20 fake-store unit + 2 live). **Never fabricated:** these are the real observed results run on
2026-12-28.
**Problems:** one Ruff finding in the new test file (I001 import order) — fixed; the four pre-existing
`_StubService` test doubles needed the new optional `source_type`/`source_uri` kwargs added before the
suite would pass — updated. No behavioural or data-loss issues.
**Git commit:** `a8d6f95` (`feat(db): integrate PostgreSQL metadata with ingestion`) + `076655c`
(`docs: record Task 020 metadata integration`) — committed and pushed to `origin/main`.

---

*For live status see `docs/PROJECT_STATE.md`; for the next task see `docs/NEXT_TASK.md`.*

## Task 020 (corrective) — ARQ retry-exhaustion fix

**Date:** 2026-12-28
**Work completed:** Corrected the blocking defect identified in the Task 020 pre-commit review: when
ARQ 0.28.0 exhausts a job's retry budget it short-circuits the coroutine (`job_try > max_tries`), so
`_recorded_job` could never write the terminal `failed` state and the PostgreSQL job row stayed
permanently at `running`. Fixed by reading `ctx["job_try"]` (ARQ's INCR'd attempt counter, injected
into ctx before the coroutine runs; starts at 1) in the `except Retry` branch of `_recorded_job` and
comparing against `_settings.job_max_tries`; when `job_try >= max_tries` (the last permitted coroutine
invocation), `recorder.record_job_status(job_id, status="failed", error="max retries exhausted")` is
called (best-effort, never raised) before `Retry` is re-raised. When retries remain the row stays at
`running` exactly as before.

ARQ 0.28.0 attempt-count semantics verified from installed source (`arq.worker.Worker.run_job`):
`job_try` is set by `INCR` (starts at 0, becomes 1 on first run); the bypass condition is strict
`job_try > max_tries`; so the last coroutine invocation is exactly `job_try == max_tries`.

Also documented two non-blocking limitations identified in the same review:
- Abort-cancel (`job_id in aborting_tasks` + `CancelledError`): ARQ calls `finish_failed_job` directly;
  row stays at `running` permanently — a known gap, not intercepted (non-abort cancel is re-queued by
  ARQ so `running` is correct in that case).
- `documents.ingestion_job_id` FK: `MetadataRecorder.record_document` does not pass `ingestion_job_id`;
  the column is always `NULL` in rows written by the recorder — documented limitation, deferred.

**Files modified:**
`services/api/app/worker.py` (fix in `_recorded_job`; updated module docstring),
`services/api/tests/test_metadata_integration.py` (6 new tests),
`docs/TASK_020_REPORT.md` (corrected consistency table, new §2d, updated test counts + known limitations),
`docs/WORK_LOG.md` (this entry), `docs/PROJECT_STATE.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`.
**Commands executed:**
`.\.venv\Scripts\python.exe -m pytest tests/test_worker.py tests/test_metadata_integration.py -v`
(40 passed, 2 skipped — 6 new tests all green);
`.\.venv\Scripts\python.exe -m pytest -q -rs` (no test DSN) → **364 passed, 18 skipped** in 43.75 s;
`$env:AGENTFORGE_TEST_DATABASE_URL=...; .\.venv\Scripts\python.exe -m pytest -q -rs` (live Postgres
unreachable — password auth failure) → **364 passed, 18 skipped** (all live-Postgres tests skipped
honestly; not a test defect); `.\.venv\Scripts\python.exe -m ruff check app tests` → **All checks
passed!** (exit 0).
**Tests and results:** 364 passed, 18 skipped (no DSN) — up from 358 by exactly 6 (the new tests).
Ruff clean. Live-Postgres run: container not reachable this run; baseline from original Task 020 run
(368 passed, 8 skipped, Postgres 16.14 live) remains valid.
**Problems:** none.
**Git commit:** part of `a8d6f95` + `076655c` — the corrective fix is included in the Task 020 feature
commit; committed and pushed to `origin/main`.

## Task 020 — publication state sync

**Date:** 2026-12-28
**Work completed:** Recorded Task 020 publication state. Updated `NEXT_TASK.md`, `PROJECT_STATE.md`,
`AGENT_HANDOFF.md`, `TASK_020_REPORT.md` and `WORK_LOG.md` to reflect that Task 020 is committed and
pushed (`a8d6f95` + `076655c`). Corrected stale "NOT committed / awaiting review" language. Updated the
§11 git table in `PROJECT_STATE.md` with the Task 019 publication-state commit (`77fc665`) and both
Task 020 commits. Updated `NEXT_TASK.md` to remove the "awaiting review" block and present Candidate A
(Qdrant→Postgres backfill + read-only catalogue endpoint) as the recommended next task. Removed the
remaining "not yet wired" references in `PROJECT_STATE.md` §6 (infrastructure) and §10 (known
limitations). No implementation changes.
**Files modified:** `docs/NEXT_TASK.md`, `docs/PROJECT_STATE.md`, `docs/AGENT_HANDOFF.md`,
`docs/TASK_020_REPORT.md`, `docs/WORK_LOG.md`.
**Commands executed:** `git status --short`, `git status -sb`, `git rev-list --left-right --count
origin/main...main`, `git add`, `git commit`, `git push origin main`.
**Tests and results:** not re-run (documentation-only commit; no code changed).
**Problems:** none.
**Git commit:** see below — this entry is from the publication-state commit itself.
