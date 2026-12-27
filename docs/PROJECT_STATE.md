# Project State — AgentForge

Single source of truth for the current repository state. Update after every task.
**Last updated:** 2026-12-27 (Task 012 — URL ingestion source with SSRF protection implemented + verified live; **not committed**).

> Legend: **Implemented** = code exists · **Tested** = executed and observed passing ·
> **Unverified** = code exists but has not produced a real result yet. Never assume a piece of
> functionality works just because code exists.

---

## 1. Current phase

**Phase 2 — Ingestion, in progress.** Phases 0 (audit/planning) and 1 (foundation) are complete.
Task 008 landed the first Phase 2 dependency: an asynchronous Qdrant vector-storage layer with a thin
API surface (embed-upsert, semantic search, metadata retrieval, delete). **Task 009** added the first
real ingestion step: configurable text chunking plus a document-ingestion service (split → embed →
store, with document-level delete) exposed at `POST /documents/ingest` and
`DELETE /documents/{document_id}`. **Task 010** added the answering half of the loop: a retrieval
service and a grounded-generation RAG service exposed at `POST /chat/ask` (local `qwen2.5:3b-instruct`,
answers restricted to retrieved context, citations built from the retrieved chunks). **Task 011** added
the first real ingestion *source*: `POST /documents/upload` (multipart) accepts a text-like file, enforces
a fail-closed size + MIME policy and decodes it (`app/services/uploads.py`) before feeding the existing
`IngestionService`. **Task 012** added the second ingestion *source*: `POST /documents/url` fetches a single
documentation URL behind an **SSRF guard** (scheme allowlist, no embedded credentials, DNS resolve-all +
per-IP validation, disabled auto-redirects with per-hop revalidation, cloud-metadata/private/loopback/
link-local/multicast rejection), **pins the connection to the validated IP** (closing the DNS-rebinding
TOCTOU; the hostname is kept as `Host`/SNI) and extracts readable text (`app/services/url_fetch.py`) before
feeding the same `IngestionService`. A **GitHub repository fetcher** and background jobs have **not** started
yet.

Tasks 006 (GitHub baseline & repository preparation), 007 (initial commit & push), the
push-the-documentation-commit task and Tasks 008/008A/008D/009/010 (Qdrant, ingestion, RAG: feature +
docs commits) plus Task 010C (publish RAG implementation) are complete; the foundation, handover,
vector-store, ingestion and RAG commits are **pushed** to `origin/main` (see §11).

The project runs two parallel **engineering tracks** — AI application engineering (the phases below)
and AI model engineering (PyTorch/Transformers, LoRA/QLoRA, evaluation, quantisation in free
Colab/Kaggle notebooks). See `README.md`, `docs/ROADMAP.md` and `docs/DECISIONS.md`.

## 2. Implemented features

