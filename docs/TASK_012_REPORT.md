# Task 012 Report — URL Ingestion with SSRF Protection

**Task:** AgentForge Task 012 — validated URL ingestion source (`POST /documents/url`) with an SSRF guard.
**Date:** 2026-12-27
**Status:** Complete. Implemented, unit/API-tested (mocked network + DNS), verified live end to end.
**Git:** **Not committed and not pushed** (owner review pending).
**New dependencies:** **none.**

---

## 1. Implementation summary

Added a second real ingestion *source* alongside the Task 011 file upload: a single-URL fetcher that
treats the supplied URL as untrusted, validates it against a defence-in-depth SSRF guard, streams and
extracts readable text, and hands the text to the **existing** `IngestionService` (chunk → embed → store).
The ingestion funnel stays the single entry point, so retrieval/RAG (`POST /chat/ask`) and document delete
(`DELETE /documents/{document_id}`) work on URL-ingested documents with no changes.

- **Module:** `app/services/url_fetch.py` — SSRF guard (`validate_url`, `is_public_address`,
  `resolve_host`), fetch + extraction (`fetch_text`), stdlib HTML→text (`html_to_text`), bounded streaming
  read (`_read_limited`), decoding (`decode_body`), and a typed `FetchError(message, status_code)`.
- **Config:** `app/config.py` gained `fetch_max_bytes`, `fetch_timeout_seconds`, `fetch_max_redirects`,
  `fetch_allowed_schemes`, `fetch_allowed_mime` (+ `_list` properties and a `model_validator`).
- **Route:** `app/routers/documents.py` gained `POST /documents/url` (`UrlIngestRequest` → `fetch_text` →
  `IngestionService.ingest` → `IngestResponse`, 201), plus a `FetchClientDep` reusing the dedicated,
  lifespan-managed fetch client.
- **Error mapping:** `app/main.py` registers one `FetchError` handler → `{"detail": ...}` with the carried
  status code, keeping HTTP concerns in the HTTP layer (same pattern as `UploadError`).
- **Config docs:** both `.env.example` files document the five `FETCH_*` variables.

The implementation is fully asynchronous, uses the shared lifespan `httpx.AsyncClient`, and adds **no new
dependency** (standard library `ipaddress`, `socket`, `asyncio`, `urllib.parse`, `html.parser` only).

---

## 2. SSRF protections and threat coverage

The guard **never relies on string matching or hostname-only checks**; it resolves the hostname and
validates the resolved addresses.

| Threat | Protection | Test |
|---|---|---|
| Non-HTTP(S) schemes (`ftp://`, `file://`, `gopher://`, …) | Scheme allowlist from `FETCH_ALLOWED_SCHEMES` (`http,https`) | `validate_url` scheme rejection; API `400` |
| `localhost` / local hostnames | Blocklist (`localhost`, `localhost.localdomain`, `ip6-localhost`, `ip6-loopback`, `metadata`, `metadata.google.internal`) **and** `*.localhost` suffix | `validate_url` blocked-host rejection |
| IPv4 loopback (`127.0.0.0/8`) | `is_loopback` rejection on the parsed address | `is_public_address` + API `400` (no request emitted) |
| IPv6 loopback (`::1`) | `is_loopback` rejection | `is_public_address` rejection table |
| Private ranges (RFC1918 + IPv6 ULA) | `is_private` rejection | `is_public_address` rejection table |
| Link-local (`169.254.0.0/16`, `fe80::/10`) | `is_link_local` rejection | `is_public_address` rejection table |
| Cloud metadata endpoint (`169.254.169.254`, GCP `metadata.google.internal`) | Covered by link-local + blocklist | live probe → `400`; unit via link-local/blocklist |
| Multicast / reserved / unspecified | Explicit `is_multicast` / `is_reserved` / `is_unspecified` rejection (a bare `is_global` check **accepts** `224.0.0.1` on Python 3.12) | `is_public_address` param `224.0.0.1` |
| IPv4-mapped IPv6 (`::ffff:127.0.0.1`) | Unwrapped via `ip.ipv4_mapped` before classification | `is_public_address` rejection table |
| Embedded credentials (`http://user:pass@host`) | Rejected when `parsed.username`/`parsed.password` is set | `validate_url` + API `400` (no request) |
| DNS rebinding / hostname → private IP | **All** resolved addresses validated; reject if **any** is non-public | rebinding resolver test asserts no request issued |
| Redirect to a prohibited address | Auto-redirects disabled (`follow_redirects=False`); each `Location` re-run through `validate_url`, bounded by `FETCH_MAX_REDIRECTS` | redirect-to-private and redirect-to-metadata rejection tests |

