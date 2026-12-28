# Architectural Decisions — AgentForge

Chronological record of significant architectural decisions and their reasoning.
Append new entries; do not rewrite past ones. Format: **Date — Decision** with Context/Decision/Rationale.

---

## 2026-12-14 — Ollama runs natively on Windows, not in Docker

**Context.** Ollama must use the NVIDIA GTX 1650 (4 GB VRAM). Docker on Windows (WSL2) does not
reliably pass the GPU through.
**Decision.** Install and run Ollama natively on Windows (`127.0.0.1:11434`); keep it out of Compose.
**Rationale.** Preserves GPU access with the least friction; the machine is the deployment target.
Infra containers stay GPU-free.

## 2026-12-14 — Qdrant chosen as the vector database

**Context.** Options considered: Qdrant, pgvector, Chroma, Weaviate, Milvus.
**Decision.** Use Qdrant (`qdrant/qdrant:v1.13.6`), REST/gRPC, cosine distance, payload filtering.
**Rationale.** Purpose-built vector store with an excellent filtering story (filter by source/repo),
a clean HTTP API and a maintained Docker image. Keeps PostgreSQL focused on relational metadata —
each tool does what it does best. pgvector/Chroma were rejected for weaker filtering/scale ergonomics.

## 2026-12-14 — PostgreSQL for relational metadata

**Context.** Sources, documents, chunk indexes, jobs and (later) evaluation runs are relational.
**Decision.** PostgreSQL 16 for metadata and job state; vectors live in Qdrant.
**Rationale.** Mature transactions, constraints and querying for the non-vector data; avoids
overloading the vector store with relational concerns. Host port is **15432** (see `DECISIONS` note
in `PROJECT_STATE.md` / README) because `5432` is taken by a native Windows PostgreSQL.

## 2026-12-14 — Redis + ARQ for background jobs (planned)

**Context.** Ingestion is slow and must be asynchronous, retryable and observable. Options: Celery,
Dramatiq, ARQ.
**Decision.** Use Redis 7 with **ARQ** as the async job queue (Phase 2).
**Rationale.** ARQ is async-native and fits FastAPI's event loop with minimal ops; Celery adds a
broker + worker + beat topology that a single-developer project does not need yet. Redis also serves
as an optional cache. *Not implemented yet — planned.*

## 2026-12-14 — FastAPI for the backend

**Context.** Backend serves JSON + streaming (SSE) endpoints and orchestrates async I/O.
**Decision.** FastAPI (with uvicorn) on Python 3.12, Pydantic v2 settings.
**Rationale.** First-class async, automatic OpenAPI docs, Pydantic validation, and a lifespan model
that cleanly manages async clients (DB, Qdrant, Redis, HTTP).

## 2026-12-14 — LangGraph to be introduced later, not now

**Context.** The platform will eventually need multi-step, tool-using agents with cycles
(plan → tool → reflect → retry).
**Decision.** Defer LangChain/LangGraph to the agentic phase. Phase 1 integrates Ollama's HTTP API directly.
**Rationale.** Understand the raw model integration and failure modes before layering a framework;
avoids premature abstraction and keeps dependencies lean. Agents map naturally onto LangGraph's
state graphs when the time comes.

## 2026-12-14 — Modular monolith, not microservices

**Context.** Candidate split: ingestion, RAG, agents as separate services.
**Decision.** One FastAPI process owning ingestion, RAG and agents, with internal module boundaries.
**Rationale.** A microservice split adds Docker/ops/network complexity with zero benefit at this
scale and on this hardware. Internal boundaries keep future extraction possible if the need arises.

## 2026-12-14 — Small local models preferred

**Context.** GTX 1650 has 4 GB VRAM; 16 GB RAM is shared with OS, Docker and browser.
**Decision.** Default to small quantized models (`qwen2.5:3b-instruct`, `nomic-embed-text`); avoid 7B+.
**Rationale.** Larger models spill to CPU and become CPU-bound (a 14B model took ~1 minute per
response in testing). Small models keep the iteration loop usable on this hardware.

## 2026-12-14 — No paid APIs or services

**Context.** The project must be free to develop and run.
**Decision.** Local-first inference via Ollama; any external provider (e.g. Gemini free tier) is an
*optional* provider behind an interface, never a hard dependency.
**Rationale.** No API keys, credit cards, subscriptions or cloud bills; keeps the project accessible
and self-contained. Paid observability/eval SaaS is avoided in favour of local tracing.

## 2026-12-14 — Single shared HTTP client via FastAPI lifespan

**Context.** Phase 1 created a new `httpx.AsyncClient` per call (audit finding).
**Decision.** Create one `httpx.AsyncClient` in the FastAPI lifespan, close it on shutdown, and share
it with the Ollama service and health checks (dependency injection). Per-request timeouts still apply.
**Rationale.** Reuses the connection pool, centralises limits/timeout configuration, and gives future
Postgres/Qdrant/Redis clients a single, obvious lifecycle location. Transient clients remain available
for tests/scripts that call the service functions directly.

## 2026-12-14 — Embedding dimension is an explicit, validated contract

**Context.** A vector-width mismatch between the embedding model and the Qdrant collection silently
breaks upserts.
**Decision.** Expose `OLLAMA_EMBED_DIM` (default 768 for `nomic-embed-text`) in settings and validate
every embedding response against it; raise `OllamaError` on mismatch.
**Rationale.** Fails loudly and early, and gives Phase 2 a single source of truth for collection sizing.

## 2026-12-14 — Next.js 16.5.1 kept (no downgrade)

**Context.** The plan specified Next.js 15, but `create-next-app@latest` installed 16.5.1 and the code
was written against it (`LayoutProps<"/">`, `cacheComponents`, Turbopack CSS rules).
**Decision.** Keep 16.5.1; update documentation to match.
**Rationale.** The app is internally consistent and has no compatibility defect; a downgrade would
break Next-16-only APIs for no benefit.

## 2026-12-14 — Embedding contract confirmed at 768 (Task 005)

**Context.** The `OLLAMA_EMBED_DIM=768` contract (above) was asserted but not yet checked against the
real model.
**Decision.** Keep 768. `nomic-embed-text` was installed and a live embedding returned exactly 768
finite floats (L2 norm ≈ 1.0); a 768-dim Cosine Qdrant collection accepted it and self-scored 1.0.
**Rationale.** The contract now rests on a real measurement, so Phase 2 can size the Qdrant collection
at 768 without a follow-up migration.

