# Task 011 Report — File-upload ingestion source

**Date:** 2026-12-27 · **Status:** Implemented, verified live, **secured (size-limit hardening)**, **not
committed** (workspace holds the Task 011 change set).
**Depends on:** Task 009 (chunking + document ingestion). **One new dependency:** `python-multipart`
(owner-approved; recorded in `docs/DECISIONS.md`).
**Revision (2026-12-27):** a focused security review found that the size limit was enforced *after* the
whole upload was read into memory; the route now reads in bounded chunks (`read_bounded`) — see §11.

---

## 1. Objective

Give the Task 009 ingestion pipeline a first real *source*: accept an uploaded text/Markdown file, validate
it against a fail-closed size + MIME policy, decode its UTF-8 text and feed it through the existing
`IngestionService` (chunk → embed → store). This turns "a caller pastes text" into "a user uploads a
document", without adding a GitHub/URL fetcher.

## 2. What was built

Reused, not duplicated: `IngestionService`, `VectorStore`, the Qdrant client and the Ollama services. New
pieces are one validation module, one upload route and its tests.

| File | Kind | Purpose |
|---|---|---|
| `services/api/app/services/uploads.py` | new | `read_bounded()` (bounded chunked read → 413) + `extract_text()` (MIME policy + UTF-8 decode); typed `UploadError`. HTTP-agnostic. |
| `services/api/app/routers/documents.py` | modified | `POST /documents/upload` (multipart) reads via `read_bounded` + `_build_metadata()` helper. |
| `services/api/app/config.py` | modified | `upload_max_bytes` (default 2 000 000, `gt=0`), `upload_allowed_mime`, `upload_allowed_mime_list`, validator. |
| `services/api/app/main.py` | modified | Registers the `UploadError` → JSON 4xx exception handler. |
| `services/api/pyproject.toml` | modified | Adds `python-multipart>=0.0.9,<1.0`. |
| `.env.example`, `services/api/.env.example` | modified | Document `UPLOAD_MAX_BYTES` / `UPLOAD_ALLOWED_MIME`. |
| `services/api/tests/test_uploads.py` | new | 14 unit tests (incl. 5 for `read_bounded`; no live services). |
| `services/api/tests/test_documents_api.py` | modified | +10 upload API tests (stub service). |
| `services/api/tests/test_upload_live.py` | new | 1 live round-trip (skips unless the stack is up). |
| `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md` | modified | Documentation sync. |

## 3. Architecture

```
POST /documents/upload   (multipart/form-data: file, document_id?, metadata?)
  → app/routers/documents.py::upload_document   (parse metadata form field)
    → app/services/uploads.py::read_bounded()    (read in chunks; > limit → 413, no full buffering)
    → app/services/uploads.py::extract_text()    (size re-check → MIME allowlist → UTF-8 decode)
      → IngestionService.ingest()               (chunk → embed → store; existing, unchanged)
        → VectorStore → QdrantClient / Ollama
```

- **Reading is bounded.** `read_bounded()` pulls the upload in `UPLOAD_CHUNK_SIZE` (64 KiB) chunks and
  raises 413 as soon as the running total exceeds `UPLOAD_MAX_BYTES`, so a very large upload is never fully
  buffered in memory.
- **Validation is a separate, HTTP-agnostic module.** `UploadError` carries the HTTP status (413/415/422)
  so `uploads.py` imports no FastAPI (it types the reader with a `Protocol`); a single app-level handler
  maps it to JSON.
- **Fail closed, before any embedding.** Size (bounded read + re-check), then MIME allowlist, then UTF-8
  decode, then a non-empty check — all *before* the first `IngestionService.ingest()` call, so a rejected
  upload writes **nothing** to Qdrant.
- **The ingestion funnel stays single.** The route delegates to the same `IngestionService` used by
  `POST /documents/ingest`, so a future ARQ/Redis queue can wrap all sources uniformly.
- **File provenance is preserved.** The uploaded `filename` is merged into the chunk metadata (caller JSON
  metadata is merged first, then `filename`).

## 4. API contract — `POST /documents/upload`

Request: `multipart/form-data`.

| Field | Required | Notes |
|---|---|---|
| `file` | yes | The uploaded bytes. `Content-Type` is checked against the allowlist. |
| `document_id` | no | Optional id (a UUID is generated when omitted). |
| `metadata` | no | A JSON **object** string; merged into every chunk's payload (invalid/non-object → 422). |

Response `201` (same shape as `/documents/ingest`):

```json
{ "document_id": "upload-manual-1", "chunks": 1, "point_ids": ["…"] }
```

Status codes:

| Code | When |
|---|---|
| `201` | File validated, decoded and ingested. |
| `413` | Body larger than `UPLOAD_MAX_BYTES` (default 2 000 000); raised mid-read by `read_bounded`, so the whole body is never buffered. |
| `415` | Missing or disallowed `Content-Type` (allowlist: `text/plain,text/markdown,text/csv`). |
| `422` | Empty body, undecodable bytes, or invalid/non-object `metadata` JSON. |
| `503` | `OllamaError`/`QdrantError` from the ingestion backend (app-level handler). |