Key properties:
- Validation happens **before** any socket is opened. Tests assert the mock transport was **never called**
  for rejected targets.
- `is_public_address` returns `False` for anything that is not a public global address and unwraps
  IPv4-mapped IPv6 first.
- A hostname is rejected if **any** resolved address is prohibited (fail-closed on multi-A records).
- A rejected request never reaches `IngestionService.ingest`, so **nothing is written to Qdrant**.

**DNS-rebinding TOCTOU — addressed in the security review.** The initial implementation's guard resolved
the hostname and validated every address, but passed the *hostname* to httpx, which re-resolved at connect
time (a real rebinding window). The review pins the connection to the **validated IP**: the request URL
uses the validated address as its host (no second DNS lookup), while the original hostname is preserved as
the **`Host`** header and TLS **SNI**, so certificate verification is unchanged and redirects are still
re-validated per hop. See §3a.

---

## 3. URL extraction and size-limit behaviour

- **Streaming size cap:** the body is read with `client.stream("GET", …, follow_redirects=False)` and
  `response.aiter_bytes(64 KiB)`; a running total raises `FetchError(413)` as soon as it exceeds
  `FETCH_MAX_BYTES` (**2 000 000**), so an oversized response is **never fully buffered**.
- **Content-type policy:** only `FETCH_ALLOWED_MIME` = `text/plain,text/markdown,text/html,
  application/xhtml+xml` is accepted (**415** otherwise). MIME is normalised (parameters stripped) via the
  existing `uploads.normalize_mime`.
- **Decoding:** a declared `charset=` is honoured, else UTF-8; undecodable bytes fall back to
  `errors="replace"`, so invalid encodings never raise. Empty bodies (or bodies that yield no text) are
  rejected with **422**.
- **HTML → text:** the standard-library `html.parser.HTMLParser` drops `script`/`style`/`noscript`/
  `template`/`head`/`svg`, treats block tags as line breaks, collapses runs of whitespace and blank lines —
  **no new parsing dependency**.
- **Timeouts:** `FETCH_TIMEOUT_SECONDS` (**10.0**) is applied as the request timeout.
- **Upstream errors:** a non-2xx response, a transport error, or a read timeout becomes **502**; redirects
  beyond `FETCH_MAX_REDIRECTS` (**5**) or a redirect without a `Location` also become **502**.
- **Status mapping:** invalid/scheme/credentials/blocked-host/non-public IP → **400**; oversize → **413**;
  unsupported content type → **415**; empty/undecodable → **422**; upstream/timeout → **502**.

---

## 3a. DNS-rebinding TOCTOU fix (security review, 2026-12-27)

**The window (confirmed real).** `fetch_text` called `validate_url` (which resolves the host and validates
every address) but **discarded** the returned `ResolvedURL`, then called `client.stream("GET", current)`
with the original *hostname*. httpx/httpcore performs its **own** DNS lookup at connect time
(`httpcore/_async/connection.py`: `connect_tcp(host=self._origin.host.decode("ascii"), …)`). A hostname
that resolved to a public IP at validation could resolve to `127.0.0.1` / `169.254.169.254` at connect.

**The fix (public httpx API only).** `url_fetch._pinned_target(resolved)` builds the request URL with the
**first validated address** as the host (IPv6 bracketed; a non-default port is preserved). Because the host
is now an IP literal there is **no second DNS lookup**, so the connection cannot be re-bound to another
address.