| Area | Feature | Status |
|---|---|---|
| Backend | FastAPI app factory with CORS + logging | Implemented, Tested |
| Backend | Pydantic `Settings` (env/.env driven) | Implemented, Tested |
| Backend | App-scoped `httpx.AsyncClient` via FastAPI lifespan | Implemented, Tested |
| Backend | Ollama chat (`/api/chat`) + embeddings (`/api/embed`) service | Implemented, **Verified live** against the approved models (chat + 768-dim embedding) |
| Backend | Ollama input/response validation, embedding-dimension contract | Implemented, Tested (unit mocked + live) |
| Backend | `GET /health` (liveness) | Implemented, Tested |
| Backend | `GET /health/ready` (readiness; Ollama only) | Implemented, Tested |
| Backend | Qdrant REST client (`app/services/qdrant.py`) with lifecycle wiring | Implemented, **Verified live** (Task 008A unit + live round-trip) |
| Backend | Vector store service (`app/services/vector_store.py`): embed + store/search | Implemented, **Verified live** (Task 008A) |
| Backend | Vector API (`/vector/*`): upsert, search, retrieve, delete | Implemented, **Verified live** via real HTTP (Task 008A) |
| Backend | Text chunker (`app/services/chunking.py`): size + overlap, stable order, validation | Implemented, Tested (unit) |
| Backend | Document ingestion service (`app/services/ingestion.py`): chunk → embed → store, rollback | Implemented, **Verified live** (Task 009 unit + live round-trip) |
| Backend | Document API (`/documents/ingest`, `/documents/{id}`): ingest + document delete | Implemented, **Verified live** via real HTTP (Task 009) |
| Backend | Document-level delete by metadata filter (`VectorStore.delete_by_metadata`) | Implemented, **Verified live** (Task 009) |
| Backend | Retrieval service (`app/services/retrieval.py`): embed question → filtered top-k search → typed chunks | Implemented, **Verified live** (Task 010 unit + live round-trip) |
| Backend | RAG service (`app/services/rag.py`): controlled numbered prompt → grounded answer + citations | Implemented, **Verified live** (Task 010) |
| Backend | Chat API (`POST /chat/ask`): validated request/response, 422/503 handling | Implemented, **Verified live** via real HTTP (Task 010) |
| Backend | Upload validation (`app/services/uploads.py`): bounded chunked read (`read_bounded`, oversize → 413 without full buffering) + fail-closed MIME policy, UTF-8 decode | Implemented, Tested (unit) |
| Backend | Upload API (`POST /documents/upload`): multipart ingest with 413/415/422 rejection | Implemented, **Verified live** via real HTTP (Task 011) |
| Backend | SSRF guard + URL fetch/extraction (`app/services/url_fetch.py`): scheme/credential/host checks, DNS resolve-all + per-IP validation, bounded redirects, streaming size cap, HTML→text (stdlib) | Implemented, Tested (unit, mocked net + DNS) |
| Backend | URL API (`POST /documents/url`): fetch → extract → ingest with 400/413/415/422/502 rejection | Implemented, **Verified live** via real HTTP (Task 012) |
| Backend | Filtered vector search (`QdrantClient.search(query_filter=...)`, shared `match_filter`) | Implemented, Tested (unit) |
| Frontend | Next.js landing page + backend status indicator | Implemented, Tested (lint + typecheck) |
| Infra | Qdrant + PostgreSQL 16 + Redis 7 via Docker Compose | Implemented, running (healthy) |
| Infra | Qdrant 768-dim cosine collection (create/insert/search) | Verified live (Task 005 REST; Task 008A through the app) |
| Infra | Collection bootstrap on startup (768 dims, Cosine, idempotent) | Implemented; **Verified live** (Task 008A created `agentforge_chunks` 768/Cosine); best-effort when Qdrant is down |

## 3. Directory structure (actual)

```
AgentForge/
├── AGENTS.md                     # coding-agent + contributor contract
├── README.md
├── .gitignore
├── .env.example
├── apps/
│   └── web/                      # Next.js 16.5.1 (App Router), React 19, TS, Tailwind v4
│       ├── app/                  # layout.tsx, page.tsx, globals.css
│       ├── components/backend-status.tsx
│       ├── next.config.ts, tsconfig.json, eslint.config.mjs, package.json, package-lock.json
│       ├── AGENTS.md             # auto-generated Next.js note
│       └── .env.local            # gitignored
├── services/
│   └── api/                      # FastAPI (Python 3.12)
│       ├── app/
│       │   ├── main.py           # app factory + lifespan (HTTP + Qdrant clients, collection bootstrap)
│       │   ├── config.py         # pydantic-settings
│       │   ├── clients.py        # shared httpx client + Qdrant client factories & dependencies
│       │   ├── routers/health.py # /health, /health/ready
│       │   ├── routers/vector.py # /vector/* (upsert, search, retrieve, delete)
│       │   ├── routers/documents.py # /documents/* (ingest, upload, delete document)
│       │   ├── routers/chat.py   # /chat/ask (RAG question answering)
│       │   └── services/
│       │       ├── ollama.py       # generate_response(), generate_embedding()
│       │       ├── qdrant.py       # QdrantClient (thin async REST client) + match_filter()
│       │       ├── vector_store.py # VectorStore (embed + store/search/delete) + DOCUMENT_ID_KEY
│       │       ├── chunking.py     # chunk_text() (pure: size + overlap)
│       │       ├── ingestion.py    # IngestionService (chunk → embed → store + rollback)
│       │       ├── uploads.py      # extract_text() (fail-closed upload policy + decode)
│       │       ├── url_fetch.py    # SSRF guard + fetch_text() (resolve-validate, bounded redirects, HTML→text)
│       │       ├── retrieval.py    # RetrievalService (embed question → filtered top-k chunks)
│       │       └── rag.py          # RagService (retrieve → prompt → grounded answer + citations)
│       ├── tests/                # health, ollama, qdrant, vector, chunking, ingestion, uploads, url_fetch, documents, retrieval, rag, chat (unit + live)
│       ├── pyproject.toml
│       └── .env.example
├── infra/
│   ├── docker-compose.yml        # qdrant + postgres + redis
│   └── .env                      # local overrides (gitignored)
└── docs/                         # architecture, roadmap, tech stack, phase reports, handover docs
```