Example:

```powershell
curl.exe -X POST http://127.0.0.1:8000/documents/upload `
  -F "file=@notes.md;type=text/markdown" `
  -F "document_id=upload-1" `
  -F "metadata={\"source\":\"manual\"}"
```

## 5. Implementation decisions

1. **`python-multipart` added** as the only new dependency — FastAPI/Starlette cannot parse
   `multipart/form-data` without it; owner-approved and recorded in `docs/DECISIONS.md`.
2. **Fail-closed policy in `Settings`** (`UPLOAD_MAX_BYTES`, `UPLOAD_ALLOWED_MIME`) with a validator that
   rejects an empty allowlist.
3. **HTTP-agnostic validation module** carrying the status on `UploadError`, keeping the HTTP concern in the
   route/handler layer (consistent with the Task 008/009/010 boundaries).
4. **Text-like formats only** — no PDF/DOCX/Office parser (that needs a separate, approval-gated
   dependency); binary types are rejected 415.
5. **Reuse, not rewrite** — the route delegates to the existing `IngestionService`; the RAG pipeline and
   `/chat/ask` are untouched.

## 6. Tests and real results

Command: `.\.venv\Scripts\python.exe -m pytest -q -rs` (in `services/api`, live stack up).

```
111 passed in 62.07s
```

- **111 passed, 0 skipped** (was 104 before the size-limit hardening; 86 after Task 010). All live tests
  ran: the 3 live Ollama tests, the live Qdrant round-trip, the live document-ingestion round-trip, the
  live RAG round-trip and the live upload round-trip.
- New tests (25 total across the task): `test_uploads.py` 14 (unit — 9 validation + 5 `read_bounded`),
  `test_documents_api.py` +10 (upload section), `test_upload_live.py` 1 (live).
- `.\.venv\Scripts\python.exe -m ruff check app tests` → **All checks passed!**
- Frontend `npm run lint` / `npx tsc --noEmit` untouched (backend-only change).

What the unit tests assert: MIME normalisation (parameters stripped, lowercased, missing → `""`);
`extract_text` accepting valid UTF-8 and each configured type; fail-closed rejection with the right status
(oversize 413, disallowed/missing MIME 415, empty/undecodable 422); `read_bounded` returning a body exactly
at the limit, rejecting one byte over (413), handling an empty body, and — crucially — abandoning a
1 MB oversized stream after ≤ limit + one chunk (i.e. it never buffers the whole body); and the
`/documents/upload` API status codes (201 + ingestion, a file exactly at the limit accepted, 413 with **no**
ingestion, JSON metadata merged with the filename, 422 on invalid/non-object metadata, 415/422 rejections,
503 on backend failure).

## 7. Live verification (real HTTP on `127.0.0.1:8010`)

Port 8000 was occupied by an unrelated local container, so the API was bound to `8010` (default-port
deviation only). Sequence:

1. `POST /documents/upload` (a Markdown file, `type=text/markdown`) → **201**
   `{'document_id': 'upload-manual-1', 'chunks': 1, …}`.
2. `POST /vector/search` → top hit `document_id=upload-manual-1 filename=notes.md`.
3. Oversize body → **413**; disallowed `Content-Type` → **415**; empty file → **422**; undecodable bytes →
   **422**.
4. `DELETE /documents/upload-manual-1` → `{"deleted": 1}`; a second search → 0 hits.
5. Cleanup: `agentforge_chunks` → `status=green points_count=0`; only the production collection existed.
   Server stopped.

## 8. Known limitations (honest)

- **Text-like formats only.** The allowlist is `text/plain`, `text/markdown`, `text/csv`; PDF/DOCX/Office
  and other binary formats are rejected (415) until a parser dependency is separately approved.
- **Multipart parsing still spools the body before the endpoint runs (residual).** Starlette 1.10 parses
  the whole `multipart/form-data` request and writes the file part to a `SpooledTemporaryFile` (1 MiB in
  memory, then disk) *before* the route executes; `max_part_size` (1 MiB) caps form *fields*, not file
  parts, and uvicorn sets no body-size cap. The endpoint's own memory use is now bounded (≤ `UPLOAD_MAX_BYTES`
  — see §11), but a very large upload can still be written to the temp directory before the 413. A hard
  early cap needs a `Content-Length` pre-check / ASGI middleware or a server-level limit (not added here to
  keep this a focused fix); see §11.
- **Synchronous, single-request.** The uploaded text is embedded chunk-by-chunk in the request; no
  batching, progress reporting or retry (same as `/documents/ingest`).
- **No filename sanitisation beyond metadata.** `filename` is stored as chunk metadata; it is never used as
  a filesystem path (nothing is written to disk).
- **No authentication.** The API binds `0.0.0.0` in the default config (dev-only) and the upload endpoint
  has no auth, so it must not be exposed publicly.

## 9. Git status

- **Not committed.** The workspace holds the Task 011 change set: modified `.env.example`, `README.md`,
  `docs/ARCHITECTURE.md`, `services/api/.env.example`, `services/api/app/config.py`,
  `services/api/app/main.py`, `services/api/app/routers/documents.py`, `services/api/pyproject.toml`,
  `services/api/tests/test_documents_api.py`; new `services/api/app/services/uploads.py`,
  `services/api/tests/test_uploads.py`, `services/api/tests/test_upload_live.py`; plus this report and the
  continuity-doc updates (`PROJECT_STATE.md`, `WORK_LOG.md`, `NEXT_TASK.md`, `AGENT_HANDOFF.md`,
  `DECISIONS.md`).
- Local `main` is in sync with `origin/main` at `7f44cab` (Task 010 docs, pushed in Task 010C).

## 10. Next recommended task

**Task 012 — URL ingestion source with an SSRF guard** (proposed, awaiting approval; see
`docs/NEXT_TASK.md`): fetch a single documentation URL, validate it against an SSRF guard (scheme,
private/loopback/reserved hosts, redirects, size), extract text and feed the same `IngestionService`. This
adds the second real source on the existing ingestion funnel without adding a fetcher framework or a new
dependency. Alternatives: a GitHub repository fetcher, wiring the Qdrant readiness probe into
`/health/ready`, or the ARQ/Redis job queue.

## 11. Security review — upload size enforcement (2026-12-27)

### 11.1 Findings

| # | Finding | Severity | Status |
|---|---|---|---|
| F1 | The size limit was enforced **after** the whole upload was buffered: the route did `data = await file.read()` (full in-RAM copy) and only then `extract_text` checked the size. A large/unauthenticated upload could exhaust memory before the 413. | **Medium–High** | **Fixed** — `read_bounded` reads in 64 KiB chunks and raises 413 mid-read; the endpoint's memory use is now ≤ `UPLOAD_MAX_BYTES`. |
| F2 | Starlette's multipart parser spools the entire file part (to disk beyond 1 MiB) **before** the endpoint runs; `max_part_size` caps fields, not file parts; uvicorn sets no body-size cap, so a huge upload can still fill the temp dir before any 413. | **Medium** | **Residual / documented** — out of scope for a focused fix; needs a `Content-Length` pre-check (middleware) or a server-level body limit. |
| F3 | No authentication on the upload endpoint (dev config binds `0.0.0.0`). | **Medium** | **Accepted / documented** — local-first dev posture; do not expose publicly. |

### 11.2 When is `UPLOAD_MAX_BYTES` enforced?

- **Before the fix:** *after* buffering. FastAPI/Starlette read the whole body, then `await file.read()`
  produced a full in-memory `bytes`, then `extract_text` compared `len(data)` to the limit.
- **After the fix:** *during* reading. `read_bounded(reader, max_bytes=...)` checks the running total
  before keeping each chunk and raises `UploadError(413)` as soon as the limit is exceeded, so at most
  `max_bytes` (+ one discarded chunk) is ever held in memory. `extract_text` keeps its own size check as
  defence in depth for direct callers.

### 11.3 Other validation boundaries (verified, unchanged)

- Missing/unsupported `Content-Type` → **415** (allowlist check, parameters stripped, lowercased).
- A **spoofed** MIME type only affects the allowlist decision — content is never executed or rendered, and
  the bytes must still decode as UTF-8 text (**422** otherwise); there is no format-specific parsing that a
  spoof could exploit.
- Empty/whitespace-only body → **422**; invalid UTF-8 → **422**.
- Malformed or non-object `metadata` JSON → **422** (the file is validated first, then metadata).
- `filename` is stored as chunk metadata only and never used as a filesystem path (nothing is written to
  disk by the route).
- A **rejected upload never reaches `IngestionService.ingest()`**, so it creates no embeddings and no
  Qdrant points; `IngestionService`'s existing rollback removes any partial points if embedding/storage
  fails mid-way.

### 11.4 Changes made

- `app/services/uploads.py`: added `UPLOAD_CHUNK_SIZE`, the `AsyncByteReader` protocol and
  `read_bounded()`; docstring updated to state reading is bounded.
- `app/routers/documents.py`: the upload route reads via `read_bounded(file, max_bytes=service.settings.upload_max_bytes)`
  instead of `await file.read()`.
- No API/behaviour change for valid uploads or for the existing 413/415/422/503 responses.
- Tests added: 5 `read_bounded` unit tests (at-limit, over-limit, empty, bounded-stream, bad chunk size)
  and 2 API tests (accept exactly at limit; one byte over → 413 with no ingestion).