## 2026-12-27 — Two engineering tracks; model work runs in free cloud notebooks

**Context.** The project has two distinct goals: building the product (RAG, agents, backend,
deployment) and understanding the model layer (training, fine-tuning, quantisation). The local
machine tops out at a GTX 1650 with 4 GB VRAM, so real training is not feasible locally.

**Decision.** Maintain two parallel tracks, documented in `README.md` and `docs/ROADMAP.md`:
**Track A — AI application engineering** (the phased roadmap) and **Track B — AI model engineering**
(PyTorch/Transformers, datasets, training fundamentals, LoRA/QLoRA, evaluation, quantisation), run in
portable, free notebooks on Google Colab and Kaggle.

**Rationale.** Keeps the product roadmap focused while giving model work a home that does not depend
on local GPU capacity or on paid/quota-limited services. Consistent with the "no paid APIs or
services" and "small local models preferred" decisions, and keeps Track B portable and reproducible
across machines.

## 2026-12-27 — Qdrant accessed over its REST API (no SDK dependency) — Task 008

**Context.** Phase 2 needs a Qdrant client. Two options were considered: (A) a thin REST client over
the existing shared `httpx.AsyncClient`, or (B) add the `qdrant-client` SDK (a new dependency
requiring explicit approval).
**Decision.** Option A. `app/services/qdrant.py` speaks Qdrant's HTTP/JSON API directly and borrows
the lifespan-managed `httpx.AsyncClient`; no third-party Qdrant package is added.
**Rationale.** Zero new dependencies (satisfies the dependency rules and needs no approval), one
connection-pool and one lifecycle location (consistent with the Ollama service), and full control
over the small set of operations needed. The SDK can be reconsidered later if advanced features
(gRPC, complex filtering) justify it — it would be an explicit, recorded decision.

## 2026-12-27 — Vector storage service boundary and collection defaults — Task 008

**Context.** Embedding (Ollama) and vector storage (Qdrant) must compose without duplicating logic,
and route handlers must stay thin.
**Decision.** Introduce `app/services/vector_store.py::VectorStore`, which owns *only* the join
between `generate_embedding()` and the Qdrant client (`upsert_text`, `search`, `retrieve`, `delete`).
The collection is created idempotently at startup, sized from `OLLAMA_EMBED_DIM` (**768**) with
**Cosine** distance, and named by the configurable `QDRANT_COLLECTION` (default `agentforge_chunks`).
Collection bootstrap is best-effort: a Qdrant outage logs a warning and does not stop the API.
**Rationale.** Keeps storage logic out of routers, reuses the single embedding implementation, and
ties collection width to the already-validated dimension contract so a silent mismatch cannot occur.
Best-effort startup keeps the API usable (`/health` and Ollama routes) when Qdrant is down, while
vector endpoints fail cleanly with 503.

## 2026-12-27 — Dependency-free word-packing chunker and an ingestion service boundary — Task 009

**Context.** The first ingestion step needs to split text into chunks before embedding. Options for the
splitter: (A) add a framework splitter (LangChain `RecursiveCharacterTextSplitter`), or (B) write a
small, dependency-free chunker. The ingestion flow also needs a place to live that is above
`VectorStore` but below the HTTP layer.
**Decision.** Option B: `app/services/chunking.py` exposes a pure `chunk_text(text, *, chunk_size,
overlap)` implemented with only the standard library — no LangChain, no new dependency. Size/overlap
come from `Settings` (`CHUNK_SIZE` default 800, `CHUNK_OVERLAP` default 100) with a validator rejecting
`overlap >= size`. Document ingestion lives in `app/services/ingestion.py::IngestionService`, which
chunks, embeds and stores each chunk through the existing `VectorStore` (single embed implementation),
attaches reserved payload keys (`document_id`, `chunk_index`, `chunk_count`, `text`) that override caller
metadata, and **rolls back** the chunks it stored if embedding/storage fails mid-document.
Document-level delete is a Qdrant payload filter (`must: document_id == "..."`), exposed as
`VectorStore.delete_by_metadata` and counted first because Qdrant's delete call reports completion, not
an affected count. Routers stay thin and delegate to the service.
**Rationale.** Keeps the dependency surface minimal and the behaviour fully testable as a pure function
(aligned with "prefer the standard library", "do not add LangChain until the phase that requires it", and
"routers stay thin"). Word-packing with carried-over overlap gives stable, overlapping, source-ordered
chunks without a tokenizer dependency. The rollback keeps a failed ingest from leaving a partially
stored, undeletable-by-index document. Counting before delete avoids reporting a fabricated number.

## 2026-12-27 — Grounded RAG prompt, chunk-derived citations, and a retrieval/generation split — Task 010

**Context.** The answering half of the loop was missing: retrieval existed (`/vector/search`) but there was
no prompt assembly or generation. Two things needed deciding: (A) how the retrieved context is turned into
a prompt and an answer, and (B) where the seam between retrieval and generation sits so each is testable
and HTTP handlers stay thin.
**Decision.**
- **Retrieval and generation are separate services.** `app/services/retrieval.py::RetrievalService` embeds
  the question (reusing `VectorStore`/`generate_embedding` — no duplicated embedding logic) and returns
  typed `RetrievedChunk` records (text, document id, chunk index, score, caller metadata); it does **no**
  generation. `app/services/rag.py::RagService` composes it with the existing `generate_response` and owns
  prompt-building and citations. `app/routers/chat.py` only validates input and shapes the response.
- **A controlled, numbered prompt plus a strict system instruction.** `build_prompt` numbers the passages
  (`[i] document_id=… chunk_index=…` + text) and the `SYSTEM_PROMPT` instructs the model to answer **only**
  from the supplied context, to state clearly when the context is insufficient, and never to invent facts
  or sources. `RAG_TEMPERATURE` defaults to **0.0** for deterministic, extractive answers.
- **Citations are built from the retrieved chunks, never the model.** `RagAnswer.sources` are `Citation`
  objects derived from the actual `RetrievedChunk`s (document id, chunk index, score, point id, metadata),
  so the API can never surface a fabricated source.
- **No-context short-circuit.** When retrieval returns nothing, the model is not called: a fixed
  `NO_CONTEXT_ANSWER` is returned with an empty `sources` list (cheaper, and cannot hallucinate).