| Requirement | How it is preserved |
|---|---|
| Original `Host` header | Set explicitly to the original hostname (with non-default port); httpx only auto-adds `Host` when absent |
| TLS certificate verification | Unchanged — the client keeps httpx's secure default `verify=True`; no verification is disabled |
| Correct TLS SNI | Passed as the `sni_hostname` request extension; httpcore uses `server_hostname = sni_hostname or origin_host`, so SNI + cert hostname verification target the **hostname** |
| Connection pooling | The fetch path uses a **dedicated** client (`create_fetch_client`) with keep-alive **disabled**. Pinning rewrites the URL host to the IP, so the pool would be keyed by IP; two hostnames sharing an IP must never reuse each other's TLS connection. The shared Ollama/Qdrant pool is untouched |
| Redirect validation | Unchanged — each `Location` is still re-resolved and re-validated before the next pinned request (the hostname-based `current` URL is retained for `urljoin`) |

No custom HTTPX transport is needed: a connect-layer IP override is not exposed by httpx's public
transport API, and a custom transport would require httpcore private internals or a re-implementation.
Pinning via URL-host rewriting (with `Host` + SNI preserved) achieves the same guarantee with public API.

**Live verification:** `fetch_text("https://example.com/")` through the new path completed real TLS
(certificate verified against `example.com` via SNI) and returned text; `http://example.com/` also
returned text; `http://169.254.169.254/…` was rejected `400`. (Manual probe, not part of the test suite.)

---

## 4. Changed files

**Created**
- `services/api/app/services/url_fetch.py`
- `services/api/tests/test_url_fetch.py`
- `services/api/tests/test_documents_url_api.py`
- `docs/TASK_012_REPORT.md` (this file)

**Modified**
- `services/api/app/config.py` — five `FETCH_*` settings + validation
- `services/api/app/clients.py` — `create_fetch_client` / `get_fetch_client` (dedicated, non-keep-alive fetch client) — added in the security review
- `services/api/app/routers/documents.py` — `POST /documents/url` + imports + `FetchClientDep`
- `services/api/app/main.py` — `FetchError` exception handler; lifespan creates/closes the fetch client
- `.env.example`, `services/api/.env.example` — `FETCH_*` documented
- `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `docs/PROJECT_STATE.md`,
  `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`

No existing endpoint, dependency list (`pyproject.toml`) or RAG/upload behaviour was changed.

---

## 5. Tests added and actual results

**New tests (75 total):**
- `services/api/tests/test_url_fetch.py` — **62** unit tests: `is_public_address` accept/reject tables
  (loopback/private/link-local/CGNAT/unspecified/multicast/IPv6 loopback+link-local+private/IPv4-mapped/
  not-an-IP), `validate_url` (scheme, credentials, host, resolution, any-non-public rejection), `html_to_text`
  (script/style dropped, whitespace collapsed, markup-only → empty), `decode_body` (utf-8, declared charset,
  invalid-safe), `fetch_text` happy paths (HTML extraction, plain text), rejections (content-type 415, empty
  422, markup-only 422, oversize 413), SSRF rejections that assert **no request was issued** (private literal
  and rebinding resolver), redirects (follow to allowed, reject to private & metadata, too many → 502, no
  `Location` → 502), upstream failures (HTTP 404 → 502, `ConnectError` → 502, `ReadTimeout` → 502), and the
  **connection-pinning** set (validated-IP pinning with a public-then-private rebinding resolver, `Host`
  header hostname+port preservation, HTTPS `sni_hostname`, IPv6 bracketing).
- `services/api/tests/test_documents_url_api.py` — **13** API tests (stub service + `MockTransport` client +
  patched resolver): HTML page ingest (`201`, `source_url` metadata present, `document_id`/metadata
  passthrough), plain-text ingest, rejections that assert `service.ingested == []` — invalid scheme
  (400), private IP literal without requesting (400), host resolving to private (400), redirect to
  prohibited (400), oversize (413), unsupported content type (415), empty (422), fetch failure (502),
  missing URL (422), whitespace-only URL (422) — and a **DNS-rebinding pinning** regression (public-then-
  private resolver ⇒ `201`, connection reaches only the validated public IP).

All tests mock both the **network** (`httpx.MockTransport`) and **DNS** (injected `Resolver`); **no live
website, Qdrant or Ollama is required.**

**Focused run** (`services/api`):

```
.\.venv\Scripts\python.exe -m pytest tests/test_url_fetch.py tests/test_documents_url_api.py -q
→ 75 passed in 1.09s
```

**Full suite** (live stack up: Qdrant + Ollama + approved models):

```
.\.venv\Scripts\python.exe -m pytest -q -rs
→ 186 passed in 60.20s
```

0 skipped — the live Ollama tests, the live Qdrant round-trip, the live document-ingestion round-trip, the
live upload round-trip and the live RAG round-trip all ran. Previous baseline was 111 passed (Task 011).

**Live manual verification** (API on `127.0.0.1:8010` — host port 8000 was occupied by an unrelated local
container; real network, real Qdrant + Ollama):
- `POST /documents/url` `{"url": "https://example.com", "document_id": "url-manual-1"}` → **201**
  `{"document_id": "url-manual-1", "chunks": 1, "point_ids": ["5921078f-b798-4250-b8bb-7f934e5e910d"]}`.
- `POST /vector/search` (`"example domain"`) → top hit `score=0.69249487`, payload
  `source_url=https://example.com document_id=url-manual-1 chunk_index=0 chunk_count=1`.