## 4. Technology versions (installed / pinned)

| Component | Version |
|---|---|
| Python | 3.12.2 (`requires-python >=3.12,<3.13`) |
| FastAPI | `>=0.115,<1.0` |
| Pydantic / pydantic-settings | `>=2.7,<3.0` / `>=2.3,<3.0` |
| httpx / uvicorn | `>=0.27,<1.0` / `>=0.30,<1.0` (uvicorn[standard]) |
| python-multipart | `>=0.0.9,<1.0` (added in Task 011 for `multipart/form-data` uploads) |
| Node.js / npm | 24.12.0 / 10.8.0 |
| Next.js / React | 16.5.1 / 19.3.1 |
| TypeScript / Tailwind CSS | 5.x / 4.3.3 |
| ESLint / eslint-config-next | ^10 / 16.5.1 |
| Docker / Compose | 29.5.3 / v5.1.4 |
| Qdrant / PostgreSQL / Redis (images) | `qdrant/qdrant:v1.13.6` / `postgres:16-alpine` / `redis:7-alpine` |
| Ollama | 0.34.4 (native Windows) |

No new Python dependency was added for Task 008: Qdrant is reached over its REST API through the
existing `httpx` client (see `docs/DECISIONS.md`). Task 009 likewise added **no dependency** — the
chunker is a pure standard-library module (`app/services/chunking.py`) and Qdrant filter-delete uses
the same REST client. Task 010 also added **no dependency**: retrieval reuses `VectorStore.search`,
generation reuses the existing `generate_response`, and the prompt/citation logic is plain Python.
Task 011 added **one** dependency, **`python-multipart`** (FastAPI/Starlette cannot parse
`multipart/form-data` uploads without it) — explicitly approved by the owner and recorded in
`docs/DECISIONS.md`; the upload *validation* itself is plain Python (`app/services/uploads.py`).
Task 012 added **no dependency**: the SSRF guard uses the standard library (`ipaddress`, `socket`,
`asyncio`, `urllib.parse`) and HTML→text uses the standard library `html.parser.HTMLParser`
(`app/services/url_fetch.py`); the fetch reuses the existing shared `httpx` client.

## 5. Model installation status

| Model | Role | Installed? |
|---|---|---|
| `qwen2.5:3b-instruct` | Approved chat model | **Yes** — 1.9 GB |
| `nomic-embed-text:latest` | Approved embedding model | **Yes** — 274 MB (768-dim, verified) |
| `qwen3:14b` (~9.3 GB) | **Not approved**, must not be used | Yes (kept; not removed) |

Both approved models are installed and were exercised end to end in Task 005: chat returned text
(`"pong"`) and embeddings returned exactly **768** finite floats. See §7.

## 6. Infrastructure status

Docker Compose (`infra/docker-compose.yml`), all bound to `127.0.0.1`:

| Service | Host port | Observed |
|---|---|---|
| `agentforge-postgres` | **15432** → 5432 | healthy (confirmed Task 008A) |
| `agentforge-qdrant` | 6333 (HTTP), 6334 (gRPC) | healthy — `/readyz` → `all shards are ready` (Task 008A) |
| `agentforge-redis` | 6379 | healthy (confirmed Task 008A) |

