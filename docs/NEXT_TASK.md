# Next Task — Task 013: GitHub repository ingestion source

**Status:** Proposed · **awaiting owner approval.** There is no other approved task at this time.
Task 012 (URL ingestion source with an SSRF guard, incl. the DNS-rebinding connection-pinning fix) is
complete, **verified live** (186 passed, 0 skipped) and **not committed** (the workspace holds the Task 012
change set). Task 011 (file upload) is complete,
verified live and **published** (`e8da3b0` + `c9fe25d`). Task 010 (retrieval + RAG + `POST /chat/ask`) is
complete, verified live and **pushed** (`03ad032` + `7f44cab`).

---

## 1. Objective

Add the third real ingestion *source*: ingest a **GitHub repository** (or a subpath of one) — fetch its
source files, filter to a sensible text/code subset, and feed each through the existing `IngestionService`
(chunk → embed → store) with per-file provenance metadata (repo, path, ref/commit) so citations can point
back to the source. This is the last of the three Phase 2 sources named in `docs/ROADMAP.md`
(GitHub / documentation URL / file upload); the URL and file sources already exist (Tasks 012, 011).

## 2. Background

- Ingestion is proven end to end for raw text (Task 009), uploads (Task 011) and URLs (Task 012), all
  funnelling through `IngestionService.ingest()` so a future ARQ/Redis job queue can wrap every source
  uniformly.
- `docs/ROADMAP.md` Phase 2 lists **GitHub repository** ingestion alongside documentation URLs and file
  upload. `AGENTS.md` §7 treats fetched content as untrusted data and requires external input validation.
- GitHub's REST API has auth/rate-limit behaviour that differs from the URL fetcher; this task must decide
  how to handle that safely (no secrets committed; optional token from settings only).

## 3. Exact scope

1. Add a repository-ingestion endpoint (e.g. `POST /documents/repo`) accepting a repository reference
   (`owner/name`, optional `ref`/branch, optional subpath) plus optional `document_id`/metadata, and map
   each fetched file to a `document_id` per file (or a deterministic scheme) before delegating to the
   existing `IngestionService.ingest()`.
2. Fetch only over the GitHub REST API (or `codeload` tarball) using the **existing shared `httpx`
   client**; support an optional token via `Settings` (never hardcoded, never logged). Respect rate limits
   and fail closed with a clear 4xx/5xx on refusal.
3. Apply the same **SSRF posture** as Task 012 for any raw host it contacts (reuse
   `app/services/url_fetch.py` where possible) — never fetch an arbitrary user host.
4. Filter files: include a configurable text/code allowlist (by extension and/or size), skip binaries,
   vendored dirs, lockfiles and the `.git` history; cap total files and per-file bytes in `Settings`.
5. Tests: unit tests for ref parsing, file filtering and provenance metadata (mock transport — no live
   GitHub), API tests for accepted/rejected cases, and one live integration test that **skips** unless
   network + Qdrant + Ollama + embed model are present.
6. Consider (only if in scope): wiring the Qdrant readiness probe into `/health/ready`.

## 4. Files likely to be modified

- `services/api/app/routers/documents.py` — add the repo route (or a small `repositories.py` router).
- `services/api/app/services/` — a thin GitHub fetch/filter helper (reusing `url_fetch` for the SSRF guard).
- `services/api/app/config.py` — repo-fetch policy settings (token, file/size caps, allow/deny lists).
- `services/api/tests/` — new unit + API + live tests.
- `README.md`, `docs/ARCHITECTURE.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`,
  `docs/AGENT_HANDOFF.md`, `docs/DECISIONS.md`, and a `docs/TASK_013_REPORT.md` if the owner asks for one.

## 5. Acceptance criteria

- A small public repository is fetched, filtered and ingested; a file is searchable via `/vector/search`
  with repo/path provenance and deletable by document id.
- The GitHub API is never contacted for a non-GitHub host; rate-limit/refusal is surfaced as a clear error.
- `pytest -q` green; `ruff check app tests` clean; **no new dependency** without separate approval.
- No multi-page crawl beyond the selected repo, no ARQ/Redis jobs, no Postgres schema, no changes to the
  existing RAG pipeline or `/chat/ask`.

## 6. Testing requirements

- Unit tests must not require live network or live GitHub/Qdrant/Ollama.
- The live test may skip only when a service/dependency is genuinely absent (network, Qdrant, Ollama).
- Record actual observed output; never fabricate results.

## 7. Explicit non-goals

- No LangChain/LangGraph.
- No ARQ/Redis job queue, no Postgres tables (a separate task).
- No PDF/DOCX/Office parsing or any new parsing dependency without explicit approval.
- No changes to the RAG pipeline or `/chat/ask`; ingested files flow through the existing
  ingestion → retrieval → answer path unchanged.
- Do not use `qwen3:14b`; do not add paid services or paid APIs.

## 8. Dependencies & blockers

- **Blocked on:** owner approval of this task.
- Builds on Task 009 (ingestion), Task 011 (upload) and Task 012 (URL + SSRF guard). Requires outbound
  network (live test) plus the running Qdrant container and the installed `nomic-embed-text` model.
- **Alternative next tasks** if the owner prefers a different order: (a) wire the Qdrant readiness probe
  into `/health/ready` (small, high-value), (b) the **ARQ/Redis job queue** so ingestion becomes
  asynchronous, or (c) hybrid/keyword retrieval + reranking. Each is a separate, approvable task.
