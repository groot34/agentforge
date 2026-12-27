# Task 009 Report — Text chunking & document ingestion

**Date:** 2026-12-27
**Status:** Complete — verified live. **Committed** as `3d9ffb7` (Task 009B); **not pushed**.
**Baseline commit:** `dd397c6` (`docs: record verified Qdrant implementation`), in sync with `origin/main`.

---

## 1. Objective

Turn the Task 008 vector-store primitive into the first real ingestion step: accept a body of text,
split it into overlapping chunks, embed each chunk through the existing Ollama service, and store the
chunks in the existing Qdrant collection with document + chunk metadata — exposed as a document API
with a document-level delete.

## 2. Implementation

### 2.1 Chunker — `app/services/chunking.py` (new)

A pure, dependency-free function (standard library only):

```python
chunk_text(text: str, *, chunk_size: int, overlap: int) -> list[str]
```

- Validates `chunk_size > 0` and `0 <= overlap < chunk_size` (raises `ValueError`).
- Strips surrounding whitespace; returns `[]` for empty / whitespace-only input.
- Returns a single chunk when the normalised text is `<= chunk_size`.
- Otherwise packs whitespace-delimited words to fill `chunk_size`, carrying the largest fitting word-tail
  forward as **overlap**. Chunk order is stable and follows the source text.
- A single over-long token is kept whole (never split), so it may exceed `chunk_size`.

### 2.2 Configuration — `app/config.py`

- `chunk_size: int = Field(default=800, gt=0)` — `CHUNK_SIZE`.
- `chunk_overlap: int = Field(default=100, ge=0)` — `CHUNK_OVERLAP`.
- A `@model_validator(mode="after")` rejects `chunk_overlap >= chunk_size`.

### 2.3 Qdrant filter ops — `app/services/qdrant.py`

- `_match_filter(key, value)` → `{"must": [{"key": key, "match": {"value": value}}]}`.
- `count(*, key, value) -> int` — `POST .../points/count` with `{"filter": ..., "exact": true}`.
- `delete_where(*, key, value) -> None` — `POST .../points/delete?wait=true` with the filter.

### 2.4 VectorStore additions — `app/services/vector_store.py`