Ollama listens on `127.0.0.1:11434` (native, not containerised) — version `0.34.4`, confirmed reachable
in Task 008A. The FastAPI API (`:8000`) and Next.js web (`:3000`) are **not** started by the
infrastructure — run them manually. (Note: host port 8000 was occupied by an unrelated local container
at Task 008A, so the API was bound to `127.0.0.1:8010` for the live HTTP checks.)

## 7. Verified test results

### Live run — Task 012, 2026-12-27 (all services up)

`services/api`, command `.\.venv\Scripts\python.exe -m pytest -q -rs`:

```
186 passed in 61.27s
```

- **186 passed, 0 skipped.** All live tests ran: the 3 live Ollama tests (`test_ollama.py`), the live
  Qdrant round-trip (`test_qdrant_live.py`), the live document-ingestion round-trip
  (`test_ingestion_live.py`), the live RAG round-trip (`test_rag_live.py`) and the live upload
  round-trip (`test_upload_live.py`).
- The 75 new Task 012 tests (focused run `75 passed in 1.09s`): `test_url_fetch.py` 62 (unit — SSRF guard,
  fetch/extraction, and the connection-pinning regression, network **and** DNS mocked) and
  `test_documents_url_api.py` 13 (API — ingest + rejections asserting no ingestion occurred, incl. a
  rebinding regression). No live public website is contacted by any test. The count rose from 70 to 75
  when the **DNS-rebinding connection-pinning fix** was added in the security review (see §8 and the
  Task 012 report §3a).
- `ruff check app tests` → **All checks passed!** Frontend `npm run lint` / `npx tsc --noEmit` unchanged
  by this task (backend-only change).

Live manual verification (Task 012, via the running API on `127.0.0.1:8010` — port 8000 was occupied by
an unrelated local container): `POST /documents/url`
`{"url": "https://example.com", "document_id": "url-manual-1"}` → **201**
`{"document_id": "url-manual-1", "chunks": 1, "point_ids": ["5921078f-…"]}`; `POST /vector/search`
("example domain") → top hit `score=0.69249487`, payload `source_url=https://example.com
document_id=url-manual-1 chunk_index=0 chunk_count=1`. SSRF rejection probes all returned **400**:
`http://127.0.0.1/`, `http://169.254.169.254/latest/meta-data/` (cloud metadata), `ftp://example.com/x`
(scheme), `http://user:pass@example.com/` (embedded credentials). `DELETE /documents/url-manual-1` →
`{"deleted": 1}`; searching again → 0 hits. After cleanup `agentforge_chunks` held **0** points
(`points_count=0`, status green, 768-dim Cosine). Server stopped.

### Live run — Task 011, 2026-12-27 (all services up)

`services/api`, command `.\.venv\Scripts\python.exe -m pytest -q -rs`:

```
111 passed in 62.07s
```

- **111 passed, 0 skipped.** All live tests ran: the 3 live Ollama tests (`test_ollama.py`), the live
  Qdrant round-trip (`test_qdrant_live.py`), the live document-ingestion round-trip
  (`test_ingestion_live.py`), the live RAG round-trip (`test_rag_live.py`) and the live upload
  round-trip (`test_upload_live.py::test_upload_ingestion_roundtrip`).
- The 25 new Task 011 tests: `test_uploads.py` 14 (unit — 9 validation + 5 for the size-limit hardening),
  `test_documents_api.py` +10 (upload section), `test_upload_live.py` 1 (live). The count rose from 104 to
  111 when the **upload size-limit hardening** was added (bounded chunked read; see §2 and the Task 011
  report §11).
- `ruff check app tests` → **All checks passed!** Frontend `npm run lint` / `npx tsc --noEmit` unchanged
  by this task (backend-only change).