- **Shared filter helper moved to the lower layer.** `match_filter(key, value)` now lives in
  `app/services/qdrant.py` (was a private static method) and `DOCUMENT_ID_KEY` in
  `app/services/vector_store.py` (was in `ingestion.py`); `VectorStore.search` gained a `document_id`
  filter and `QdrantClient.search` an optional `query_filter`. This lets retrieval reuse one filter shape
  and the one payload convention without an import cycle.
**Rationale.** Separating retrieval from generation keeps each concern unit-testable (retrieval needs only
embed + search mocks; RAG needs a chat mock) and keeps routers thin, consistent with the Task 008/009
boundaries. A numbered, delimited context with a strict system prompt is the standard, dependency-free way
to ground a small local model and to make "insufficient context" a first-class outcome. Deriving citations
from retrieved chunks — rather than asking the model to cite — makes fabricated citations structurally
impossible. The helper move removes duplication of the filter shape and the `document_id` convention
without adding a dependency.

## 2026-12-27 — `python-multipart` added for file uploads — Task 011

**Context.** The first real ingestion *source* — a user uploading a text-like file — needs a
`multipart/form-data` endpoint. FastAPI/Starlette parse multipart bodies through `python-multipart`, which
was not installed; a multipart route fails at import without it. `AGENTS.md` §9 requires an explicit,
recorded decision for any new dependency.

**Decision.** Add **`python-multipart>=0.0.9,<1.0`** to `services/api/pyproject.toml` (and install it) as
the *only* new dependency for Task 011, with the owner's explicit authorisation. No other dependency was
added. The upload is validated and decoded by plain-Python code (`app/services/uploads.py`); only the
multipart *parsing* is delegated to the library.

**Rationale.** Multipart parsing is a framework requirement, not a feature choice — FastAPI/Starlette
cannot accept file uploads without it, and re-implementing a hardened multipart parser by hand would be
less safe and more code. The arms-length alternative (base64-encoding file bytes into a JSON body) was
rejected: it dodges the standard upload contract (`Content-Type: multipart/form-data`), inflates payloads
by ~33%, and diverges from what the planned ARQ/Redis job queue and any browser client will send. Keeping
the constraint range-pinned and recorded here satisfies the dependency rule with a single, well-justified
addition.

## 2026-12-27 — Fail-closed upload validation in a dedicated, HTTP-agnostic helper — Task 011

**Context.** An uploaded file is untrusted external input. `AGENTS.md` §7 requires upload **size + MIME
allowlist** validation and a fail-closed, default-deny posture; validation must happen *before* any
embedding or storage so a rejected upload cannot leave a partial document in Qdrant.

**Decision.** Add `app/services/uploads.py` with `extract_text(data, content_type, settings)` — a small,
pure helper that enforces the policy in one place and raises a typed `UploadError` carrying the HTTP
status (413 oversize, 415 unsupported/missing media type, 422 empty/undecodable). The module stays
**HTTP-agnostic** (no FastAPI import); `app/main.py` registers a single `UploadError` handler that turns it
into the right 4xx JSON. The policy lives in `Settings` (`UPLOAD_MAX_BYTES` default **2 000 000**;
`UPLOAD_ALLOWED_MIME` default `text/plain,text/markdown,text/csv`), and a validator rejects an empty
allowlist. Only *text-like* formats are accepted; PDF/DOCX are a separate, approval-gated task.

**Rationale.** One funnel for the policy keeps routers thin and the behaviour unit-testable without a live
server, consistent with the Task 008/009/010 service boundaries. Failing closed *before* embedding means an
oversize or wrong-typed file costs nothing and writes nothing. Carrying the status on `UploadError` keeps
the HTTP concern in the HTTP layer while giving the caller a precise, actionable 4xx. Restricting to
text-like MIME types avoids adding a PDF/DOCX parser dependency and matches the roadmap's "text first" order.

## 2026-12-27 — Enforce the upload size limit by bounded chunked reading — Task 011 review

**Context.** A security review of Task 011 found that the size limit was enforced **after** buffering: the
route called `await file.read()` (a full in-memory copy of the upload) and only then compared the length to
`UPLOAD_MAX_BYTES`. An oversized (or malicious) upload could therefore exhaust memory before the 413 — a
resource-exhaustion risk on an unauthenticated endpoint.

**Decision.** Add `read_bounded(reader, *, max_bytes, chunk_size=UPLOAD_CHUNK_SIZE)` to
`app/services/uploads.py`. It pulls the upload in fixed 64 KiB chunks and raises `UploadError(413)` as soon
as the running total exceeds `max_bytes`, so the body is never fully buffered. To keep the module
HTTP-agnostic, the reader is typed with a tiny local `AsyncByteReader` `Protocol` (`async def read(size)`)
instead of importing `UploadFile`. `extract_text` keeps its own size check as defence in depth. No new
dependency, no API/response change.

**Rationale.** Bounding the read is the minimal, dependency-free way to make the configured limit actually
protect the server: the endpoint's memory use becomes ≤ `UPLOAD_MAX_BYTES` regardless of upload size, and
rejection still happens before any embedding or Qdrant write. A `Protocol` keeps the HTTP-agnostic boundary
intact and the helper trivially testable without a live server. Starlette's multipart parser still spools
the whole body to a temp file before the route runs (its `max_part_size` caps form fields, not file parts),
so a truly early rejection would need a `Content-Length` pre-check / ASGI middleware or a server-level body
limit — deliberately **out of scope** for this focused fix and recorded as a residual limitation in
`docs/TASK_011_REPORT.md` §11.

## 2026-12-27 — SSRF guard by resolving and validating every address; bounded manual redirects — Task 012

**Context.** The second ingestion *source* fetches a user-supplied **URL** — untrusted input that can be
aimed at internal services (`http://127.0.0.1/`), the cloud metadata endpoint
(`http://169.254.169.254/…`) or a private host, and can be disguised with DNS rebinding (a hostname that
resolves to a public IP at validation time and a private one at request time) or with a redirect to a
prohibited target. `AGENTS.md` §7 requires an **SSRF guard before fetch**; the task explicitly forbids
relying on string matching or hostname checks alone. This needs a policy — on the guard, on redirects and
on the parsing dependency — without adding one.
**Decision.**
- **Guard is address-based, not string-based.** `app/services/url_fetch.py::validate_url` allows only the
  configured schemes (`FETCH_ALLOWED_SCHEMES`, default `http,https`), rejects URLs with embedded
  credentials, rejects known-bad hostnames (`localhost`, `*.localhost`, `metadata.google.internal`, …),
  then **resolves the hostname (`asyncio.getaddrinfo`) and validates every returned address**; the URL is
  rejected if **any** address is not public. `is_public_address` parses the literal with `ipaddress`,
  unwraps IPv4-mapped IPv6 (`::ffff:127.0.0.1`), and explicitly rejects private/loopback/link-local/
  multicast/reserved/unspecified ranges before requiring `is_global` (a bare `is_global` check is
  insufficient — it accepts IPv4 multicast on Python 3.12).