- SSRF probes → **400**: `http://127.0.0.1/`, `http://169.254.169.254/latest/meta-data/`,
  `ftp://example.com/x`, `http://user:pass@example.com/`.
- `DELETE /documents/url-manual-1` → `{"deleted": 1}`; follow-up search → 0 hits.
- Qdrant `agentforge_chunks` → `{"status": "green", "points_count": 0, …768-dim Cosine}`. Server stopped.

---

## 6. Ruff results

```
.\.venv\Scripts\python.exe -m ruff check app tests
→ All checks passed!
```

Frontend lint/typecheck were not affected (backend-only change).

---

## 7. Known limitations

- **Single URL per request** — no crawl, sitemap or recursion; no JavaScript execution and no headless
  browser, so client-rendered pages yield little or no text.
- **Text-like content only** — PDFs, images, archives and other binaries are rejected (`415`); no PDF/DOCX
  parsing (would require a separately approved parser dependency).
- **DNS rebinding residual** — validation resolve and httpx connect-time resolve are separate; a
  connection-pinning transport or egress proxy would be needed to fully close the TOCTOU window (out of
  scope; see §2).
- **No per-host allowlist / egress proxy** — the guard blocks private/internal targets but does not
  restrict which *public* hosts may be fetched.
- **Synchronous** — like the other sources, the fetched text is embedded chunk-by-chunk in the request; no
  batching, progress or retry (the ARQ/Redis queue is a future task).
- **Redirect count / timeout are global** — `FETCH_MAX_REDIRECTS` and `FETCH_TIMEOUT_SECONDS` apply to the
  whole request, not per hop.
- **No live integration test** — the URL tests mock network + DNS (no live website is exercised in CI);
  live behaviour was confirmed by the manual example.com run only, by design of the task.

---

## 8. Next recommended task

**Task 013 — GitHub repository ingestion source.** It is the last of the three Phase 2 sources named in
`docs/ROADMAP.md` and reuses the Task 012 SSRF posture plus `IngestionService` with per-file provenance
metadata. Proposed (awaiting owner approval) in `docs/NEXT_TASK.md`, with alternatives: (a) wire the Qdrant
readiness probe into `/health/ready`, (b) the ARQ/Redis job queue for async ingestion, or (c) hybrid/
keyword retrieval + reranking.

---

## 9. Git status

- Inspected **before** work: working tree held only the Task 012 change set (modified `config.py`,
  `main.py`, `routers/documents.py`, both `.env.example` files; untracked `url_fetch.py` + the two new test
  files); `main` in sync with `origin/main` at `c9fe25d` (Task 011 docs commit).
- Inspected **after** work: same Task 012 change set **plus** these Task 012 documentation updates
  (README, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`,
  `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`, and this new `docs/TASK_012_REPORT.md`).
- **No commit and no push were performed.** No destructive Git command was used.
