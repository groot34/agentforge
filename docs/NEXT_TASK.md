# Next Task — Task 011: File-upload ingestion source

**Status:** Proposed · **awaiting owner approval.** There is no other approved task at this time.
Task 010 (retrieval + RAG + `POST /chat/ask`) is complete, **verified live** (86 passed, 0 skipped) and
**committed** as `03ad032` (**not pushed**); commit-hash doc updates remain uncommitted. Task 009 (text
chunking & document ingestion) is complete, verified live, and **pushed** (`3d9ffb7` feature + `e271845`
docs).

---

## 1. Objective

Give the Task 009 ingestion pipeline a first real *source*: accept an uploaded text/Markdown file,
validate it, extract its text and feed it through the existing `IngestionService` (chunk → embed →
store). This turns "a caller pastes text" into "a user uploads a document", without adding an external
network fetcher yet.

## 2. Background

- Task 009 added `app/services/chunking.py`, `app/services/ingestion.py` and the `/documents/*` router
  (`POST /documents/ingest`, `DELETE /documents/{document_id}`). Ingestion is proven end to end but only
  for text submitted directly in the request body.
- `docs/ROADMAP.md` Phase 2 lists **file upload** (with size + MIME validation) alongside GitHub and URL
  fetchers; `AGENTS.md` §7 requires upload size + MIME allowlist validation.
- Validated uploads are also the natural input for the still-planned background job queue, so keeping the
  ingestion *service* the single funnel matters.

## 3. Exact scope

1. Add `POST /documents/upload` (multipart/form-data) accepting one file, an optional `document_id` and
   optional metadata; extract UTF-8 text and delegate to the existing `IngestionService.ingest()`.
2. Enforce an upload policy in `Settings` (e.g. `UPLOAD_MAX_BYTES`, `UPLOAD_ALLOWED_MIME`) and reject
   oversize or disallowed content types with a clear 4xx — **fail closed**.
3. Validate/decode text safely (reject undecodable bytes); do not execute, render or fetch anything.
4. Only *text-like* formats for now (e.g. `text/plain`, `text/markdown`, `text/csv`) — no PDF/DOCX
   parsing yet (that needs a new dependency and separate approval).
5. Tests:
   - Unit tests for the upload policy + text extraction (no live services; use `httpx.MockTransport` for
     the service path).
   - API tests for accepted/rejected uploads (size, MIME, empty, undecodable).
   - One live integration test (skips unless Qdrant + Ollama + embed model present) that uploads a small
     file, searches it back and deletes the document.

## 4. Files likely to be modified

- `services/api/app/routers/documents.py` — add the upload route (or a small `uploads.py` router).
- `services/api/app/services/` — a thin text-extraction/validation helper.
- `services/api/app/config.py` — upload policy settings.
- `services/api/tests/` — new unit + API + live tests.
- `README.md`, `docs/ARCHITECTURE.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`,
  `docs/AGENT_HANDOFF.md`, and a `docs/TASK_011_REPORT.md` if the owner asks for one.

## 5. Acceptance criteria

- A small `.txt`/`.md` upload is ingested, searchable via `/vector/search` and deletable by document id.
- Oversize / disallowed-MIME / undecodable / empty uploads are rejected with a clear 4xx and leave **no**
  partial document in Qdrant.
- `pytest -q` green; `ruff check app tests` clean; **no new dependency** without separate approval.
- No GitHub API / URL crawler, no PDF/DOCX parsing, no ARQ/Redis jobs, no Postgres schema, no changes to
  the existing RAG pipeline.

## 6. Testing requirements

- Unit tests must not require live Qdrant/Ollama.
- The live test may skip only when a service is genuinely absent.
- Record actual observed output; never fabricate results.

## 7. Explicit non-goals

- No GitHub API / URL-crawler fetchers (later Phase 2 tasks; the URL fetcher needs an SSRF guard first).
- No PDF/DOCX/Office parsing or any new parsing dependency without explicit approval.
- No ARQ/Redis job queue, no Postgres tables.
- No LangChain/LangGraph.
- No changes to the RAG pipeline or `/chat/ask` (built in Task 010); uploaded documents flow through the
  existing ingestion → retrieval → answer path unchanged.
- Do not use `qwen3:14b`; do not add paid services.

## 8. Dependencies & blockers

- **Blocked on:** owner approval of this task.
- Builds on Task 009 (ingestion service). Requires the running Qdrant container and the installed
  `nomic-embed-text` model for the live test.
- **Alternative next tasks** if the owner prefers a different order: (a) an **URL fetcher** with an SSRF
  guard, (b) a **GitHub repository** fetcher, or (c) wiring a Qdrant readiness probe into
  `/health/ready`. Each is a separate, approvable task.
