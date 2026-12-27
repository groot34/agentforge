# Task 013 Report — GitHub Repository Ingestion Source

**Date:** 2026-12-27
**Status:** Complete, verified live (282 passed, 0 skipped; Ruff clean). Reviewed for reliability and
security (see §10) and for repository **versioning / document identity** (see §11). The reviews fixed a
failure-safety defect, a document-id collision, truncated-tree handling, unsafe-name parsing and a stale/
duplicate-content defect from commit-scoped ids. **Not committed** (owner approval pending; nothing was
committed or pushed).
**Scope:** Add the third real ingestion *source* — a public **GitHub repository** — exposed at
`POST /documents/github`, feeding the existing `IngestionService`.

---

## 1. Implementation summary

A new module `app/services/github_fetch.py` turns a **public GitHub repository reference** into a bounded
list of text/code file texts, and a new route `POST /documents/github` in
`app/routers/documents.py` feeds each selected file through the **existing** `IngestionService`
(chunk → embed → store) with per-file provenance metadata. Nothing in the ingestion, retrieval or RAG
pipeline was changed; the new source funnels through the same single entry point as
`/documents/upload`, `/documents/url` and `/documents/ingest`.

Design principles applied:

- **Reuse, don't duplicate, the SSRF guard.** Every HTTP request goes through the Task 012 guard in
  `app/services/url_fetch.py` (`validate_url` → `pinned_target` → `read_limited`). Two helpers were renamed
  from private to public (`_pinned_target` → `pinned_target`, `_read_limited` → `read_limited`) so the
  guard can be shared — a rename only, no behaviour change.
- **Approved hosts only.** The user never chooses the host that is actually fetched: a repository
  reference must be `github.com`, and every request URL's host must be in the configured
  `{github_api_base, github_raw_base}` set (`api.github.com` / `raw.githubusercontent.com` by default).
- **No crawler, no clone, no archive download.** One REST metadata call for the default branch (when
  needed), one commit-resolution call, one recursive-tree call, and one raw fetch per selected file.
- **No new dependency.** Standard library (`re`, `json`, `dataclasses`, `urllib.parse`) + the existing
  `httpx` client and `url_fetch` helpers. `GITHUB_TOKEN` is optional (a `pydantic` `SecretStr`) and public
  repositories need none.

## 2. Endpoint contract

`POST /documents/github` → **201 Created**

Request body (JSON):

| Field | Required | Meaning |
|---|---|---|
| `repository_url` | **yes** | `https://github.com/<owner>/<repo>` (optionally `/tree/<ref>[/subpath]`) or the `<owner>/<repo>` shorthand. |
| `ref` | no | Branch, tag or commit SHA; overrides any ref embedded in the URL. |
| `document_id` | no | Prefix for each file's document id (else a deterministic, **commit-free** `github:<owner>/<repo>` prefix is used). |
| `metadata` | no | Arbitrary metadata copied onto every stored chunk (provenance keys are added authoritatively). |

Response body (JSON):

```json
{
  "repository_url": "https://github.com/<owner>/<repo>",
  "owner": "...", "repository": "...", "ref": "...", "commit_sha": "...",
  "files_selected": 12, "files_processed": 10, "files_skipped": 1, "files_failed": 1,
  "files_excluded": 34, "total_chunks": 57,
  "limit_reached": false,
  "documents": [{"path": "...", "document_id": "...:...", "chunks": 4, "reason": null}],
  "skipped":  [{"path": "...", "document_id": null, "chunks": 0, "reason": "file is empty"}],
  "failed":   [{"path": "...", "document_id": null, "chunks": 0, "reason": "failed to contact GitHub: ..."}]
}
```

Status mapping:

| Condition | Status |
|---|---|
| Success | **201** |
| Invalid `repository_url` / unsafe `ref` / non-`github.com` host / credentials / traversal (and missing body field) | **400** (422 for a missing/empty field via Pydantic) |
| Repository or ref not found / private | **404** |
| Single file exceeds `GITHUB_MAX_FILE_BYTES` | **413** — that file is reported in `skipped`, request still 201 |
| GitHub unreachable / unexpected status / too many redirects / disallowed host | **502** |
| GitHub reports the recursive tree as **truncated** (repo too large to list completely) | **502** — the request is refused rather than ingesting incomplete knowledge |
| Unauthenticated GitHub API rate limit (`x-ratelimit-remaining: 0`) | **503** |