- **Redirects are disabled and revalidated hop-by-hop.** The shared client is called with
  `follow_redirects=False`; each `Location` is resolved via `urljoin` and re-run through the same guard,
  bounded by `FETCH_MAX_REDIRECTS` (default 5). A redirect to a prohibited address is a 400 and is never
  followed.
- **Fetch limits and extraction without a new dependency.** The body is streamed (`client.stream` +
  `aiter_bytes` with a running-total check) and rejected with **413** as soon as it exceeds
  `FETCH_MAX_BYTES` (default **2 000 000**) — never fully buffered. Only `FETCH_ALLOWED_MIME` text types
  are accepted (**415**); decoding falls back safely (**422** on empty/undecodable). HTML → text uses the
  standard-library `html.parser.HTMLParser` (skipping `script`/`style`/`noscript`/`template`/`head`/`svg`).
  Timeouts come from `FETCH_TIMEOUT_SECONDS` (default 10). Typed `FetchError` carries the HTTP status; a
  single handler in `main.py` maps it, keeping the HTTP concern in the HTTP layer.
- **Test seam.** DNS is injected as a `Resolver` callable (default `resolve_host`) and the HTTP client is
  a `MockTransport`, so the guard and the fetch are exercised with **no live network or DNS**.
**Rationale.** Validating the resolved addresses — rather than the URL string — is the only way to catch
rebinding-style and numeric-encoding tricks, and rejecting on **any** non-public address is the
fail-closed choice. Disabling auto-redirects and revalidating each hop removes the common "redirect
straight to `169.254.169.254`" bypass. Streaming the body behind a hard cap makes the size limit actually
protect memory, mirroring the Task 011 upload fix. Reusing the existing `httpx` client and the standard
library keeps the dependency surface at zero, consistent with the "prefer the standard library" rule.
**Residual limitation (recorded, not solved):** the validation resolve and httpx's own connect-time
resolve are separate, so a determined TOCTOU/rebinding window remains; a full fix needs connection
pinning to the validated IP or an egress proxy — out of scope here and documented in
`docs/TASK_012_REPORT.md`.

## 2026-12-27 — Pin the URL-fetch connection to the validated IP — Task 012 security review

