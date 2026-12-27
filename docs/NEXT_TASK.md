# Next Task — Task 012: URL ingestion source (with SSRF guard)

**Status:** Proposed · **awaiting owner approval.** There is no other approved task at this time.
Task 011 (file-upload ingestion source, incl. the upload size-limit hardening) is complete, **verified
live** (111 passed, 0 skipped) and **not committed** (workspace holds the Task 011 change set). Task 010
(retrieval + RAG + `POST /chat/ask`) is complete, verified live, and **pushed** (`03ad032` feature +
`7f44cab` docs). Task 009 (text chunking & document ingestion) is complete, verified live, and **pushed**
(`3d9ffb7` + `e271845`).

---

## 1. Objective

Add the second real ingestion *source*: fetch a single documentation **URL**, validate it against an
SSRF guard, extract its readable text and feed it through the existing `IngestionService` (chunk → embed →
store). This turns AgentForge's "paste text" and "upload a file" inputs into "point it at a documentation
page", without yet building a multi-page crawler or a GitHub fetcher.

## 2. Background

- Task 009 added `app/services/ingestion.py` (`IngestionService`) and `/documents/*`; Task 011 added
  `POST /documents/upload` (validated multipart text-like files). Ingestion is proven end to end for text
  and for uploads.
- `docs/ROADMAP.md` Phase 2 lists **documentation URL** ingestion alongside GitHub and file upload;
  `AGENTS.md` §7 requires an **SSRF guard before fetch** and treats fetched content as untrusted data.
- The ingestion *service* must stay the single funnel so a future ARQ/Redis job queue can wrap all sources
  uniformly.

## 3. Exact scope

1. Add `POST /documents/fetch` accepting a single `url` (plus optional `document_id`, optional metadata)
   and delegate the extracted text to the existing `IngestionService.ingest()`.
2. Enforce an **SSRF guard** *before* any network call: allow only `http`/`https`; resolve the host and
   reject private/loopback/link-local/reserved IP ranges (IPv4 + IPv6), reject non-default ports unless
   explicitly allowed, and reject a redirect chain that leaves the guard's policy. Fail closed.
3. Enforce fetch limits in `Settings` (e.g. `FETCH_MAX_BYTES`, `FETCH_TIMEOUT_SECONDS`,
   `FETCH_ALLOWED_SCHEMES`) and reject oversize/redirected/unsupported responses with a clear 4xx.
4. Extract readable text from a limited set of content types (e.g. `text/plain`, `text/markdown`,
   `text/html` → strip tags to text). No JavaScript execution, no headless browser, no PDF parsing.
5. Tests:
   - Unit tests for the SSRF guard and HTML→text extraction (no live network; use `httpx.MockTransport`).
   - API tests for accepted/fetched and rejected (bad scheme, private host, oversize, non-text) cases.
   - One live integration test (skips unless network + Qdrant + Ollama + embed model are present) that
     fetches a small page, searches it back and deletes the document. A network-dependent live test may
     skip for the honest "no network egress" reason.

## 4. Files likely to be modified

- `services/api/app/routers/documents.py` — add the fetch route (or a small `fetch.py` router).
- `services/api/app/services/` — a thin SSRF-guard + fetch/extraction helper.
- `services/api/app/config.py` — fetch policy settings.
- `services/api/tests/` — new unit + API + live tests.
- `README.md`, `docs/ARCHITECTURE.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`,
  `docs/AGENT_HANDOFF.md`, and a `docs/TASK_012_REPORT.md` if the owner asks for one.

## 5. Acceptance criteria

- A small documentation page URL is fetched, ingested, searchable via `/vector/search` and deletable by
  document id.
- URLs with a disallowed scheme, a private/loopback/reserved host, an oversize body or a non-text content
  type are rejected with a clear 4xx and leave **no** partial document in Qdrant.
- `pytest -q` green; `ruff check app tests` clean; **no new dependency** without separate approval.
- No GitHub API fetcher, no multi-page crawler, no PDF/DOCX parsing, no ARQ/Redis jobs, no Postgres schema,
  no changes to the existing RAG pipeline.

## 6. Testing requirements

- Unit tests must not require live network or live Qdrant/Ollama.
- The live test may skip only when a service/dependency is genuinely absent (network, Qdrant, Ollama).
- Record actual observed output; never fabricate results.

## 7. Explicit non-goals

- No GitHub repository fetcher (a separate task; it needs auth/rate-limit handling).
- No multi-page crawl / sitemap / recursive fetch — a single URL per request only.
- No PDF/DOCX/Office parsing or any new parsing dependency without explicit approval.
- No ARQ/Redis job queue, no Postgres tables.
- No LangChain/LangGraph.
- No changes to the RAG pipeline or `/chat/ask`; fetched documents flow through the existing
  ingestion → retrieval → answer path unchanged.
- Do not use `qwen3:14b`; do not add paid services.

## 8. Dependencies & blockers

- **Blocked on:** owner approval of this task.
- Builds on Task 009 (ingestion) and Task 011 (upload source). Requires the running Qdrant container, the
  installed `nomic-embed-text` model (live test) and outbound network for the live fetch test.
- **Alternative next tasks** if the owner prefers a different order: (a) a **GitHub repository** fetcher,
  (b) wiring the Qdrant readiness probe into `/health/ready`, or (c) the **ARQ/Redis job queue** so
  ingestion becomes asynchronous. Each is a separate, approvable task.