Live manual verification (Task 011, via the running API on `127.0.0.1:8010` — port 8000 was occupied by
an unrelated local container): `POST /documents/upload` (a Markdown file) → **201**
`{'document_id': 'upload-manual-1', 'chunks': 1, ...}`; `POST /vector/search` → top hit
`document_id=upload-manual-1 filename=notes.md`; oversize body → **413**; disallowed content type →
**415**; empty file → **422**; undecodable bytes → **422**; `DELETE /documents/upload-manual-1` →
`{"deleted": 1}`; searching again → 0 hits. After cleanup `agentforge_chunks` held **0** points
(`points_count=0`, status green) and no leftover test collections existed.

### Live run — Task 010, 2026-12-27 (all services up)

`services/api`, command `.\.venv\Scripts\python.exe -m pytest -q -rs`:

```
86 passed in 50.68s
```

- **86 passed, 0 skipped** (after the Task 010B prompt-hardening test was added; the pre-hardening run was
  85 passed in 59.29s). All live tests ran: the 3 live Ollama tests (`test_ollama.py`), the live
  Qdrant round-trip (`test_qdrant_live.py`), the live document-ingestion round-trip
  (`test_ingestion_live.py`) and the live RAG round-trip
  (`test_rag_live.py::test_rag_roundtrip`).
- The 19 new Task 010 tests: `test_retrieval.py` 7, `test_rag.py` 5 (including the prompt-injection
  test), `test_chat_api.py` 6, `test_rag_live.py` 1.
- `ruff check app tests` → **All checks passed!** Frontend `npm run lint` / `npx tsc --noEmit` unchanged
  by this task (backend-only change).

Live manual verification (Task 010, via the running API on `127.0.0.1:8010` — port 8000 was occupied by
an unrelated local container): `POST /documents/ingest` → `document_id=rag-manual-1 chunks=2`;
`POST /chat/ask` → `model=qwen2.5:3b-instruct sources=2`, top citation `document_id=rag-manual-1
chunk_index=0 score=0.6851`; the answer was grounded (`"Cats are small domesticated felines kept as
pets. This information is directly provided in the first context passage."`). `DELETE
/documents/rag-manual-1` → `{"deleted":2}`; asking again against the now-empty knowledge base returned
`sources=0` and the fixed no-context answer; a whitespace-only question → HTTP 422. After cleanup
`agentforge_chunks` held **0** points (`points_count=0`, status green). Server stopped.

### Live run — Task 009, 2026-12-27 (all services up)

`services/api`, command `.\.venv\Scripts\python.exe -m pytest -q -rs`:

```
67 passed in 31.32s
```

- **67 passed, 0 skipped.** All live tests ran: the 3 live Ollama tests (`test_ollama.py`), the live
  Qdrant round-trip (`test_qdrant_live.py`) and the new live document-ingestion round-trip
  (`test_ingestion_live.py::test_document_ingestion_roundtrip`).
- The 24 new Task 009 tests pass in isolation (`test_chunking.py` 10, `test_ingestion.py` 7,
  `test_documents_api.py` 6, `test_ingestion_live.py` 1).
- `ruff check app tests` → **All checks passed!** Frontend `npm run lint` / `npx tsc --noEmit` unchanged
  by this task (backend-only change).

Live manual verification (Task 009, via the running API on `127.0.0.1:8010` — port 8000 was occupied by
an unrelated local container): `POST /documents/ingest` → `document_id=manual-doc-1 chunks=3`;
`POST /vector/search` → 3 hits, top `document_id=manual-doc-1` (`0.7070`); `GET /vector/points/{id}` →
payload `document_id=manual-doc-1 chunk_index=0 chunk_count=3 source=manual`; `DELETE
/documents/manual-doc-1` → `{"deleted":3}` and a second call → `{"deleted":0}`; a whitespace-only body →
HTTP 422. After cleanup `agentforge_chunks` held **0** points. Server stopped.

### Live run — Task 008A, 2026-12-27 (all services up)

`services/api`, command `.\.venv\Scripts\python.exe -m pytest -q -rs`:

```
43 passed in 37.36s
```

- **43 passed, 0 skipped.** All four live tests ran and passed: the 3 live Ollama tests
  (`test_ollama.py`) and the live Qdrant round-trip (`test_qdrant_live.py`).
- `ruff check app tests` → **All checks passed!** Frontend `npm run lint` / `npx tsc --noEmit` unchanged
  by this task (backend-only change).