- `count_by_metadata(key, value) -> int`.
- `delete_by_metadata(key, value) -> int` — counts matches first, then deletes, returning the counted
  total (Qdrant's delete reports completion, not an affected count).

### 2.5 Ingestion service — `app/services/ingestion.py` (new)

- `IngestionResult(document_id, chunks, point_ids)` (frozen dataclass).
- `IngestionService.ingest(*, text, document_id=None, metadata=None)`:
  1. `chunk_text` with the configured size/overlap; raises `ValueError` if no non-whitespace text.
  2. Resolves the id: `(document_id or "").strip() or str(uuid4())`.
  3. For each chunk, embeds + upserts via the existing `VectorStore`, with payload keys
     `document_id`, `chunk_index`, `chunk_count`, `text` that **override** caller metadata.
  4. On `OllamaError`/`QdrantError` mid-document, **rolls back** the chunks stored so far (best-effort)
     and re-raises — so a failed ingest leaves no half-written document.
- `IngestionService.delete_document(document_id) -> int` — `delete_by_metadata(document_id)`.
- `build_ingestion_service(*, settings=None, vector_store)` factory.

### 2.6 API — `app/routers/documents.py` (new), wired in `app/main.py`

Thin handlers over the service; Ollama/Qdrant failures become 503 via the existing app-level handlers,
invalid input is 422.

## 3. API contracts

### `POST /documents/ingest` → 201

Request:

```json
{
  "text": "string (required, non-empty after trimming)",
  "document_id": "string (optional; UUID generated if omitted)",
  "metadata": { "any": "json copied onto every chunk" }
}
```

Response `201`:

```json
{ "document_id": "manual-doc-1", "chunks": 3, "point_ids": ["<uuid>", "<uuid>", "<uuid>"] }
```

Each stored chunk's payload contains: `document_id`, `chunk_index` (0-based), `chunk_count`, `text`,
plus caller `metadata`. Restricted keys always win over caller values.

### `DELETE /documents/{document_id}` → 200

```json
{ "document_id": "manual-doc-1", "deleted": 3 }
```

Deleting a non-existent document is not an error — it returns `{"deleted": 0}`.

Status codes: **201** ingest ok · **422** empty/whitespace `text` or invalid body · **503** Ollama or
Qdrant unavailable.

Example (live, port 8010):

```powershell
$body = @{ document_id = "manual-doc-1"; metadata = @{ source = "manual" };
           text = "AgentForge ingests documents. It chunks text and stores embeddings." } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8010/documents/ingest `
  -ContentType application/json -Body $body
# -> document_id=manual-doc-1 chunks=3
Invoke-RestMethod -Method Delete -Uri http://127.0.0.1:8010/documents/manual-doc-1
# -> deleted=3
```

## 4. Tests

New tests (all pass):

| File | Tests | Kind |
|---|---|---|
| `tests/test_chunking.py` | 10 | unit (pure chunker; no services) |
| `tests/test_ingestion.py` | 7 | unit (`httpx.MockTransport`; rollback, reserved metadata, filter delete) |
| `tests/test_documents_api.py` | 6 | API (stub service; 201/422/503) |
| `tests/test_ingestion_live.py` | 1 | live (Qdrant + Ollama + embed model) |

Coverage per the task spec: ingestion, chunk boundaries, metadata, multi-chunk storage, retrieval and
document deletion.

**Results (services up, this machine):**

- `.\.venv\Scripts\python.exe -m pytest -q -rs` → **67 passed in 31.32s** (0 skipped — all live tests ran).
- The 24 new tests alone → **24 passed in 10.78s**.
- `.\.venv\Scripts\python.exe -m ruff check app tests` → **All checks passed!**

## 5. Live verification

With Qdrant + Ollama up, the API was started on `127.0.0.1:8010` (port 8000 was occupied by an
unrelated local container):

| Step | Result |
|---|---|
| `POST /documents/ingest` | `document_id=manual-doc-1 chunks=3` |
| `POST /vector/search` | 3 hits, top `document_id=manual-doc-1` (`0.7070`) |
| `GET /vector/points/{id}` | payload `document_id=manual-doc-1 chunk_index=0 chunk_count=3 source=manual` |
| `DELETE /documents/manual-doc-1` | `{"deleted":3}` |
| `DELETE` again | `{"deleted":0}` |
| whitespace-only body | HTTP 422 |
| Qdrant after cleanup | `agentforge_chunks` → `points_count=0`, `size=768`, `distance=Cosine` |

The live integration test (`test_document_ingestion_roundtrip`) also ingests a multi-chunk document into
a dedicated `agentforge_itest_docs` collection, asserts `count_by_metadata == chunks`, retrieves the
stored payload fields, confirms a semantic search returns the same-document hits, deletes the document
and verifies removal (cleanup in a `finally` via `delete_collection`).

## 6. Architecture decisions

- **No new dependency.** Chunking is a pure standard-library module; document delete reuses the existing
  Qdrant REST client with a payload filter. No LangChain. (See `docs/DECISIONS.md`, Task 009 entry.)
- **Service boundary.** `IngestionService` sits above `VectorStore` and below the router; the router is
  thin, and the single embedding implementation (`generate_embedding`) is reused, not duplicated.
- **Reserved payload keys** (`document_id`, `chunk_index`, `chunk_count`, `text`) so document
  identification and chunk ordering cannot be broken by caller metadata.
- **Rollback on partial failure** to avoid inconsistent document records.
- **Count-then-delete** for document deletion because Qdrant's delete reports completion, not a count.

## 7. Known limitations

- Ingestion is **synchronous and single-request**; a large document is embedded chunk-by-chunk in the
  request (no batching, progress reporting, or retry). Rollback itself is best-effort; a failing rollback
  is logged, not raised.
- **No external sources yet** — no GitHub/URL/file-upload fetchers, no ARQ/Redis jobs, no Postgres
  records. Text must be submitted directly.
- Chunker packs whitespace-delimited words; a single over-long token is kept whole and may exceed
  `CHUNK_SIZE`.
- No RAG/answer endpoint; retrieval is exposed but there is no generation step.
- Live HTTP checks were run on port 8010 (8000 was occupied) — a default-port deviation only.

## 8. Changed files

**New (7):** `services/api/app/services/chunking.py`, `services/api/app/services/ingestion.py`,
`services/api/app/routers/documents.py`, `services/api/tests/test_chunking.py`,
`services/api/tests/test_ingestion.py`, `services/api/tests/test_documents_api.py`,
`services/api/tests/test_ingestion_live.py` (+ this report).

**Modified (7):** `services/api/app/config.py`, `services/api/app/main.py`,
`services/api/app/services/qdrant.py`, `services/api/app/services/vector_store.py`, `README.md`,
`.env.example`, `services/api/.env.example`. (Continuity docs also updated: `docs/PROJECT_STATE.md`,
`docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`, `docs/DECISIONS.md`,
`docs/ARCHITECTURE.md`.)

## 9. Next recommended task

**Task 011 — file-upload ingestion source** (proposed in `docs/NEXT_TASK.md`, awaiting approval): add
`POST /documents/upload` with a size + MIME allowlist (fail-closed), extract UTF-8 text and delegate to
the existing `IngestionService`. Alternatives: an URL fetcher (needs an SSRF guard first), a GitHub
repository fetcher, or wiring a Qdrant readiness probe into `/health/ready`.

## 10. Git status

Committed as **`3d9ffb7a1287d025fbf0663ab5a5893a34a8e06a`** (`feat(api): add text chunking and /documents
endpoints`) in **Task 009B** — **not pushed**. Branch `main` is **1 commit ahead** of `origin/main`
(which remains at `dd397c6`). The commit contains 21 files (13 modified + 8 new); the commit-hash doc
updates made after committing are left uncommitted.