`GitHubError` carries the status (`400`/`404`/`502`/`503`); a single handler in `app/main.py` maps it to
JSON, keeping the HTTP concern in the HTTP layer (same pattern as `UploadError`/`FetchError`). Per-file
`FetchError`s (oversize/binary/empty) are **skipped**, never fatal.

## 3. Repository fetching and file-selection behaviour

`app/services/github_fetch.py`:

- **Reference parsing (`parse_repository`).** Accepts a full `https://github.com/<owner>/<repo>` URL with
  an optional `/tree/<ref>` and subpath, or the `owner/repo` shorthand. Rejects: non-`https`, a non-
  `github.com` host, embedded credentials, a `blob`/single-file link, an unsafe ref/subpath, and a
  malformed shape. Owner/repo must match `^[A-Za-z0-9_.-]+$`; refs match `^[A-Za-z0-9._/-]+$` and must be
  traversal-free; a subpath must be relative and traversal-free. A trailing `.git` on the repo name is
  stripped.
- **Ref resolution (`resolve_ref`, `_resolve_commit`).** An explicit `ref` field is validated by the same
  rules; the ref is then resolved to an **immutable commit SHA** via
  `/repos/{owner}/{repo}/commits/{ref}` (or the default branch from `/repos/{owner}/{repo}` when no ref is
  given). Raw file URLs use the commit SHA, so a branch moving between listing and fetching cannot change
  what is fetched.
- **Tree listing + selection (`list_repository_files`, `_select_files`, `should_ingest`).** One
  `/repos/{owner}/{repo}/git/trees/{sha}?recursive=1` call. **If GitHub reports the tree as `truncated`
  the listing is refused (502)** — unknown numbers of files would be missing, so partial repository
  knowledge is never ingested silently. Only entries with `type == "blob"` **and**
  regular-file `mode` (`100644`/`100755`) are considered — symlinks (`120000`) and submodules (`160000`)
  are counted as ignored and never followed. When a subpath is given, only files beneath it are selected.
  Selection rules (fail-closed):
  - **Extension allowlist** — default `py,js,ts,tsx,jsx,go,rs,java,cpp,h,md,mdx,json,yaml,yml,toml,sql,sh,html,css`
    (`GITHUB_ALLOWED_EXTENSIONS`).
  - **Excluded directories** — default `.git,node_modules,vendor,dist,build,target,out,bin,obj,__pycache__,`
    `.venv,venv,.mypy_cache,.pytest_cache,.ruff_cache,.next,.nuxt,.cache` (`GITHUB_EXCLUDED_DIRS`); any
    component of the path matching one is excluded.
  - **Lockfile denylist** — `package-lock.json`, `yarn.lock`, `pnpm-lock.yaml`, `bun.lockb`, `poetry.lock`,
    `Pipfile.lock`, `Cargo.lock`, `go.sum`, `composer.lock`, `Gemfile.lock`, `gradle.lockfile`,
    `packages.lock.json` are skipped even when their extension is otherwise allowed.
  - Candidates are **sorted by path** for a deterministic order.
- **Per-file fetch (`fetch_file_text`).** Raw body from
  `raw.githubusercontent.com/{owner}/{repo}/{sha}/{path}` with `Accept: text/plain`, read with the
  streaming `github_max_file_bytes` cap; a body containing a NUL byte is treated as binary (skipped, 422)
  and an empty body is skipped (422).
- **Ingestion wiring (route).** For each candidate: if the running total is already at
  `GITHUB_MAX_TOTAL_BYTES`, skip; fetch the text; if adding it would exceed the total cap, skip; else
  count it, then **failure-safe replace** (`replace_document(text, id, metadata)` — see below).
  Counts are aggregated into `files_selected` / `files_processed` / `files_skipped` / `files_failed` /
  `files_excluded` / `total_chunks`, with per-file `documents` / `skipped` / `failed` lists.