Live manual verification (Task 008A, via the running API): `POST /vector/points` → 201 with point ids;
`POST /vector/search` returned the semantically closest chunk first (cat `0.681` > space `0.412`);
`GET /vector/points/{id}` returned the metadata payload; `DELETE` returned `{"deleted":1}` and a
subsequent `GET` returned **404**; `/health` → 200 and `/health/ready` → 200. After cleanup
`agentforge_chunks` held **0** points and the test collection `agentforge_itest` was **absent**. This
run is preserved as historical reference for the Task 008 layer.

### Earlier run — Task 008 implementation, services down

`39 passed, 4 skipped` (the 4 live tests skipped because Docker/Qdrant and Ollama were not running). The
39 unit/API tests run with no service and are backed by `httpx.MockTransport`.

Unit tests assert, via a mocked transport: chunker boundaries/overlap/empty handling and validation
(Task 009); ingestion chunk→embed→store with reserved metadata, generated ids, rollback on a mid-way
embedding failure, Qdrant-failure propagation and filter-based document delete (Task 009); the document
API status codes (201/422/503) (Task 009); plus the Task 008 collection create + idempotency, upsert
body/params, search parsing, retrieve, delete, dimension-mismatch `ValueError`, invalid `limit`
`ValueError`, HTTP-error→`QdrantError`, transport-error→`QdrantError`, `is_ready`, the
embed→store→search path and the `/vector/*` status codes (201/200/404/422/503).

Task 010 unit tests assert, via a mocked transport: question embedding + ranked-hit mapping with
reserved payload keys stripped into `metadata`, `top_k` honoured as the search limit, the settings
default used when `top_k` is omitted, the optional `document_id` filter, empty-question and invalid
`top_k` `ValueError`s, and the no-hits empty list (retrieval); answer text + citations from the
retrieved chunks, the system instruction and numbered context carried into the prompt, the configured
temperature, the model **not** being called when there is no context, and empty-question rejection
(RAG); and the `/chat/ask` status codes (200/422/503) including whitespace-only and out-of-range
`top_k` (chat API).

Task 011 unit tests assert, with no live service: MIME normalisation (parameters stripped, lowercased,
missing → `""`); `extract_text` accepting valid UTF-8 and every configured type; and fail-closed
rejection with the right status — oversize → 413, disallowed/missing MIME → 415, empty/undecodable →
422. The `/documents/upload` API tests (a stub service) assert 201 + ingestion, JSON metadata merged
with the filename, 422 on invalid/non-object metadata JSON, and 413/415/422 for oversize/disallowed/
empty uploads plus 503 when the backend fails.

Startup resilience check (Task 008, Qdrant unreachable): the lifespan logged
`WARNING app.main Qdrant unavailable at startup; collection not ensured: Qdrant request failed: All connection attempts failed`
and still initialised the app (`STARTUP_OK`).

Historical reference (Task 005, 2026-12-14): `pytest -q` → **15 passed, 0 skipped**, with live chat
(`"pong"`) and embeddings (768 floats, L2 norm ≈ 1.0) verified manually and a hand-run 768-dim cosine
Qdrant round-trip.

## 8. Known limitations (honest)

- **No GitHub fetcher** — a GitHub repository fetcher and an ARQ/Redis job queue do not exist. Ingestion
  *sources* that **do** exist: `POST /documents/url` (single documentation URL, Task 012),
  `POST /documents/upload` (text-like file, Task 011) and `POST /documents/ingest` (raw text, Task 009);
  text can also be submitted directly to `/vector/points`.
- **URL ingestion is a single page, synchronously fetched** — `POST /documents/url` fetches exactly one
  URL per request (no crawl/sitemap/recursion) and embeds the extracted text chunk-by-chunk in the request
  (no batching/progress/retry). A rejected or oversized fetch writes nothing to Qdrant. Only text-like
  content types are accepted (`FETCH_ALLOWED_MIME` default `text/plain,text/markdown,text/html,
  application/xhtml+xml`); PDFs, images, JS-rendered pages and other binaries are rejected (**415**) — no
  browser/JS execution, no PDF parsing.