**Context.** A security review of Task 012 confirmed the DNS-rebinding TOCTOU was real: `validate_url`
resolved the hostname and validated every address, but the returned `ResolvedURL` was **discarded** and
`fetch_text` handed the *hostname* to `httpx`, which performs its **own** DNS lookup at connect time
(httpcore's `connect_tcp(host=self._origin.host, …)`). A hostname that resolved publicly at validation
could therefore resolve to `127.0.0.1`/`169.254.169.254` at connect. The review asked whether the
validated IP could be pinned while preserving the `Host` header, TLS certificate verification, TLS SNI,
pooling behaviour and redirect validation.

**Decision.** Pin the connect target to the validated IP using only httpx's **public** API:
- `app/services/url_fetch.py::_pinned_target(resolved)` builds the request URL with the **first validated
  address** as its host (IPv6 bracketed), a non-default port preserved. Because the host is an IP literal
  the transport performs no further DNS lookup — closing the rebinding window.
- The original hostname is preserved as the **`Host`** header (with port) and, for HTTPS, as the
  **`sni_hostname` request extension** (honoured by httpcore: `server_hostname = sni_hostname or
  origin_host`). TLS SNI and certificate hostname verification therefore target the hostname, not the IP;
  **TLS is never weakened** and no certificate validation is disabled.
- Redirects are unchanged: each `Location` is still re-resolved and re-validated before the next pinned
  request, so redirect validation keeps working.
- A **dedicated, non-keep-alive** fetch client (`app/clients.py::create_fetch_client`, wired in
  `app/main.py` lifespan; injected via `get_fetch_client` → `FetchClientDep` in
  `app/routers/documents.py`) is used for URL fetches. Because the pool would otherwise be keyed by IP,
  two hostnames that share an IP must never reuse one another's TLS connection; disabling keep-alive
  prevents that. The shared Ollama/Qdrant client is untouched, so its pooling is preserved.
- **Tests.** New unit/API regression tests assert the request reaches the validated public IP
  with the hostname as `Host`/SNI, and that a hostname resolving public-then-private still connects only
  to the validated public address (exactly one DNS lookup).

**Rationale.** Pinning the IP is the only way to actually close the TOCTOU; doing it with public API
(URL host + `Host` header + `sni_hostname` extension) avoids a fragile custom transport that would need
httpcore private internals or a re-implementation of httpx's transport. Keeping TLS verification and SNI
on the hostname preserves correct certificate validation. Isolating the fetch client to a non-keep-alive
instance avoids a cross-host TLS-reuse hazard while leaving application pooling intact. A fully
pooling-preserving pin (connect-layer override) would require private internals and was deliberately not
taken; an egress proxy remains the strongest production posture.

**Cross-references / follow-ups.** Supersedes the "residual limitation (recorded, not solved)" note in
the Task 012 entry above. **Git caveat discovered during this review (unrelated to Task 012):** the
working tree still contains the Task 012 change set on top of `c9fe25d` — nothing was committed or
pushed by this review.

## 2026-12-27 — GitHub repository ingestion reuses the SSRF guard with an approved-host allowlist — Task 013

**Context.** The third ingestion *source* is a **GitHub repository** — a far larger and more varied input
than a single URL or file. A repository reference is untrusted (it names a host and a path), the
repository content is untrusted (arbitrary files, possible binaries and symlinks), and the a-priori
suspicion is that a naive fetcher would either re-implement SSRF protection or introduce a crawler/clone
with unbounded resource use. `AGENTS.md` §7 requires external-input validation and a default-deny posture;
the task forbids building a crawler or cloning arbitrary repositories without strict limits, requires no
mandatory token for public repos, and forbids new dependencies.

**Decision.**
- **Reuse the existing guard; do not build a second one.** `app/services/github_fetch.py` performs every
  HTTP request through `url_fetch.validate_url` + `url_fetch.pinned_target` + `url_fetch.read_limited`
  (the Module III guard), so GitHub fetches inherit the same scheme/credential/address validation,
  IP-connection pinning (DNS-rebinding TOCTOU closed) and streaming size cap as `POST /documents/url`.
  To share code without touching the public `fetch_text`, two Task 012 helpers were promoted from private
  to public names (`_pinned_target` → `pinned_target`, `_read_limited` → `read_limited`) — a rename, not
  a behaviour change.
- **Approved hosts only.** The only hosts ever contacted are the configured `github_api_base`
  (`api.github.com`) and `github_raw_base` (`raw.githubusercontent.com`); a parsed reference must be
  exactly the `github.com` web host, and every request URL's host must be in the allowed set. The user
  never chooses the host that is actually fetched.
- **Immutable refs and an explicit file tree, not a crawler.** The ref is resolved to a **commit SHA**
  (`/repos/{o}/{r}/commits/{ref}`), the recursive tree is read once
  (`/repos/{o}/{r}/git/trees/{sha}?recursive=1`), and raw bodies are fetched from
  `raw.githubusercontent.com/{o}/{r}/{sha}/{path}`. No recursive crawl, no tarball/`codeload` download, no
  clone. Only regular-file blobs (`mode` `100644`/`100755`) are considered — symlinks (`120000`) and
  submodules (`160000`) are skipped; `.git` history is never present in a git tree anyway.
- **Fail-closed selection and hard caps.** A text/code **extension allowlist** plus an
  excluded-directory denylist and a lockfile denylist bound what is read; `GITHUB_MAX_FILES`,
  `GITHUB_MAX_FILE_BYTES`, `GITHUB_MAX_TOTAL_BYTES` and `GITHUB_API_MAX_BYTES` bound how much. Unsafe/
  absolute/backslash paths are rejected. Per-file oversize/binary/empty is a **skip** with a reason, not a
  fatal error, so a partial repository ingestion is reported honestly (`files_processed` / `files_skipped`
  / `files_failed` + per-file lists).
- **Deterministic, repository-scoped per-file identity with failure-safe replace-on-reingest (latest-state
  identity).** Each file is its own document with id `<prefix>:<owner>/<repo>:<path>` (prefix = caller
  `document_id`, else `github`) — the repository identity is part of the id, so two repositories ingested
  under the same caller prefix cannot collide and files never mix under a single id. The id deliberately
  **excludes the commit SHA**: a newer commit's version of a file targets the *same* id and **replaces** the
  earlier content instead of accumulating a second, stale copy, while the commit that produced the current
  content is recorded in metadata (`repository_commit`). This is the "latest-state" identity model — AgentForge
  is a knowledge base over a repository's *current* content, so a search should return a file once, not one
  stale hit per historical commit, and the id stays readable for `DELETE /documents/{id}`. Re-ingesting the
  same repo/ref **replaces** a file's earlier chunks instead of duplicating them, and the replacement is
  **failure-safe** (`IngestionService.replace_document`): the old chunk ids are snapshotted, the new content
  is written under the same id, and only the superseded ids are deleted, so a failed embed/store never
  destroys the previously valid document.
- **Removed/renamed files are pruned after a complete listing.** Latest-state identity keeps exactly one
  document per source path, so a newer commit that removes or renames a file would otherwise leave the
  earlier file's chunks behind as stale, duplicated results. After the per-file loop the route calls
  `IngestionService.prune_stale_documents` (over the new `QdrantClient.scroll` / `VectorStore.list_by_metadata`)
  to delete the repository's documents whose `file_path` is no longer in the listing. Pruning runs **only for a
  complete listing** (never when `limit_reached`, i.e. the local file-count cap was hit, and a truncated tree
  already fails with 502), is scoped to the exact repository (`repository_url`) and to the ingested subpath
  (`scope_prefix`), and never touches paths that are still present — so a file that failed to re-ingest keeps
  its previous version. It is best-effort: a Qdrant failure is logged and never fails an otherwise-successful
  request. (Rejected the alternative "immutable snapshot identity" — commit SHA in the id, one retained version
  per commit — because it would need a retention/pruning policy, versioned collections and version-aware
  retrieval, none of which the current product has.)
- **A truncated recursive tree is refused, not ingested.** If GitHub reports the recursive tree as
  `truncated` (repository too large to list completely) the request fails with **502** rather than silently
  ingesting an incomplete repository; the local `GITHUB_MAX_FILES` cap is still surfaced via
  `limit_reached`/`files_excluded`.
- **Authoritative provenance metadata.** `source_type`, `repository_url`, `repository_owner`,
  `repository_name`, `repository_ref`, `repository_commit` and `file_path` are written by the service on
  top of any caller metadata, so a caller cannot spoof provenance.
- **Optional, secret token.** `github_token` is a `SecretStr` (default `None`); public repositories need
  none. It is sent only as an `Authorization` header and never logged. Rate-limit (`403`/`429` with
  `x-ratelimit-remaining: 0`) surfaces as **503**; a missing repo/ref as **404**; other upstream failures
  as **502**.
- **No new dependency.** The implementation uses the standard library (`re`, `json`, `urllib.parse`,
  `dataclasses`) plus the existing `httpx` client and the existing `url_fetch`/`decode_body` helpers.

**Rationale.** Reusing the Task 012 guard is the only way to keep one SSRF implementation (and its
rebinding fix) rather than two that can drift; restricting to GitHub's own API/raw hosts removes the
"user points us at an arbitrary host" class entirely, which is why a host allowlist — not just the
address guard — is the primary control. Resolving to an immutable commit SHA makes every raw URL
reproducible and immune to a branch moving between listing and fetching. An explicit tree listing (rather
than a crawl or archive download) is the smallest, most auditable way to enumerate a repository, and the
file-count/size caps make the endpoint's cost bounded and predictable on this hardware. Per-file document
ids with replace-on-reingest give idempotent re-ingestion and clean per-file deletion without inventing a
new identity scheme. A typed, status-carrying `GitHubError` keeps the HTTP concern in the HTTP layer,
consistent with `UploadError`/`FetchError`.

**Residual limitations (recorded, not solved).** The endpoint ingests a repository **synchronously in one
request** (no batching/background job) and up to `GITHUB_MAX_FILES` files, so a repository with more files
than the cap is dropped at the cap (`limit_reached`/`files_excluded`) rather than streamed; a tree GitHub
itself cannot list completely is refused (502). The
unauthenticated API is rate-limited to ~60 requests/hour, so larger repositories may need `GITHUB_TOKEN`.
Only text/code files by extension are ingested (no language-aware parsing), and only the **first**
validated address is used for pinning.

## 2026-12-27 — Liveness vs readiness, and a Qdrant readiness probe — Task 014

**Context.** `/health/ready` claimed to report whether the API was ready for normal operation but probed
**Ollama only**, even though every vector/document/chat path also needs Qdrant. A Qdrant outage was
discovered only when a user request failed with 503. A `QdrantClient.is_ready()` probe already existed
(GET `/readyz`, unit-tested in Task 008) but was never wired into the health route.
**Decision.** Keep two distinct probes and give each one job: `GET /health` is **liveness** — it reports
only that the process is up, never contacts a dependency, and always returns 200. `GET /health/ready` is
**readiness** — it checks every dependency the API needs (Ollama *and* Qdrant), reports a per-dependency
status under `checks` (`{"ollama": "ok"|"unreachable", "qdrant": "ok"|"unavailable"}`), and returns 503 if
any is unavailable. The Qdrant check **reuses** `QdrantClient.is_ready()` rather than duplicating probe
logic; `is_ready` gained an optional `timeout` so the probe is bounded (`READINESS_TIMEOUT_SECONDS = 5.0`),
and it never raises (transport failure/timeout/non-success → not ready). The checks run through the
lifespan-managed shared HTTP client and Qdrant client (FastAPI dependency injection), so a probe opens no
new connection pool and tests can inject a mock transport.
**Rationale.** Conflating the two probes is a classic reliability bug: a liveness probe that failed because
a *dependency* was down would make an orchestrator kill and restart a perfectly healthy process, and a
readiness probe that ignored a required dependency would route traffic to an instance that cannot serve it.
Reporting each dependency separately lets an operator see *which* one is down without guessing. Reusing
`is_ready` keeps a single definition of "Qdrant is ready" (one place to change `/readyz`), and bounding each
check with an explicit timeout means a hung dependency degrades readiness promptly instead of hanging it
forever. Postgres and Redis are intentionally not checked yet because their clients do not exist — a
documented gap, to be closed when those clients land (Phase 2).

## 2026-12-27 — ARQ + Redis added for background ingestion jobs — Task 015

**Context.** Ingestion is slow and, for a GitHub repository, can hold an HTTP request open while it
fetches and embeds many files. The queue was on the approved stack (`AGENTS.md` §3: "Redis · ARQ") but
had no client; adding one is a **new dependency** that `AGENTS.md` §9 requires to be explicitly approved
and recorded. The owner approved exactly two: `arq` and `redis`.

**Decision.** Add **`arq>=0.26,<1.0`** (the async job queue) and **`redis>=5.0,<6.0`** (ARQ's own
transport client) to `services/api/pyproject.toml` — the **only** new dependencies for Task 015. ARQ
runs jobs on the **already-running Redis 7** container; no new infrastructure and no other dependency
(Celery/RQ/Dramatiq/Kafka were rejected).

**Rationale.** ARQ is async-native and fits FastAPI's event loop with a single small worker process —
the least-ops choice for a one-developer project on this hardware, consistent with the earlier
"Redis + ARQ for background jobs" decision (now implemented rather than planned). Celery's
broker+worker+beat topology and RQ/Dramatiq's sync-centric models add complexity the project does not
need. Range-pinning both dependencies keeps the surface minimal and recorded.

## 2026-12-27 — Async ingestion is an additional path; a dedicated worker reuses the existing services — Task 015

**Context.** Ingestion had to become asynchronous without disturbing the synchronous `/documents/*`
endpoints or duplicating ingestion logic, and with a Redis usage that stays safe (small job arguments,
no credentials, no huge payloads) on an unauthenticated API.

**Decision.**
- **Additional path, not a replacement.** The synchronous endpoints and their tests are unchanged. A
  new `POST /jobs/ingest/url` and `POST /jobs/ingest/github` (202 + job id) and `GET /jobs/{job_id}`
  sit beside them, reusing the same services.
- **A dedicated ARQ worker** (`app/worker.py`) consumes jobs from a namespaced queue
  (`agentforge:jobs`). The job-function names and the queue name live in `app/services/queue.py` so the
  API and the worker share one definition. Worker clients (HTTP, fetch, Qdrant, `IngestionService`) are
  built once in `on_startup` and closed in `on_shutdown`, never per job.
- **Shared compositions, no duplication.** `app/services/ingest_tasks.py` holds the URL/GitHub
  "fetch behind the SSRF guard, then ingest" composition used by **both** the synchronous routes and
  the worker, so SSRF guarding, file selection, deterministic ids and failure-safe replacement are
  defined once.
- **Small, credential-free job arguments.** Only the source reference, an optional id and small
  metadata travel through Redis; **uploaded file bytes are never enqueued** (uploads stay synchronous),
  so no unbounded temp state and no large payloads. No token/credential is ever a job argument.
- **Deterministic deduplicated job ids.** The id is `f"{function}:{sha256(canonical args)}"`, so
  re-submitting an identical request reuses the existing job (ARQ refuses a duplicate id) instead of
  ingesting twice, and the id is a hash so no URL/token value is exposed.
- **Sanitised status.** `get_job_status` maps ARQ states to `queued`/`running`/`complete`/`failed`/
  `not_found` and never returns a traceback or raw exception (only a controlled reason), keeping
  upstream detail out of client responses.
- **Retry semantics.** Permanent validation failures return a controlled failed result and are **not**
  retried; transient failures (dependent service down, upstream `5xx`) raise `arq.Retry` with a bounded
  backoff up to `job_max_tries`; unexpected exceptions are left to fail without retry. Delivery is
  documented as **at-least-once**, not exactly-once.
- **Readiness gains a Redis check** but readiness deliberately verifies only that Redis is **reachable**
  (jobs can be enqueued), **not** that a worker is alive.

**Rationale.** Keeping the queue as an additive path preserves all existing behaviour (and its tests)
while giving slow sources a non-blocking route. One worker with a small concurrency on a 4 GB-VRAM
machine avoids competing embeddings. Sharing the compositions via `ingest_tasks` is the only way to
guarantee that a background ingest and an inline ingest cannot diverge. Deterministic ids + failure-safe
replacement make "submit the same thing twice" and "retry a transient failure" both converge on a
single correct document, which is what lets the design stay honest about at-least-once delivery. A
sanitised status view is required because job state is exposed to an unauthenticated client.

## 2026-12-27 — Redis URL uses 127.0.0.1, not localhost (Windows IPv6) — Task 015

**Context.** During the live Task 015 check, `redis://localhost:6379/0` **timed out** even though Redis
was healthy, while `redis://127.0.0.1:6379/0` connected immediately. Root cause on this Windows dev
machine: `localhost` resolves to `::1` first (`socket.getaddrinfo` returns the AF_INET6 entry first),
but the Redis Docker container is bound **only** to the IPv4 loopback (`127.0.0.1:6379`), and the
IPv6 connect to `::1` hangs rather than failing fast.

**Decision.** Default `redis_url` and both `.env` examples use `redis://127.0.0.1:6379/0`, with an
explanatory comment. `_validate_redis` still accepts `redis://`/`rediss://`.

**Rationale.** The infra ports are bound to `127.0.0.1` (AGENTS.md §7); matching that in the client
URL is the only way the documented Windows dev workflow connects to Redis out of the box. This is a
real environment constraint, not a code defect, so it is fixed at the default rather than worked
around at call sites.

## 2026-12-27 — A zero-progress GitHub job is transient, not "complete" — Task 015 review

**Context.** The shared GitHub composition (`ingest_github_source`) records per-file embed/store
failures in the summary's `failed` list rather than raising, so a whole-repository run reports
`files_processed` / `files_failed` counts. Under a total Ollama/Qdrant outage every file fails, so the
job previously returned `{"status": "complete", "files_processed": 0, ...}` — a false success (nothing
was ingested) that ARQ, seeing a normal return, would never retry.

**Decision.** `app/worker.py::ingest_github` raises `arq.Retry` when `files_processed == 0` **and**
`files_failed > 0`, treating a zero-progress repository run as a transient whole-job failure. A run
that ingested at least one file still returns `complete` (a single bad file is not fatal), and a run
with no selected files (0 processed, 0 failed) also stays `complete`.

**Rationale.** Swallowing the per-file errors is what keeps one bad file from failing the job, but it
also hides a systemic dependency outage. Retrying the whole job is safe because per-file ingestion is
idempotent (deterministic, commit-free ids + failure-safe replacement), so a retry converges on the
same documents, and the retry is bounded by `job_max_tries`. This keeps "complete" honest: it now
means at least one file was ingested.

## 2026-12-27 — A configurable relevance floor in the RAG retrieval path — Task 018

**Context.** A RAG retrieval-quality audit found that the retrieval stage had **no relevance gate**:
`RetrievalService` returned the `top_k` nearest chunks unconditionally and `RagService.answer` only
short-circuited to the honest `NO_CONTEXT_ANSWER` when the result list was **empty**. Because a
non-empty collection always yields `top_k` nearest neighbours, a question about something *not* in the
knowledge base still returned chunks (however weakly related) and the chat model was invoked and
instructed to answer from them — so the "insufficient context" outcome was effectively unreachable for
any populated collection, and weakly-grounded answers could be produced from noise. A deterministic
evaluation (`tests/test_retrieval_quality.py`) reproduced this: an unrelated question
("How do I bake sourdough bread?") returned three weak hits (0.14 / 0.09 / 0.05), the model was called
and the response carried sources.

**Decision.** Add a single, minimal relevance floor to the RAG retrieval path:
- New setting `rag_min_score` (`RAG_MIN_SCORE`, `ge=0.0, le=1.0`), **default `0.3`**.
- `RetrievalService.retrieve` drops any chunk whose cosine similarity is **below** the floor
  (`_apply_relevance_floor`); a floor of `0.0` disables the filter and returns every retrieved chunk
  (the pre-Task-018 behaviour).
- No new dependency, no API/contract change, no change to `QdrantClient`/`VectorStore` (the filter is
  applied in the retrieval service, not pushed into the Qdrant request), and the citation structure and
  the `/chat/ask` request/response shapes are unchanged.
- Because `RagService` already short-circuits on an empty chunk list, a question whose hits are all
  below the floor now yields `NO_CONTEXT_ANSWER` with no model call — the floor **and** the improved
  insufficient-context decision are the same one-line change.

**Rationale.** The floor is the smallest change that makes the honest "insufficient context" outcome
reachable and stops noise from grounding answers. Applying it in `RetrievalService` (not in
`QdrantClient.search`) keeps the Qdrant layer a thin, unopinionated transport and makes the behaviour
deterministically unit-testable with a mock store. The default `0.3` is deliberately **conservative** —
a noise floor, not an aggressive cut — because `nomic-embed-text` similarity depends on the corpus;
the live RAG round-trip (real scores clear 0.3) confirms genuine retrieval is not regressed, and the
value is tunable (or disabled with `0.0`) per deployment. A non-zero default was chosen over a
disabled-by-default knob so that the improvement is actually shipped, while every existing test (whose
scores sit above the floor) still passes unchanged.

**Investigations deliberately *not* acted on (no live defect found).** *Duplicate/overlapping chunk
filtering:* overlapping chunks (`CHUNK_OVERLAP=100`) share text but are distinct points, and the
ingestion paths use deterministic ids so a query cannot return the same point twice — no de-duplication
was added because no duplication was observed. *Context ordering:* chunks already arrive in
descending-score order and `build_prompt` preserves it, so the most relevant passage is already first.
*Retrieval metadata / citation accuracy:* citations are derived from the retrieved chunks and preserve
`document_id`, `chunk_index`, `score`, `point_id` and caller metadata accurately — no change needed.

**Remaining limitation (recorded).** The default `0.3` is a heuristic, not a calibrated per-corpus
threshold; retrieval is still dense-only (no hybrid keyword leg) and non-reranked, and a genuinely
relevant chunk scoring just below the floor would be dropped. See `docs/TASK_018_REPORT.md`.

## 2026-12-27 — SQLAlchemy 2.0 async ORM + asyncpg for the PostgreSQL metadata store — Task 019

**Context.** The `2026-12-14 — PostgreSQL for relational metadata` decision chose PostgreSQL 16 for
relational metadata, but no client existed: document metadata lived only in Qdrant payloads and job
state only in Redis (volatile). Task 019 adds the first PostgreSQL metadata foundation, which requires
a database dependency. `AGENTS.md` §9 makes any new dependency require explicit justification here.
The backend is fully async (FastAPI + `httpx.AsyncClient`), so a synchronous driver would block the
event loop or force a thread offload.

**Decision.** Add **SQLAlchemy 2.0's async ORM** (`sqlalchemy[asyncio]>=2.0,<3.0`, installed 2.1.10)
over the **`asyncpg`** driver (`asyncpg>=0.29,<1.0`, installed 0.32.0) as the PostgreSQL metadata
layer. The DSN uses SQLAlchemy's async dialect (`postgresql+asyncpg://`). The layer is **optional and
opt-in**: it is active only when `Settings.database_url` is set; without it no engine is created and
the API is unchanged. The schema is bootstrapped **additively** with `Base.metadata.create_all`
(creates missing tables only, never drops/alters). **Alembic is deliberately not added yet** (see
below). Qdrant remains the vector store; no embeddings are stored in PostgreSQL.

**Rationale.** `asyncpg` is the fastest maintained async PostgreSQL driver for Python and matches the
project's async model without a thread offload. SQLAlchemy 2.0's typed declarative `Mapped[...]`
models, `async_sessionmaker` and `CheckConstraint`/`Index` give a small, readable schema and a
session/transaction unit-of-work that several following tasks can extend, while keeping the metadata
repository thin. A raw-`asyncpg`-only approach was rejected: it would hand-roll SQL, sessions and
migrations and re-implement what the ORM provides cheaply. The ORM and driver are the standard,
free, local-first choice and add no cloud dependency. `create_all` was chosen over Alembic for this
first task because the schema is brand-new: it is idempotent and non-destructive, so it is safe to run
on every startup, and it does not assume an empty database (an installation that already has data only
gains the two missing tables). Alembic — and its extra dependency — is deferred until a schema change
must be applied to an already-populated database, which is the point at which a real migration tool
becomes necessary; that trigger is recorded here and in `docs/TASK_019_REPORT.md`.

**Compatibility guarantees.** With `database_url` unset (the default) there is no engine, readiness
reports no `postgres` key, and synchronous ingestion, asynchronous ingestion and the frontend API are
unchanged. The metadata repository is **not yet wired into any request or worker** — Task 019 delivers
a tested foundation only; wiring ingestion to write metadata and backfilling existing Qdrant documents
are the documented next steps.

## 2026-12-28 — The metadata catalogue is a best-effort, eventually-consistent index, wired in via a non-fatal recorder — Task 020

**Context.** Task 019 built a transactional `MetadataStore` but deliberately did not wire it into the
runtime. Task 020 integrates it into document ingestion and the ARQ job lifecycle. PostgreSQL, Qdrant and
Redis are three **independent** stores with **no shared transaction**: an ingestion writes chunks to
Qdrant, a job's live state lives in Redis/ARQ, and the catalogue would live in PostgreSQL. A naive
integration that made a catalogue write part of the ingestion/job path would either (a) require a
distributed transaction these stores cannot provide, or (b) introduce a new failure mode where a healthy
ingestion or job fails because PostgreSQL is down/unconfigured — regressing every existing installation.
The task explicitly forbids claiming atomicity, requires safe/recoverable behaviour, and requires that
installations without a database keep working with no new failure.

**Decision.**
- **Best-effort, non-fatal facade.** A new `MetadataRecorder` (`app/services/metadata.py`) wraps an
  **optional** `MetadataStore`. It is a **silent no-op when the store is `None`** (i.e. `DATABASE_URL`
  unset) and **swallows `DatabaseError`** (logging a warning) on every write. It exposes an `enabled`
  property, `record_document`, `forget_document`, `record_job` and `record_job_status`. A
  `build_metadata_recorder(session_factory)` factory returns a disabled recorder for `None`, and a
  `get_metadata_recorder` FastAPI dependency mirrors `get_http_client` (lifespan-managed on `app.state`,
  lazily built in tests) so callers never branch on `None`.
- **Write *after* the authoritative store changes; consistency is eventual, never atomic.**
  `IngestionService.ingest` records the document row *after* its chunks are safely in Qdrant;
  `delete_document` removes vectors **first**, then deletes the row; the `/jobs/*` submit handlers record
  a `queued` row for a **new** (non-deduplicated) job; and `app/worker.py::_recorded_job` mirrors
  `running` → `complete`/`failed` *after* the job body returns.
- **Explicit, recoverable failure strategy** (documented in `app/services/metadata.py` and
  `docs/TASK_020_REPORT.md`): Qdrant succeeds + PostgreSQL write fails ⇒ the ingestion/job still succeeds
  and the row is merely missing/stale (a warning is logged); delete removes vectors then the row (a failed
  row delete leaves a stale row, logged, and the delete still reports success because the vectors are
  already gone); a worker crash mid-transition leaves the row at `running` and the ARQ retry re-records
  it; an unexpected worker exception records `failed` with the exception **class name only** (never a
  message/traceback/URL) and is **re-raised** so ARQ keeps its own retry/failure policy.
- **No distributed transaction, no new infrastructure, no backfill.** No two-phase commit, no outbox
  table, no CDC; no new dependency; the deferred Qdrant→PostgreSQL **backfill** is explicitly out of
  scope (a separate future task).

**Rationale.** Making the catalogue a *derived, eventually-consistent index over the authoritative
stores* is the only shape that is both correct and non-regressive on this local-first, single-machine
setup. Qdrant stays authoritative for retrieval and Redis/ARQ for live job state, so a lost or lagging
catalogue write degrades a *secondary* feature (durable metadata) rather than breaking ingestion, jobs or
the API — and an installation without PostgreSQL is byte-for-byte unchanged. Swallowing typed
`DatabaseError` (rather than broad `except Exception`) keeps the failure surface explicit and logged, and
re-raising the *unexpected* worker exception preserves ARQ's retry semantics instead of silently
swallowing them. Writing after the authoritative change means the worst case is a stale/missing catalogue
row — recoverable by a future backfill or a re-ingest — never a document whose vectors were destroyed by a
failed catalogue write.

**Residual limitations (recorded, not solved).** Because there is no distributed transaction, a crash
between the Qdrant write and the catalogue write can leave a document whose row is missing until a
backfill/re-ingest, and a crash between the vector delete and the row delete can leave a stale
`documents` row; both are best-effort and logged, not self-healing. There is **no backfill** of documents
already in Qdrant, and **no read-only document catalogue endpoint** (no consumer exists yet). The worker's
`running` state can be observed as stale if a worker dies after the `running` write and ARQ does not
retry; the live job state remains authoritative in Redis. See `docs/TASK_020_REPORT.md`.