**Document identity & replacement (latest-state).** Each file is its own document with the
**repository-scoped, commit-free**, deterministic id `<prefix>:<owner>/<repo>:<path>`, prefix = the caller
`document_id` when supplied, else `github`. Because the id embeds the repository identity and path, files
never mix and two repositories ingested under the same caller prefix cannot collide. The id deliberately
**excludes the commit SHA** (which is recorded in metadata as `repository_commit`), so re-ingesting the same
repo/ref — or a newer commit — targets the *same* id and **replaces** the earlier content rather than
accumulating a second, stale copy. Replacement is **failure-safe**
(`IngestionService.replace_document`): the document's existing chunk ids are snapshotted, the new content is
written under the same id, and only the now-superseded ids are deleted — so a failed embed/store leaves the
previously valid document intact. After a **complete** listing, files the commit removed or renamed away are
**pruned** (`IngestionService.prune_stale_documents`, scoped to the repository and ingested subpath) so their
earlier chunks do not linger as stale results; a capped (`limit_reached`) listing is never pruned. A file is
deleted with the existing `DELETE /documents/{document_id}` (using its per-file id). See §11 for the
identity-model analysis.

**Provenance metadata** (authoritative — written by the service on top of any caller metadata):
`source_type="github"`, `repository_url`, `repository_owner`, `repository_name`, `repository_ref`,
`repository_commit`, `file_path`. A caller cannot spoof these. Retrieved chunks are treated as untrusted
data downstream, exactly like URL/upload content.

## 4. Security and resource limits

- **Host allowlist.** Only `api.github.com` and `raw.githubusercontent.com` (configurable via
  `GITHUB_API_BASE` / `GITHUB_RAW_BASE`) are ever contacted; the reference must be `github.com`, and each
  request hop's host must be in the allowlist. A disallowed host is a 502 and is never contacted.
- **SSRF guard reused.** `url_fetch.validate_url` enforces the scheme allowlist, rejects embedded
  credentials and blocked hostnames, and resolves the host validating **every** address (loopback,
  private, link-local, multicast, reserved, unspecified and IPv4-mapped-IPv6 all rejected). The connection
  is **pinned to the validated IP** (`pinned_target`) with the hostname preserved as `Host`/SNI, closing
  the DNS-rebinding TOCTOU. Redirects are disabled; each `Location` is re-resolved and re-validated and
  re-checked against the allowlist, bounded by `FETCH_MAX_REDIRECTS`.
- **Bounded reading.** The tree/JSON responses use the `GITHUB_API_MAX_BYTES` streaming cap; each raw file
  body uses the `GITHUB_MAX_FILE_BYTES` cap; the whole ingestion uses `GITHUB_MAX_FILES` and
  `GITHUB_MAX_TOTAL_BYTES`.
- **Unsafe paths / links.** Absolute paths, backslashes and `.`/`..` segments are rejected; symlinks and
  submodules are never followed; only regular-file blobs are read.
- **No content before validation.** Nothing reaches `IngestionService` until parsing, host, guard and size
  checks have all passed. A rejected repository reference issues **no** request and writes nothing to
  Qdrant. A rejected/oversize/binary file is skipped and writes nothing.
- **Token handling.** `GITHUB_TOKEN` is optional, held as `SecretStr`, sent only as an `Authorization`
  header, and never logged or persisted. Public repositories need no token.
- **Failure handling.** API timeouts and transport failures → 502; rate limit → 503 with a clear message;
  invalid reference → 400; not found → 404. Partial failures are reported per file, never as false success.

Configurable settings (all in `app/config.py`, documented in both `.env.example` files):

| Setting | Default | Meaning |
|---|---|---|
| `GITHUB_TOKEN` | *(unset)* | Optional token for higher rate limits (public repos need none). |
| `GITHUB_API_BASE` | `https://api.github.com` | REST API host. |
| `GITHUB_RAW_BASE` | `https://raw.githubusercontent.com` | Raw content host. |
| `GITHUB_TIMEOUT_SECONDS` | `15` | Per-request timeout. |
| `GITHUB_API_MAX_BYTES` | `5 000 000` | Per REST-response cap. |
| `GITHUB_MAX_FILES` | `200` | Max files ingested per request. |
| `GITHUB_MAX_FILE_BYTES` | `256 000` | Max size of a single file. |
| `GITHUB_MAX_TOTAL_BYTES` | `5 000 000` | Max total bytes ingested per request. |
| `GITHUB_ALLOWED_EXTENSIONS` | (list above) | Text/code extension allowlist. |
| `GITHUB_EXCLUDED_DIRS` | (list above) | Excluded directory names. |