- **URL ingestion SSRF posture** — content is fetched over plain HTTP(S) via a **dedicated, non-keep-alive
  fetch client** with `follow_redirects=False` and every hop re-validated; DNS is resolved and **all**
  addresses must be public. The connection is **pinned to the validated IP** (the request URL uses the
  validated address as its host, so the transport performs no second DNS lookup — closing the classic
  TOCTOU/resolver-rebinding window), while the original hostname is preserved as the **`Host`** header and
  TLS **SNI** so certificate verification is unchanged. It does not proxy egress and does not enforce a
  per-host allowlist. The response size cap (`FETCH_MAX_BYTES`, default 2 000 000) is enforced while
  streaming. See `docs/TASK_012_REPORT.md` §3a.
- **URL fetch has no live integration test** — the Task 012 tests mock both the network and DNS (no live
  public website is contacted); the endpoint was verified live only by the manual example.com run.
- **Uploads are text-like only** — the allowlist is `text/plain`, `text/markdown`, `text/csv`; PDF/DOCX/
  Office or any binary format is rejected (415) until a parser dependency is separately approved. The whole
  body is read into memory before validation (bounded by `UPLOAD_MAX_BYTES`, default 2 000 000 bytes).
- **Upload ingestion is synchronous and single-request** — like `/documents/ingest`, the uploaded text is
  embedded chunk-by-chunk in the request; there is no batching, progress reporting or retry. Size is checked
  before embedding, so a rejected upload writes nothing to Qdrant.
- **Ingestion is synchronous and single-request** — a large document is embedded chunk-by-chunk in the
  request; there is no batching, progress reporting or retry. On failure the already-stored chunks of
  that document are rolled back best-effort (a rollback that itself fails is logged, not raised).
- **Document deletion counts first, then deletes** — Qdrant's delete reports completion, not an affected
  count, so `delete_by_metadata` counts matching points before deleting to return a truthful number.
- **RAG is single-shot and non-streaming** — `POST /chat/ask` retrieves once (top-k) and calls the chat
  model once; there is no re-querying, reranking, hybrid/keyword search, multi-hop or streaming. The
  answer quality is bounded by the small local `qwen2.5:3b-instruct` model and by retrieval quality.
- **Citations are whole-chunk references, not answer spans** — each returned source is a retrieved chunk
  (document id, chunk index, score, point id, metadata); the model is instructed never to invent
  citations, but the service does not verify that a specific sentence came from a specific chunk.
- **No relevance threshold** — retrieval always returns up to `top_k` nearest chunks; a weakly-related
  or empty-ish match is still passed as context. The model, not a score cutoff, decides insufficiency.
- **No cross-document de-duplication or citation dedup** — overlapping chunks of the same document can
  appear as separate sources.
- `/health/ready` checks **Ollama only**; the Qdrant readiness probe (`QdrantClient.is_ready`) exists but
  is not yet wired into `/health/ready`. Postgres/Redis checks are pending until their clients exist.
- No authentication; API binds `0.0.0.0` in the default config (dev-only).
- No Dockerfiles / application containers (planned for a later phase).
- Chat was validated with a short prompt only; long-context and streaming behaviour are untested.
- The chunker packs words (whitespace-delimited); very long single tokens are kept whole rather than
  split, so an over-long unbroken token can exceed `CHUNK_SIZE`.

## 9. Current blockers

None blocking. **Task 012** (URL ingestion source: `POST /documents/url` + SSRF guard + connection pinning +
streaming size cap, code + tests + docs) is complete and verified live (186 passed, 0 skipped) — **not
committed**.
**Task 011** (file-upload ingestion source: `POST /documents/upload` + fail-closed upload policy + bounded
size-limit hardening) is complete, verified live, and **published** (`e8da3b0` feature + `c9fe25d` docs).
**Task 010** (retrieval + RAG + `/chat/ask`, incl. the Task 010B prompt hardening) is complete, verified
live, and **pushed** (`03ad032` feature + `7f44cab` docs). Task 009 (text chunking + document ingestion) is
complete, verified live, and **pushed** (`3d9ffb7` feature + `e271845` docs). `qwen3:14b` (~9.3 GB, not
approved) still occupies disk but was not touched.

