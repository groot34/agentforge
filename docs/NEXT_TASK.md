# Next Task — Task 017: Search / Ask UI surface (proposed)

**Status:** Proposed · **awaiting owner approval.** There is no other approved task at this time.

**Task 016** (frontend ingestion + job-status UI: a typed API client `apps/web/lib/api.ts`, a 2 s
job-polling hook `apps/web/lib/use-job-poll.ts`, an ingestion form and a job-status panel composed into
`apps/web/app/page.tsx`) is **implemented, checked** (`npm run lint` + `npx tsc --noEmit` clean,
`npm run build` succeeded) and **verified live** (a final reliability review exercised all four sources and
the job polling end to end against the real API on `127.0.0.1:8001`; contracts matched, no frontend defect
found), but is **uncommitted** — owner review pending. Task 016 deliberately left out its *optional* item
(the search/ask surface) to stay focused; that is what this task proposes.

Task 015 (asynchronous ingestion via an ARQ/Redis job queue) is complete, reviewed and **verified live**
(323 passed, 0 skipped + a real end-to-end job) and **published** (`17e985a` feature + `3036cdf` docs).
Task 014 (Qdrant readiness integrated into `/health/ready`) is likewise complete, verified live
(289 passed, 0 skipped) and **published** (`d563635` + `13a7709`).

---

## 1. Objective

Complete the frontend product loop: the Task 016 UI can **add** knowledge but cannot yet **use** it.
Add a minimal **Ask** surface that posts a question to the existing `POST /chat/ask` and renders the
grounded answer plus its cited sources — so the RAG loop built in Task 010 becomes usable from the UI,
not just from `curl`.

The existing frontend is a landing page (with a Task 016 ingestion section); this task **extends** it,
it does not rewrite it.

## 2. Background

- `POST /chat/ask` already exists (Task 010): a validated request returns a grounded `answer` plus
  `sources` (retrieved chunks: document id, chunk index, score, point id, metadata). No backend change is
  required for the happy path.
- The Task 016 API client (`apps/web/lib/api.ts`) already owns the base URL, error normalisation and
  timeout handling; the new call should **reuse** it, not duplicate it.
- `AGENTS.md` §9: no frontend dependency without justification; prefer plain Tailwind; no paid services.

## 3. Exact scope (proposed)

1. An **Ask form**: a question input that calls `POST /chat/ask` (via `lib/api.ts`), with a loading state,
   client-side validation (non-empty, optional `document_id` filter) and inline error/success feedback.
2. A **results** view: render the grounded answer as text and list the cited sources (document id,
   chunk index, score) so the answer is auditable; show the fixed no-context case honestly.
3. Reuse the Task 016 patterns: shared error display, no duplicated fetch logic, and `AbortController`
   cancellation on unmount / resubmit.
4. Keep TypeScript strict; keep the dependency surface minimal.

**Explicitly out of scope:** streaming answers, chat history / multi-turn, reranking or hybrid retrieval,
a source catalogue/database, authentication, and any new backend endpoint or model.

## 4. Files likely to be modified / created

- `apps/web/lib/api.ts` — add `ask(question, documentId?, signal?)` typing the `/chat/ask` response.
- `apps/web/components/` — a new `ask-form.tsx` (and a small results/answer component if warranted).
- `apps/web/app/page.tsx` — compose the new section.
- `README.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`
  and a `docs/TASK_017_REPORT.md` if the owner asks for one.

## 5. Acceptance criteria (proposed)

- A user can type a question and see the grounded answer plus its cited sources (or the honest no-context
  response). Errors and validation failures are shown clearly, not swallowed.
- `npm run lint` and `npx tsc --noEmit` are clean in `apps/web`; the backend `pytest` + `ruff` stay green
  (no backend behaviour change).
- No new dependency without justification; no paid service; no secret in the client.

## 6. Testing requirements

- Frontend: `npm run lint` + `npx tsc --noEmit` must pass. Add component/unit tests only if the existing
  frontend has a test setup; do not introduce a test framework silently (that is a new dependency and
  needs approval).
- Manual verification against the running backend (API + Qdrant + Ollama, with at least one document
  ingested) is expected; record the **real** observed output. Never fabricate results.

## 7. Dependencies & blockers

- **Blocked on:** owner approval. Also recommends the owner first **commit / review Task 016** so the
  working tree is clean again before Task 017 starts.
- A live Ask check requires the running stack (API, Qdrant, Ollama) and an already-ingested document; the
  build and type checks need no services.

## 8. Alternatives (if the owner prefers a different order)

- **(a) Postgres metadata layer** — persist a source / document / job catalogue in PostgreSQL (the client
  still does not exist) so job history and sources survive a Redis flush; a larger, backend-heavy task.
- **(b) Hybrid / keyword retrieval + reranking** — improve RAG answer quality for the existing
  `/chat/ask` loop; no new infrastructure, backend-only.
- **(c) Async ingestion for text + upload** — extend the Task 015 job queue to the remaining two sources
  (currently synchronous); backend-only, but expands what the Task 016 UI must poll.