## 5. Changed files

**Created:**
- `services/api/app/services/github_fetch.py`
- `services/api/tests/test_github_fetch.py` (56 unit tests)
- `services/api/tests/test_documents_github_api.py` (25 API tests)
- `services/api/tests/test_github_live.py` (1 live test)
- `docs/TASK_013_REPORT.md` (this file)

**Modified:**
- `services/api/app/config.py` — GitHub settings + validators/properties.
- `services/api/app/main.py` — `GitHubError` exception handler.
- `services/api/app/routers/documents.py` — `POST /documents/github`, request/response models, repository-
  scoped `_file_document_id`, failure-safe per-file replace loop (review fix).
- `services/api/app/services/github_fetch.py` — unsafe owner/repo (`"."`/`".."`) rejection and
  truncated-tree refusal (review fixes).
- `services/api/app/services/ingestion.py` — `replace_document` (failure-safe replace) (review fix).
- `services/api/app/services/qdrant.py` — `scroll_ids` (snapshot a document's chunk ids) (review fix).
- `services/api/app/services/vector_store.py` — `list_ids_by_metadata` (review fix).
- `services/api/app/services/url_fetch.py` — `_pinned_target`/`_read_limited` promoted to
  `pinned_target`/`read_limited` (rename for reuse).
- `.env.example`, `services/api/.env.example` — GitHub settings documented.
- `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`,
  `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md` — documentation updates.

## 6. Test results and Ruff output

`services/api`, commands as run (final, after the §10 and §11 reviews):

```
.\.venv\Scripts\python.exe -m ruff check app tests
→ All checks passed!

.\.venv\Scripts\python.exe -m pytest tests/test_ingestion.py tests/test_documents_github_api.py tests/test_github_fetch.py -q -rs
→ 102 passed in 1.38s

.\.venv\Scripts\python.exe -m pytest -q -rs
→ 282 passed in 75.07s
```

- **282 passed, 0 skipped** in the full suite (final) — every live test ran, including the live GitHub
  round-trip (`test_github_live.py::test_github_ingestion_roundtrip`) against the real network.
- **Task 013 tests** (56 unit + 26 API + 1 live + 5 `replace_document` + 5 `prune_stale_documents` in
  `test_ingestion.py`); the suite grew from 186 (Task 012) to 273 (implementation + §10 review) to **282**
  (after the §11 versioning review, +9 tests).
- `ruff check app tests` → **All checks passed!** Frontend unchanged (backend-only task).

Test coverage (all offline unless noted), using a **mocked GitHub API** (`httpx.MockTransport` dispatching
on the preserved `Host` header) and **mocked DNS**:

- Valid public repository; correct source metadata (provenance overrides spoofed values); deterministic
  per-file ids; replace-before-ingest.
- Invalid repository URLs (parametrized); non-GitHub hosts; credentials; unsafe ref/subpath.
- Redirects: a redirect to a prohibited host is rejected (no ingestion).
- Unsupported file extensions; binary files; oversize individual files; total-size and file-count limits;
  excluded directories; lockfiles.
- API rate limits (→503) and upstream failures (→502); 404; non-public resolution (→502).
- Empty repositories; explicit `ref`; partial failures (a file reported in `failed`, the rest processed).
- No ingestion for rejected repository URLs (asserted); safe deletion of ingested content (replace path).

## 7. Known limitations

- **Synchronous, single-request, capped.** A repository is ingested in one request, up to `GITHUB_MAX_FILES`
  files; when more files exist than the cap, the extra candidates are dropped (`limit_reached` +
  `files_excluded`), surfaced rather than silent. If GitHub itself reports the recursive tree as
  `truncated` (repository too large to list completely) the request is **refused with 502** instead of
  ingesting incomplete knowledge. No batching, progress, retry or background job (ARQ/Redis still to come).
- **Text/code by extension only.** No language-aware parsing; no PDF/DOCX/Office/image handling. Binary,
  empty and oversize files are skipped with a reason.
- **Unauthenticated by default.** The public REST API is rate-limited (~60 req/h) → 503; `GITHUB_TOKEN`
  raises it. Only GitHub-owned hosts are contacted; a real GitHub outage/reachability issue surfaces as 502.
- **Only regular-file blobs.** Symlinks and submodules are skipped (never followed); `.git` history is not
  present in a tree listing anyway.
- **Per-request metrics.** `files_processed`/`files_skipped`/`files_failed` count this request only; no
  cross-request de-duplication beyond the deterministic per-file id (which makes re-ingest idempotent).
- **First validated address only** is used for IP pinning (every address was validated public; a multi-A
  host is not load-balanced by this path). No egress proxy / per-host allowlist beyond the GitHub hosts.
- **No manual `uvicorn` HTTP run** was performed for Task 013; the endpoint's live behaviour is covered by
  the live round-trip integration test and the offline API tests.

## 8. Recommended next task

**Task 014 — wire the Qdrant readiness probe into `/health/ready`** (proposed in `docs/NEXT_TASK.md`):
small, high-value, closes an observability gap open since Task 008, adds no dependency. Larger candidates,
in likely order, are the **ARQ/Redis job queue** (make ingestion asynchronous now that all three sources
exist), **hybrid/keyword retrieval + reranking**, and the **Postgres metadata layer**. Publishing Task 013
(feature + docs commits) remains pending owner approval.

## 9. Git status and confirmation

- Branch `main`, up to date with `origin/main` **before** this task (HEAD `d95b0d0`, i.e. Task 012's docs
  commit).
- **No commit and no push** were performed by this task. No `reset`, `clean`, `stash`, `checkout`,
  `restore` or any destructive operation was run.
- The working tree holds only the uncommitted Task 013 change set (implementation + the reliability/security
  review + the versioning review): modified `services/api/app/config.py`, `services/api/app/main.py`,
  `services/api/app/routers/documents.py`, `services/api/app/services/ingestion.py`,
  `services/api/app/services/qdrant.py`, `services/api/app/services/vector_store.py`,
  `services/api/app/services/url_fetch.py`, `.env.example`, `services/api/.env.example`, and the
  documentation files; new `services/api/app/services/github_fetch.py`, the test files
  (`test_github_fetch.py`, `test_documents_github_api.py`, `test_github_live.py`) and this report.

## 10. Reliability & security review (post-implementation)

A dedicated review of re-ingestion determinism, failure safety, GitHub/SSRF hardening and partial-failure
semantics was carried out and four defects were fixed (all with named regression tests):

1. **Failure-safe replacement (data integrity, high).** The route replaced a file by *deleting* the
   deterministic id and then ingesting — if the embed/store step failed after the delete, the previously
   valid document was destroyed with nothing to replace it. Fixed with
   `IngestionService.replace_document` (snapshot existing chunk ids via the new `QdrantClient.scroll_ids`
   / `VectorStore.list_ids_by_metadata`, write the new content, then delete only the superseded ids), so a
   failed update leaves the earlier document intact.
2. **Document-id collision (data integrity, high).** The per-file id was `<prefix>:<path>`, so two
   different repositories ingested under the same caller `document_id` prefix collided on the same path.
   Fixed by scoping the id to the repository: `<prefix>:<owner>/<repo>:<path>` (the commit fragment added at
   the time was later removed by the versioning review — see §11).
3. **Truncated recursive tree (integrity, medium).** A GitHub `truncated` tree silently yielded incomplete
   repository knowledge. Fixed by refusing (502) and removing the now-meaningless `truncated` response
   field (`limit_reached` still reports the local file-count cap).
4. **Unsafe owner/repo names (security, low).** Names `"."`/`".."` matched the charset regex; they are now
   rejected with 400 in `_build_ref`.

Regression tests: `test_ingestion.py` — existing content survives a failed replacement; only superseded
chunks are removed; no delete when there is nothing to replace; scroll pagination is followed.
`test_documents_github_api.py` — a failed replacement is reported in `failed` (not hidden); different
repositories do not collide; a truncated tree is 502 with no ingestion. `test_github_fetch.py` — truncated
tree refused; `"."`/`".."` and backslash/`..` references rejected.

## 11. Repository versioning / identity review (post-implementation)

**Issue.** The per-file document id at review time was `<prefix>:<owner>/<repo>@<commit_sha>:<path>`, i.e.
it embedded the resolved commit SHA. A file modified in a later commit therefore received a **different**
document id, so the older commit's version of that file was never overwritten — its chunks stayed
searchable, producing stale content and duplicate search hits, and removed/renamed files were never cleaned
up at all.

**Identity model.** Compared **A. latest-state identity** (stable, commit-free id from repository identity +
path; commit SHA in metadata; new commits replace previous content; removed files cleaned up after a
successful *complete* ingestion) with **B. immutable snapshot identity** (commit SHA kept in the id; each
commit retains a separate, versioned copy; a retention/pruning policy, versioned collections and
version-aware retrieval required). **Chose A (latest-state).** AgentForge is a RAG knowledge base over a
repository's *current* content — a search should surface a file once, not one stale hit per historical
commit — the commit-free id stays readable for `DELETE /documents/{id}`, and the product has no retention
policy, versioned collections or version-aware retrieval that Model B would require. The commit that
produced the current content is still recorded (`repository_commit` metadata), so provenance/auditing is
preserved without paying Model B's cost.

**Fixes.** (a) `_file_document_id` now emits the **commit-free** id `<prefix>:<owner>/<repo>:<path>` (the
route docstring and the request `document_id` description were updated to match), so a newer commit's
version of a file targets the *same* id and failure-safely **replaces** it (existing
`IngestionService.replace_document`). (b) New `IngestionService.prune_stale_documents` — over new
`QdrantClient.scroll` + `VectorStore.list_by_metadata` — deletes the repository's documents whose
`file_path` is no longer present, so files a commit **removed or renamed** away do not linger as stale
results. Pruning is safe by construction: it runs **only after a complete listing** (gated on
`not limit_reached`; a truncated tree already fails with 502, so an incomplete tree is never used), is
scoped to the exact repository (`repository_url`) and the ingested subpath (`scope_prefix`), and deletes only
paths that are **not** in `keep_paths` — so a still-present file (including one that failed to re-ingest)
keeps its previous version. It is best-effort: a `QdrantError` during cleanup is logged and never fails an
otherwise-successful request. No new dependency; no change to the retrieval/RAG layer.

**Lifecycle (what remains searchable after each scenario), with Model A:**

| # | Scenario | Document id(s) after | Searchable chunks |
|---|---|---|---|
| 1 | Ingest commit A | `github:o/r:<path>` per file | Exactly commit A's files, one document per path |
| 2 | Modify one file, ingest commit B | Same id for the modified file (`…:<path>`) | Commit B's content only — the modified file is **replaced** (no duplicate); unchanged files keep their content; old version's chunks gone |
| 3 | Re-ingest commit B unchanged | Same ids | Identical — idempotent, no duplicate chunks |
| 4 | Remove a file, ingest commit C | Removed file's id **deleted** (pruned) | Only commit C's remaining files; the removed file is no longer searchable |
| 5 | Rename a file, ingest commit D | New path's id created; old path's id **pruned** | Only the new path; the stale old-path document is gone (no duplicate at the old path) |
| 6 | Same path from two repositories | `github:o1/r1:<path>` **and** `github:o2/r2:<path>` (distinct) | Both, isolated — neither overwrites the other |

(Under the previous commit-in-id behaviour, scenario 2, 4 and 5 would each leave the superseded version
searchable: a duplicate at the new id plus the stale old id, and removed/renamed files would persist
forever.)

**Regression tests added (9).** `test_ingestion.py` — `prune_stale_documents`: removed/renamed files are
pruned while present files are kept and the scroll filter is repository-scoped; a no-op when every file is
present; `scope_prefix` confines removal to the ingested sub-tree; malformed points (missing / non-string
path) are skipped, never deleted; stale points beyond the first scroll page are still pruned.
`test_documents_github_api.py` — the per-file document id is **stable across commits** (the SHA is absent
from the id); a complete ingestion prunes with repository-scoped filters; pruning is scoped to the ingested
subpath; **no** pruning when the file count is capped (`limit_reached`).
