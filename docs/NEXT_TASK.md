# Next Task — Task 016: Frontend ingestion + job-status UI

**Status:** Proposed · **awaiting owner approval.** There is no other approved task at this time.
Task 015 (asynchronous ingestion via an ARQ/Redis job queue) is complete and **verified live**
(319 passed, 0 skipped + a real end-to-end job) but **not committed** — the workspace holds the Task 015
change set. Task 014 (Qdrant readiness integrated into `/health/ready`) is likewise
complete, verified live (289 passed, 0 skipped) and **published** (`d563635` + `13a7709`). Task 013 (GitHub repository
ingestion source) is complete, verified live (282 passed, 0 skipped) and **published** (`ab5b8b8` +
`92cfd74`).

Publishing Task 015 (feature + docs commits) is also still pending owner approval.

---

## 1. Objective

Give the platform a **first real product surface**: a minimal Next.js UI that can submit the three
ingestion sources (URL, GitHub repository, file upload), poll an asynchronous job's status, and show the
indexed sources — so the backend built in Tasks 008–015 becomes usable without `curl`. This is the
"minimal Next.js UI" milestone named in Phase 3 of `docs/ROADMAP.md` and the first user-facing step after
the async job queue landed.

The existing frontend is a single landing page with a `/health` status indicator; this task extends it, it
does not rewrite it.

## 2. Background

- The frontend is `apps/web` — Next.js 16.5.1 (App Router), TypeScript, Tailwind v4, with one
  `components/backend-status.tsx` polling `/health` (see `README.md`, `docs/PROJECT_STATE.md`).
- The backend already exposes everything needed: the synchronous sources (`POST /documents/url`,
  `POST /documents/github`, `POST /documents/upload`), the **async** jobs (`POST /jobs/ingest/url`,
  `POST /jobs/ingest/github`, `GET /jobs/{job_id}`), the vector API (`POST /vector/search`) and chat
  (`POST /chat/ask`).
- No new backend dependency or endpoint is strictly required; this task is frontend-first. If a small
  read-only backend endpoint is genuinely needed (e.g. listing a document's chunks), it must reuse the
  existing services and be proposed explicitly before implementation.
- `AGENTS.md` §9: do not add frontend dependencies without justification; prefer plain Tailwind before extra
  libraries, and no paid services.

## 3. Exact scope (proposed)

1. An **ingestion form** supporting URL, GitHub repository (URL + optional ref) and file upload, calling the
   appropriate backend endpoint and surfacing validation errors (400/413/415/422/502/503) clearly.
2. A **job-status** panel: for the queued URL/GitHub submissions, poll `GET /jobs/{job_id}` until
   `complete`/`failed` and show the result summary or the safe error; explain the states
   (`queued`/`running`/`complete`/`failed`).
3. A minimal **search/ask** surface (optional within scope): submit a question to `POST /chat/ask` and show
   the grounded answer plus its cited sources, reusing the existing endpoint.
4. Keep TypeScript strict; keep the dependency surface minimal (no component library unless justified).

**Explicitly out of scope:** authentication, streaming answers, a source-catalogue/database layer,
crawling, new backend ingestion sources, new models.

## 4. Files likely to be modified / created

- `apps/web/app/page.tsx` — compose the new sections.
- `apps/web/components/` — new ingestion form / job-status / ask components (plain Tailwind).
- `apps/web/lib/` — a small typed API client for the backend calls (if one does not already exist).
- `apps/web/.env.local` usage of `NEXT_PUBLIC_API_URL` (documented; gitignored).
- `README.md`, `docs/ARCHITECTURE.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`,
  `docs/AGENT_HANDOFF.md` and a `docs/TASK_016_REPORT.md` if the owner asks for one.

## 5. Acceptance criteria (proposed)

- A user can submit a URL / GitHub repo / file from the UI and see it ingested (or the job queued and its
  status polled to completion).
- Validation and failure responses are shown clearly, not swallowed.
- `npm run lint` and `npx tsc --noEmit` are clean in `apps/web`; the backend `pytest` + `ruff` stay green
  (no backend behaviour change).
- No new dependency without justification; no paid service; no secret in the client.

## 6. Testing requirements

- Frontend: `npm run lint` + `npx tsc --noEmit` must pass. Add component/unit tests only if the existing
  frontend has a test setup; do not introduce a test framework silently (that would be a new dependency and
  needs approval).
- Manual verification against the running backend (API + worker + Redis + Qdrant + Ollama) is expected; if a
  live run is performed, record the **real** observed output. Never fabricate results.

## 7. Dependencies & blockers

- **Blocked on:** owner approval. Also decides whether Tasks 014/015 are published first.
- Requires the running stack (API, ARQ worker, Redis, Qdrant, Ollama) for a live manual check; the build
  and type checks need no services.

## 8. Alternatives (if the owner prefers a different order)

- **(b) Postgres metadata layer** — persist a source/document/job catalogue in PostgreSQL (the client still
  does not exist); replaces Redis-only job status with durable history. A larger, backend-heavy task.
- **(c) Hybrid/keyword retrieval + reranking** — improve RAG answer quality for the existing `/chat/ask`
  loop; no new infrastructure, backend-only.

Publishing the outstanding Task 014 + Task 015 commits is also a separate, approvable step.