## 10. What is implemented vs. tested vs. unverified (summary)

- **Implemented + Tested (live):** settings/config, lifespan HTTP client, health endpoints, Ollama chat
  and 768-dim embeddings, the Qdrant REST client, the vector store service, the `/vector/*` API, the
  startup collection bootstrap (Task 008A), the text chunker, the document ingestion service
  (chunk → embed → store with rollback) and the `/documents/*` API (Task 009), the retrieval service,
  the RAG service and the `/chat/ask` API (grounded answer + citations) (Task 010), and — from Task 011 —
  the fail-closed upload validation (bounded chunked read `read_bounded` + MIME policy + UTF-8 decode,
  `app/services/uploads.py`) and the `POST /documents/upload` API, all exercised against the real stack.
  **Task 012** adds the SSRF guard + URL fetch/extraction (`app/services/url_fetch.py`, unit-tested with
  mocked network/DNS) with the connection **pinned to the validated IP** (hostname kept as `Host`/SNI) via a
  dedicated non-keep-alive fetch client (`app/clients.py`), and the `POST /documents/url` API (verified live
  against a real public page).
- **Verified manually (Task 005):** Qdrant 768-dim cosine create/insert/search over REST (now also
  implemented in code and re-verified end to end).
- **Not implemented:** the GitHub repository fetcher, background jobs (ARQ/Redis), PDF/DOCX ingestion,
  reranking / hybrid retrieval, streaming answers, Postgres/Redis clients, agents.

## 11. Git & remote status

| Item | Value |
|---|---|
| Branch | `main` (tracks `origin/main`) |
| Foundation commit | `93113460a8e27b6427435cc1ac8cfc56b6c629e0` (`chore: initialise AgentForge project foundation`) |
| Handover commit | `81f55454613bd1c8e402f80de6cbf945f57f712c` (`docs: update AgentForge project handover and task history`) |
| Vector-store docs commit | `dd397c62ca0fce7af6f8c8d2eeda0322cf13b5d4` (`docs: record verified Qdrant implementation`) |
| Ingestion commit | `3d9ffb7a1287d025fbf0663ab5a5893a34a8e06a` (`feat(api): add text chunking and /documents endpoints`) |
| Ingestion docs commit | `e271845af543a8203f62e5a0368cb2508aa3ed39` (`docs: record verified document ingestion implementation`) |
| RAG commit | `03ad032c21929f9c5423b4a4517d867a680beb01` (`feat(api): add retrieval and RAG question answering`) |
| RAG docs commit | `7f44cabe6cbeb5e4b00cf03ad96082f6134480cc` (`docs: record verified RAG implementation`) |
| Upload commit | `e8da3b0` (`feat(api): add validated file upload ingestion`) |
| Upload docs commit | `c9fe25d0cd0df95dac653eb2fc0220769387e7a4` (`docs: record Task 011 upload ingestion and security review`) |
| Remote | `origin` → `https://github.com/groot34/agentforge` (public) |
| Remote HEAD | `c9fe25d` — local `main` is **in sync** with `origin/main` (0 ahead / 0 behind) |

The Task 008/008A/008D commits, the **Task 009** feature (`3d9ffb7`) + docs (`e271845`) commits, the
**Task 010** feature (`03ad032`) and its docs commit (`7f44cab`, Task 010C), and the **Task 011** feature
(`e8da3b0`) + docs (`c9fe25d`) commits are **pushed** to `origin/main` (remote HEAD `c9fe25d`; local `main`
in sync). **Task 012** (URL ingestion source, incl. the SSRF guard and the rebinding-pinning fix) is
implemented, verified live (186 passed, 0 skipped) and documented but **not committed** — the working tree
holds the uncommitted Task 012 change set (modified `config.py`/`main.py`/`clients.py`/`routers/documents.py`
+ both `.env.example` files, new `url_fetch.py` + the two new test files, plus these Task 012 documentation
updates).
