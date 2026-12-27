# Phase 1 Architectural & Code Audit

Read-only audit of AgentForge Phase 0/1 before Phase 2 begins.
Date: 2026-12-14. Auditor scope: frontend, backend, Ollama integration, Docker/security,
test coverage, Phase 2 readiness.

**No code was modified. No commits, no pushes, no downloads, no dependency installs.**

Severity scale used throughout: **Critical / High / Medium / Low / Informational**.
Every finding is tagged **[VERIFIED]** (reproduced during this audit) or **[POTENTIAL]**
(suspected from reading code/config, not reproduced).

---

## 1. Executive summary

Phase 1 produced a clean, well-structured scaffold. Code quality tooling is green and the
three infrastructure containers are healthy. However, several stated "Phase 1 complete"
claims are **environment-dependent and currently do not hold**, and the audit surfaced
architectural gaps that must be closed before Phase 2.

Headline results (all re-verified in this audit):

| Check | Claimed | Actually observed | Status |
|---|---|---|---|
| Docker infra | 3 healthy | 3 healthy (`agentforge-postgres/qdrant/redis`) | PASS |
| PostgreSQL host port | 15432 | `127.0.0.1:15432->5432` | PASS |
| Ollama reachable | running | `v0.34.4`, `127.0.0.1:11434` | PASS |
| FastAPI `/health` | OK | **port 8000 not listening — API not running** | FAIL (env) |
| Next.js app | running | **port 3000 not listening — web not running** | FAIL (env) |
| Pytest | 3 passed, 2 skipped | 3 passed, 2 skipped (8.99s) | PASS |
| Ruff | clean | `All checks passed!` (0.17.7) | PASS |
| ESLint | clean | clean | PASS |
| TypeScript (`tsc --noEmit`) | not stated | clean (exit 0) | PASS |
| Approved chat model `qwen2.5:3b-instruct` | pulled? | **NOT installed** | FAIL |
| Approved embed model `nomic-embed-text` | pulled? | **NOT installed** | FAIL |
| Embedding generation | "not verified" | **still unverified** (no embed model) | OPEN |
| Git repository | "no commits" | **no `.git` at all — repo not initialized** | FAIL |
| Git commits | none | none (no repo) | PASS (vacuously) |

Most important conclusions:

1. **The backend and frontend are not currently running.** Only Docker infra and Ollama are
   up. Any "live" claims from the Phase 1 report describe a previous session, not the current state.
2. **Neither approved model is installed.** Only `qwen3:14b` is present. The configured-default
   chat model (`qwen2.5:3b-instruct`) will 404 against the live Ollama, and **embedding generation
   remains completely unverified end to end.** This is the single biggest blocker for Phase 2.
3. **No Git repository exists.** `.gitignore` files are present but inert; "no commits" is
   accurate only because nothing has been initialized.
4. **The HTTP client is not managed by application lifespan** — a fresh `httpx.AsyncClient` is
   constructed on every Ollama/health call. It is correctly closed (no leak), but there is no
   connection pooling and no app-scoped client. This must be fixed before Phase 2 adds DB/Qdrant/Redis clients.
5. No **Critical** security defects were found. Infra ports are bound to `127.0.0.1`, named
   volumes persist data, all services have healthchecks and `restart: unless-stopped`.
6. The frontend is internally consistent on Next.js 16.5.1 (lint + typecheck clean). The version
   drift from the planned Next.js 15 is benign but leaves documentation inconsistent.

No Critical findings. Recommended gating items before Phase 2: pull the two approved models and
verify embeddings, initialize Git, add lifespan-managed clients, and wire the embedding dimension
to Qdrant.

---

## 2. Frontend review

Files inspected: [package.json](file:///d:/Project/AgentForge/apps/web/package.json),
[package-lock.json](file:///d:/Project/AgentForge/apps/web/package-lock.json),
[next.config.ts](file:///d:/Project/AgentForge/apps/web/next.config.ts),
[tsconfig.json](file:///d:/Project/AgentForge/apps/web/tsconfig.json),
[eslint.config.mjs](file:///d:/Project/AgentForge/apps/web/eslint.config.mjs),
[app/layout.tsx](file:///d:/Project/AgentForge/apps/web/app/layout.tsx),
[app/page.tsx](file:///d:/Project/AgentForge/apps/web/app/page.tsx),
[app/globals.css](file:///d:/Project/AgentForge/apps/web/app/globals.css),
[components/backend-status.tsx](file:///d:/Project/AgentForge/apps/web/components/backend-status.tsx),
[.env.local](file:///d:/Project/AgentForge/apps/web/.env.local),
[.gitignore](file:///d:/Project/AgentForge/apps/web/.gitignore), [AGENTS.md](file:///d:/Project/AgentForge/apps/web/AGENTS.md).

### 2.1 Installed versions [VERIFIED]

`npm ls --depth=0` in `apps/web`:

| Package | Installed | Declared range |
|---|---|---|
| `next` | 16.5.1 | `16.5.1` (pinned) |
| `react` | 19.3.1 | `19.3.1` (pinned) |
| `react-dom` | 19.3.1 | `19.3.1` (pinned) |
| `tailwindcss` | 4.3.3 | `4.3.3` (pinned) |
| `eslint-config-next` | 16.5.1 | `16.5.1` (pinned) |
| `eslint` | (v10 line) | `^10` |
| `@tailwindcss/turbopack` | 4.3.3 | `4.3.3` (pinned) |
| `typescript` | 5.x | `^5` |
| `@types/node` | 20.x | `^20` |

`package-lock.json` confirms these exact resolutions (`next` at lock line 5117-5118,
`react`/`react-dom` at 5549/5558, `tailwindcss` at 6162, `eslint-config-next` at 3277).

### 2.2 Why Next.js 16.5.1 instead of the planned Next.js 15 [VERIFIED]

Root cause: **version drift at scaffold time, not a deliberate choice.** [`package.json`](file:///d:/Project/AgentForge/apps/web/package.json#L12-L24)
pins `next: 16.5.1`, and the code was then written against that installed version's conventions:

- [`next.config.ts`](file:///d:/Project/AgentForge/apps/web/next.config.ts#L5-L6) sets
  `cacheComponents: true` and `partialPrefetching: true` — Next.js 16-era config keys.
- [`app/layout.tsx`](file:///d:/Project/AgentForge/apps/web/app/layout.tsx#L21) uses the global
  `LayoutProps<"/">` typed-route helper (Next.js 15.5+/16 codegen), not the plain prop type.
- [`AGENTS.md`](file:///d:/Project/AgentForge/apps/web/AGENTS.md) was auto-generated by the local
  Next.js CLI to warn that "this is NOT the Next.js you know".

`create-next-app` (invoked as `@latest` per the Phase 1 report) installs the current stable
release, which by scaffold time was 16.5.1. The plan ([docs/TECH_STACK.md](file:///d:/Project/AgentForge/docs/TECH_STACK.md#L45) and #L67)
still specifies "Next.js 15".
→ **Finding F-FE-1 (Low, docs): planned/runtime version mismatch.**

### 2.3 Compatibility assessment [VERIFIED]

The frontend is internally consistent with 16.5.1:
- `npm run lint` (eslint) → clean, no warnings.
- `npx tsc --noEmit` → exit 0.
- React 19.3.1 is compatible with Next 16.5.1; `eslint-config-next@16.5.1` exactly matches the
  framework version.
- `tsconfig` correctly includes `.next/types/**/*.ts` and `.next/dev/types/**/*.ts` for typed routes.

No compatibility defect found. The only caveat is that Next.js 16 is newer than most model
training data and the referenced docs; future contributors should read `node_modules/next/dist/docs/`
before editing (the `AGENTS.md` warning applies). **Do not downgrade** unless there is a concrete
reason — the current code depends on 16-only APIs (`LayoutProps`, `cacheComponents`).

### 2.4 Unnecessary dependencies [VERIFIED]

None found. Each declared dependency is referenced:
- `@tailwindcss/turbopack` — used by the Turbopack CSS rule in [`next.config.ts`](file:///d:/Project/AgentForge/apps/web/next.config.ts#L7-L14).
- `tailwindcss` — `@import "tailwindcss";` in [`globals.css`](file:///d:/Project/AgentForge/apps/web/app/globals.css#L1).
- `eslint-config-next` — imported by [`eslint.config.mjs`](file:///d:/Project/AgentForge/apps/web/eslint.config.mjs#L2-L3).
- `@types/*`, `typescript` — standard toolchain.

Only nit: `@types/node` is `^20` while the runtime is Node 24. Types-only, no runtime effect.
→ **Finding F-FE-2 (Informational): `@types/node` pinned to a Node major older than the runtime.**

### 2.5 Backend status component [VERIFIED]

[`components/backend-status.tsx`](file:///d:/Project/AgentForge/apps/web/components/backend-status.tsx) is
correct and safe:
- Client component, polls `${API_URL}/health` every 5s with a 4s `AbortSignal.timeout` (lines 17-28).
- Cleanup is correct: `cancelled` flag + `clearInterval` (lines 29-33) — no state update after unmount, no leaked interval.
- Fallback `API_URL = http://localhost:8000` (line 7) matches the backend default.

Minor: this hardcoded fallback duplicates `NEXT_PUBLIC_API_URL` from [`.env.local`](file:///d:/Project/AgentForge/apps/web/.env.local);
and the check has no backoff. → **Finding F-FE-3 (Informational): duplicated API URL fallback; fixed-interval polling.**

### 2.6 Other frontend notes [VERIFIED]

- Landing page ([`page.tsx`](file:///d:/Project/AgentForge/apps/web/app/page.tsx)) is static, no data fetching, no XSS surface (`FEATURES` is a local const array).
- No chat/ingestion UI yet (intentionally deferred). No unnecessary client components.
- `apps/web/README.md` is still the default `create-next-app` boilerplate — cosmetic.

---

## 3. Backend review

Files inspected: [app/main.py](file:///d:/Project/AgentForge/services/api/app/main.py),
[app/config.py](file:///d:/Project/AgentForge/services/api/app/config.py),
[app/routers/health.py](file:///d:/Project/AgentForge/services/api/app/routers/health.py),
[app/services/ollama.py](file:///d:/Project/AgentForge/services/api/app/services/ollama.py),
[pyproject.toml](file:///d:/Project/AgentForge/services/api/pyproject.toml), and all tests.

### 3.1 Application initialisation [VERIFIED]

[`create_app()`](file:///d:/Project/AgentForge/services/api/app/main.py#L12-L35) is a clean factory:
configures logging, builds the `FastAPI` instance, adds CORS, includes the health router.
Problem: **there is no `lifespan` context manager at all.** No startup/shutdown hooks exist, so
there is no place where app-scoped clients can be created and disposed.

→ **Finding F-BE-1 (Medium, architecture): no application lifespan / no managed client lifecycle.**

### 3.2 Configuration management & Pydantic Settings [VERIFIED]

[`config.py`](file:///d:/Project/AgentForge/services/api/app/config.py) uses `pydantic-settings`
`BaseSettings` with `.env` support, `extra="ignore"`, and an `@lru_cache` `get_settings()` (lines 32-33).
Defaults are sensible and env-driven:
- Ollama host/models/timeout (lines 16-19), API host/port/log level, CORS (lines 22-25).
- `cors_origin_list` property parses a comma-separated string (lines 27-29) — good.

Gaps:
- **No DB/Qdrant/Redis settings** (DATABASE_URL, QDRANT_URL, REDIS_URL), no upload limits, no chunking params.
  These are required by Phase 2 but are only present as *commented* placeholders in `services/api/.env.example`.
  → **Finding F-BE-2 (Medium, Phase 2): settings model is incomplete for ingestion.**
- **No validation** on `api_port` range, `cors_origins` format, or `ollama_host` scheme. `extra="ignore"`
  silently drops typos in env var names (e.g. `OLLAMA_CHAT_MODLE`) with no warning.
  → **Finding F-BE-3 (Low): no config validation; typo'd env keys silently ignored.**
- `get_settings()` is cached; because there is no `.env` file in `services/api` (audit found only
  `.env.example`), the **runtime uses the built-in defaults**. → **Finding F-BE-4 (Informational).**

### 3.3 Environment variable handling [VERIFIED]

`.env` is loaded relative to the process CWD (`env_file=".env"`, [config.py L10](file:///d:/Project/AgentForge/services/api/app/config.py#L10)).
This is CWD-sensitive: running uvicorn from a different directory silently loses the `.env`.
→ **Finding F-BE-5 (Low): `.env` resolution depends on the working directory.**

### 3.4 HTTP client & connection management [VERIFIED — key finding]

Both Ollama functions and the readiness probe construct a **new `httpx.AsyncClient` per call**:
- [`ollama.py` L62](file:///d:/Project/AgentForge/services/api/app/services/ollama.py#L62) (chat)
- [`ollama.py` L94](file:///d:/Project/AgentForge/services/api/app/services/ollama.py#L94) (embed)
- [`health.py` L33](file:///d:/Project/AgentForge/services/api/app/routers/health.py#L33) (readiness)

Assessment:
- **Not a resource leak** — each client is inside `async with`, so it is closed correctly.
- **But** there is no connection pooling, no keep-alive reuse across requests, and no single place
  to configure limits/retries/proxies. Under Phase 2 load (per-chunk embedding calls, per-fetch HTTP),
  per-call client creation is wasteful and will fragment timeouts.
- The readiness probe also hardcodes `timeout=5.0` instead of using `settings.ollama_timeout_seconds`.

→ **Finding F-BE-6 (Medium, architecture/performance): clients are per-call, not lifespan-managed.**
This is exactly the pattern the audit brief asked to check, and the answer is: **not managed correctly.**

### 3.5 Timeout handling [VERIFIED]

`ollama_timeout_seconds` defaults to `120.0` and is shared by chat and embeddings
([`ollama.py` L62, L94](file:///d:/Project/AgentForge/services/api/app/services/ollama.py#L62)).
The Phase 1 report documents that `qwen3:14b` needed ~600s (first-call model load), i.e. the default
is too short for larger models. For the approved 3B model it should be fine, but:
- embeddings and chat should not share one timeout (embedding is fast and should fail fast);
→ **Finding F-BE-7 (Low): single shared timeout for chat and embeddings.**

### 3.6 Exception handling [VERIFIED]

[`ollama.py`](file:///d:/Project/AgentForge/services/api/app/services/ollama.py#L61-L68) wraps calls in
`try/except httpx.HTTPError`, and `raise_for_status()` ensures non-2xx (including the model-missing 404)
becomes `HTTPStatusError` → `OllamaError`. Good typed-error boundary.
Remaining gap: `resp.json()` can raise `ValueError` on a malformed 200 body, which is **not** caught
(only `httpx.HTTPError` is). → **Finding F-BE-8 (Low): malformed-JSON responses are unhandled (would 500).**

### 3.7 Response validation [VERIFIED]

Responses are read with silent `.get()` defaults:
[`ollama.py` L71](file:///d:/Project/AgentForge/services/api/app/services/ollama.py#L71) defaults chat
text to `""`. A structurally valid but unexpected payload returns an **empty answer with no error**.
The embed path does validate emptiness ([L102-104](file:///d:/Project/AgentForge/services/api/app/services/ollama.py#L102-L104)),
which is good, but there is no schema/Pydantic validation of the raw payloads.
→ **Finding F-BE-9 (Medium): LLM responses are not schema-validated; empty text can pass silently.**

### 3.8 Empty input handling [VERIFIED]

Neither `generate_response(prompt="")` nor `generate_embedding(text="")` guards against empty/whitespace
input. Empty strings are forwarded to Ollama. → **Finding F-BE-10 (Medium): no empty/blank input validation.**

### 3.9 Health endpoints [VERIFIED]

- `GET /health` → `{"status":"ok"}` (liveness) — [health.py L15-18](file:///d:/Project/AgentForge/services/api/app/routers/health.py#L15-L18). Correct and cheap.
- `GET /health/ready` → checks **only** Ollama `/api/version`, returns 200 `ready` / 503 `degraded`
  with per-check detail ([health.py L21-45](file:///d:/Project/AgentForge/services/api/app/routers/health.py#L21-L45)). Correct structure; catches `(httpx.HTTPError, OSError)`.
- Gap: Postgres/Qdrant/Redis are not checked (documented as deferred). Phase 2 must extend this.
→ **Finding F-BE-11 (Medium, Phase 2): readiness does not cover the data stores it will depend on.**

### 3.10 Async implementation [VERIFIED]

All I/O paths are correctly `async` with `await` on httpx; no blocking calls inside coroutines;
no `asyncio.run` in library code. `asyncio_mode = "auto"` in pytest config. No async defects found.

### 3.11 API exposure / security [VERIFIED / POTENTIAL]

- `api_host` default is `0.0.0.0` ([config.py L22](file:///d:/Project/AgentForge/services/api/app/config.py#L22))
  → the API binds to **all interfaces** with **no authentication**. CORS restricts browsers, but CORS
  does not stop non-browser clients on the same LAN. Acceptable for local dev; note before any network use.
  → **Finding F-BE-12 (Medium, security posture, dev-only): API exposed on 0.0.0.0 without auth.**
- CORS: `allow_origins` from settings (default single origin `http://localhost:3000`), with
  `allow_credentials=True, allow_methods=["*"], allow_headers=["*"]` ([main.py L26-32](file:///d:/Project/AgentForge/services/api/app/main.py#L26-L32)).
  Because origins are not `*`, credentials are fine. → **Finding F-BE-13 (Low): wildcard methods/headers are broader than needed; tighten when endpoints grow.**

### 3.12 Test coverage (backend detail lives in §6)

`pytest -q` → **3 passed, 2 skipped** — reproduced. See §6.

---

## 4. Ollama integration review

Files inspected: [app/services/ollama.py](file:///d:/Project/AgentForge/services/api/app/services/ollama.py),
[app/config.py](file:///d:/Project/AgentForge/services/api/app/config.py).

### 4.1 Live environment [VERIFIED]

`GET http://localhost:11434/api/version` → `{"version":"0.34.4"}`.
`GET /api/tags` → installed models:

| Model | Size | Family | Quant | Notes |
|---|---|---|---|---|
| `qwen3:14b` | 9.28 GB | qwen3 | Q4_K_M | **Not an approved model**; 14.8B, CPU-bound/slow on this hardware |

**Neither approved model is installed:**
- `qwen2.5:3b-instruct` — **absent**
- `nomic-embed-text` — **absent**

→ **Finding F-OL-1 (High, blocker): approved models not present; configured default chat model is unavailable; embeddings unverifiable.**

### 4.2 Endpoints & request shape [VERIFIED]

- `generate_response` → `POST {host}/api/chat`, `stream: false`, `messages` with optional system role,
  `options.temperature` ([ollama.py L54-63](file:///d:/Project/AgentForge/services/api/app/services/ollama.py#L54-L63)). **Endpoint and payload correct** for the native Ollama API.
- `generate_embedding` → `POST {host}/api/embed` with `{"model", "input": text}`
  ([ollama.py L91-95](file:///d:/Project/AgentForge/services/api/app/services/ollama.py#L91-L95)). `/api/embed`
  is the current batch endpoint and is supported by Ollama 0.34.4. **Correct.**
- Reads `data["embeddings"][0]`; guards empty vectors ([L102-104](file:///d:/Project/AgentForge/services/api/app/services/ollama.py#L102-L104)). Correct.

### 4.3 Model configuration [VERIFIED]

Fully configurable: `ollama_chat_model` / `ollama_embed_model` in settings
([config.py L17-18](file:///d:/Project/AgentForge/services/api/app/config.py#L17-L18)), plus per-call
`model=` override ([ollama.py L48, L89](file:///d:/Project/AgentForge/services/api/app/services/ollama.py#L48)).

### 4.4 Does the implementation support the approved models without code changes? [VERIFIED — code]

**Yes, at the code level.** The defaults already point at `qwen2.5:3b-instruct` and `nomic-embed-text`,
and both calls accept a `model` override. **The only requirement is to pull the two models** —
no source changes needed. This cannot be *runtime*-verified until the models are installed.
→ **Finding F-OL-2 (Informational): approved models are already the code defaults.**

### 4.5 Embedding dimensions [VERIFIED gap]

`nomic-embed-text` produces **768-dim** vectors. The code returns the vector as-is and **does not
assert or expose the dimension**. Phase 2 Qdrant collections must be created with a matching size;
a mismatch causes upsert failures. → **Finding F-OL-3 (Medium, Phase 2): embedding dimension is not validated or surfaced.**

### 4.6 Timeouts / empty input / errors

See §3.5 (F-BE-7), §3.6 (F-BE-8), §3.7 (F-BE-9), §3.8 (F-BE-10) — these all apply to the Ollama layer.

### 4.7 Honest status

- Chat path **exercised in Phase 1** with the (non-approved) `qwen3:14b` — reported ~1 min/response. Not re-run in this audit (per instruction).
- **Embedding path has never produced a real vector.** It must not be reported as working.

---

## 5. Docker and security review

Files inspected: [infra/docker-compose.yml](file:///d:/Project/AgentForge/infra/docker-compose.yml),
[infra/.env](file:///d:/Project/AgentForge/infra/.env),
[.env.example](file:///d:/Project/AgentForge/.env.example),
[services/api/.env.example](file:///d:/Project/AgentForge/services/api/.env.example),
[.gitignore](file:///d:/Project/AgentForge/.gitignore), [apps/web/.gitignore](file:///d:/Project/AgentForge/apps/web/.gitignore).

### 5.1 Live container state [VERIFIED]

`docker ps`:

| Container | Status | Ports |
|---|---|---|
| `agentforge-postgres` | Up (healthy) | `127.0.0.1:15432->5432/tcp` |
| `agentforge-qdrant` | Up (healthy) | `127.0.0.1:6333-6334->6333-6334/tcp` |
| `agentforge-redis` | Up (healthy) | `127.0.0.1:6379->6379/tcp` |

(An unrelated container from another project is also present; out of scope.)

### 5.2 Port bindings [VERIFIED — good]

All three services bind to `127.0.0.1` explicitly
([compose L7-8](file:///d:/Project/AgentForge/infra/docker-compose.yml#L7-L8), [#L31](file:///d:/Project/AgentForge/infra/docker-compose.yml#L31), [#L54](file:///d:/Project/AgentForge/infra/docker-compose.yml#L54)),
so they are **not reachable from the LAN**. Good default-deny posture.
- Qdrant exposes both HTTP 6333 and gRPC 6334. The Python `qdrant-client` can prefer gRPC; exposing both
  is reasonable. → **Finding F-DK-1 (Informational): 6334 gRPC is exposed; drop it if Phase 2 uses REST only.**

### 5.3 Why Postgres maps to host 15432 [VERIFIED]

Explained in [README](file:///d:/Project/AgentForge/README.md#L58) and [PHASE_1_REPORT](file:///d:/Project/AgentForge/docs/PHASE_1_REPORT.md#L63):
1. Host `5432` is already owned by a **native Windows PostgreSQL** install (consistent with the unrelated
   container observed at `127.0.0.1:5433->5432`, and the README note).
2. `55432` falls **inside a Windows excluded port range** (Hyper-V/WSL reservation — `netsh interface ipv4 show excludedportrange protocol=tcp`).
3. `15432` was chosen as a free port.

Confirmed live: `127.0.0.1:15432->5432`. Overridable via `POSTGRES_PORT` in `infra/.env`. This is a
correct, well-documented workaround — **not a defect.**

### 5.4 Volumes / persistence [VERIFIED — good]

Named volumes `qdrant_data`, `postgres_data`, `redis_data`
([compose L9, L32, L55, L69-72](file:///d:/Project/AgentForge/infra/docker-compose.yml#L69-L72)) →
data survives container recreation. Redis additionally runs AOF (`--appendonly yes`).

### 5.5 Health checks & restart policy [VERIFIED — good]

- Qdrant `/readyz` via bash `/dev/tcp`, Postgres `pg_isready`, Redis `redis-cli ping`
  ([compose L15-20, L38-43, L58-63](file:///d:/Project/AgentForge/infra/docker-compose.yml#L15-L20)). All observed `(healthy)`.
- `restart: unless-stopped` on all three ([L5, L29, L52](file:///d:/Project/AgentForge/infra/docker-compose.yml#L5)). Good.

### 5.6 Resource limits [POTENTIAL]

Limits are declared under `deploy.resources.limits.memory`
([compose L21-24, L44-47, L64-67](file:///d:/Project/AgentForge/infra/docker-compose.yml#L21-L24)).
`deploy` is a Swarm-oriented block; depending on the Compose implementation, these limits may be
**ignored under plain `docker compose up`**. → **Finding F-DK-2 (Low): verify limits are enforced (`docker stats`) or use top-level `mem_limit`/`cpus`.** Not reproduced.

### 5.7 Credentials & secret exposure [VERIFIED / mixed]

- Postgres credentials come from `${POSTGRES_USER|POSTGRES_PASSWORD|POSTGRES_DB}` with **placeholder defaults**
  ([compose L35-37](file:///d:/Project/AgentForge/infra/docker-compose.yml#L35-L37)). Both `.env.example`
  and `infra/.env` ship the same **placeholder** value for the password.
  → **Finding F-DK-3 (Medium, hardening): the DB password is a well-known placeholder default in both compose and the committed example; set a real value before any non-local use.** *(No secret values are reproduced in this report.)*
- **Secret files are gitignored, but there is no Git repository to enforce it.** [Root `.gitignore`](file:///d:/Project/AgentForge/.gitignore#L17-L20)
  ignores `.env` and `.env.*` while un-ignoring `!.env.example`. `apps/web/.gitignore` (L34) ignores `.env*`.
  Since `Test-Path .git` → **False**, these rules are currently inert. → **Finding F-DK-4 (High, workflow): repo not initialized; secret-ignore protection is not active.** Must `git init` before any commit.
- `apps/web/.gitignore` uses `.env*` with **no** `!.env.example` negation — any future `apps/web/.env.example`
  would be silently ignored. → **Finding F-DK-5 (Low).**
- No `.dockerignore` files exist. Not needed yet (no app Dockerfiles), but required once images are built. → **Finding F-DK-6 (Informational).**

### 5.8 Ollama not containerized [VERIFIED — intentional & correct]

Ollama runs natively on Windows (port 11434, `127.0.0.1`) to preserve GPU access, per the plan.
Consistent across README/TECH_STACK/compose. No issue.

### 5.9 Unnecessary exposed ports

None. Everything is loopback-bound; only Postgres's remap (documented) deviates from defaults.

---

## 6. Test coverage analysis

Files: [tests/test_health.py](file:///d:/Project/AgentForge/services/api/tests/test_health.py),
[tests/test_ollama.py](file:///d:/Project/AgentForge/services/api/tests/test_ollama.py), config in [pyproject.toml](file:///d:/Project/AgentForge/services/api/pyproject.toml#L28-L30).

### 6.1 Actual run [VERIFIED]

```
.\.venv\Scripts\python.exe -m pytest -q
..ss.                                                                    [100%]
3 passed, 2 skipped in 8.99s
```

There are **5 test functions total** (2 health + 3 Ollama).

### 6.2 Which 2 are skipped, and exactly why [VERIFIED]

Skipped:
1. `test_generate_response_returns_text` ([test_ollama.py L48-55](file:///d:/Project/AgentForge/services/api/tests/test_ollama.py#L48-L55))
2. `test_generate_embedding_returns_vector` ([test_ollama.py L58-64](file:///d:/Project/AgentForge/services/api/tests/test_ollama.py#L58-L64))

Mechanism: the module-level `skipif` only checks whether **Ollama is reachable**
([test_ollama.py L42-45](file:///d:/Project/AgentForge/services/api/tests/test_ollama.py#L42-L45)).
Ollama **is** reachable, so modules are collected. Each test then calls `_model_present(...)`
([L31-34](file:///d:/Project/AgentForge/services/api/tests/test_ollama.py#L31-L34)) and **skips because the
approved models are not pulled** (§4.1). So the skip reason is *missing models*, not an unreachable server —
the in-test skip reason string says "model not pulled", which is accurate.

Passed: `test_health_returns_ok`, `test_ready_returns_status`, `test_ollama_error_on_bad_model`
(the last uses a bogus model name and asserts `OllamaError`, exercising one real error path).

### 6.3 Missing tests [VERIFIED gaps]

| Gap | Why it matters | Severity |
|---|---|---|
| Embedding **dimension** assertion (expect 768) | Qdrant collection size must match; silent mismatch breaks Phase 2 | **High** |
| `generate_embedding` **success** path (currently skipped) | Embeddings never verified end to end | **High** |
| Empty / whitespace input for both functions | No validation exists (F-BE-10) | Medium |
| Non-2xx and **malformed-JSON** handling | Only the bad-model 404 path is covered | Medium |
| `/health/ready` **forced 503** path | Test only asserts `status_code in (200, 503)` ([test_health L23-30](file:///d:/Project/AgentForge/services/api/tests/test_health.py#L23-L30)) — never forces degraded | Medium |
| **Config validation** (bad port, CORS parsing, unknown env) | No coverage of `Settings`/`cors_origin_list` | Medium |
| Readiness payload **shape** (per-check keys/values) | Only presence of `status`/`checks` asserted | Low |
| `generate_response` success correctness (content) | Only non-empty text asserted when it runs | Low |

### 6.4 Honesty note

The suite is intentionally self-skipping so it stays green on machines without models — a reasonable
Phase 1 choice. But it means **green ≠ verified**: two of the most important behaviors (chat success,
embedding success) are currently *not exercised*. Do not treat the green run as evidence that embeddings work.

---

## 7. Identified bugs and risks

Ordered by severity. "Bug" = verified defect; "Risk" = potential/needs confirmation.

### Critical
- **None.**

### High
- **F-OL-1 [VERIFIED] — Approved models not installed.** Neither `qwen2.5:3b-instruct` nor
  `nomic-embed-text` present; only `qwen3:14b`. The API's configured default chat model will fail
  against the live server, and embeddings cannot be verified. Blocks Phase 2 embedding/ingestion work.
- **F-DK-4 [VERIFIED] — No Git repository.** `Test-Path .git` = False. Ignore rules for `.env`/secrets
  are inert, and "no commits" is only true because nothing is initialized. `git init` must precede any commit.
- **Test gap — Embedding success + dimension unverified** (§6.3). Highest-value missing test.

### Medium
- **F-BE-6 [VERIFIED] — HTTP clients are per-call, not lifespan-managed.** New `AsyncClient` in
  [ollama.py L62/L94](file:///d:/Project/AgentForge/services/api/app/services/ollama.py#L62) and
  [health.py L33](file:///d:/Project/AgentForge/services/api/app/routers/health.py#L33). No pooling/reuse;
  no app-scoped client. Correctly closed, so not a leak, but architecturally wrong for Phase 2.
- **F-BE-1 [VERIFIED] — No `lifespan` handler** in [main.py](file:///d:/Project/AgentForge/services/api/app/main.py#L12-L35);
  nowhere to manage future DB/Qdrant/Redis clients.
- **F-BE-9 [VERIFIED] — LLM responses not schema-validated;** malformed 200 yields empty text silently.
- **F-BE-10 [VERIFIED] — No empty/blank input validation** in `generate_response`/`generate_embedding`.
- **F-BE-11 [VERIFIED] — `/health/ready` checks only Ollama;** data stores unchecked.
- **F-BE-2 [VERIFIED] — Settings lacks DB/Qdrant/Redis/ingestion config.**
- **F-OL-3 [VERIFIED] — Embedding dimension not validated/surfaced** (nomic = 768).
- **F-BE-12 [VERIFIED] — API binds `0.0.0.0` with no auth** (dev-only exposure).
- **F-DK-3 [VERIFIED] — Placeholder DB password** in compose defaults and committed example.

### Low
- **F-BE-5 — `.env` resolution is CWD-dependent.**
- **F-BE-7 — Single shared 120s timeout for chat and embeddings.**
- **F-BE-8 — Malformed-JSON (`ValueError`) not caught.**
- **F-BE-3 — No config validation; typo'd env keys silently ignored (`extra="ignore"`).**
- **F-BE-13 — CORS wildcard methods/headers** broader than necessary.
- **F-FE-1 — Docs say Next.js 15, runtime is 16.5.1** ([TECH_STACK.md L45/L67](file:///d:/Project/AgentForge/docs/TECH_STACK.md#L45)).
- **F-DK-2 [POTENTIAL] — `deploy.resources.limits` may be ignored** outside Swarm; verify enforcement.
- **F-DK-5 — `apps/web/.gitignore` lacks `!.env.example`.**
- **README install note** — `pip install -e ".[dev]"` doesn't install the dev dependency group
  (documented in [PHASE_1_REPORT #4](file:///d:/Project/AgentForge/docs/PHASE_1_REPORT.md#L93)); README still leads with it ([README L78](file:///d:/Project/AgentForge/README.md#L78)).

### Informational
- **F-OL-2** — Approved models are already the code defaults; only a `pull` is needed.
- **F-DK-1** — Qdrant gRPC 6334 exposed; drop if unused.
- **F-DK-6** — No `.dockerignore` (not needed until app images exist).
- **F-FE-2** — `@types/node@^20` vs Node 24.
- **F-FE-3** — Duplicated API URL fallback; fixed-interval polling without backoff.
- **TECH_STACK.md** still records "Docker daemon not running" ([L21](file:///d:/Project/AgentForge/docs/TECH_STACK.md#L21)) — stale; daemon is up.
- `qwen3:14b` occupies ~9.3 GB and is not approved — candidate for removal once approved models land.
- **Current runtime state:** API (:8000) and web (:3000) are **not running**; only Docker infra + Ollama are up.

---

## 8. Recommended corrections

Ordered by priority. **None are implemented in this audit.**

### Must-do before Phase 2 code
1. **Pull approved models** (`qwen2.5:3b-instruct`, `nomic-embed-text`) with explicit approval, then
   run the two skipped tests to **verify embeddings end to end** and confirm the 768-dim output. *(Resolves F-OL-1, embedding gap.)*
2. **`git init`** the repository so `.gitignore` protects `.env` before any file is committed. *(Resolves F-DK-4.)*
3. **Add a `lifespan` manager** in `create_app()` and create one shared `httpx.AsyncClient` there;
   inject/reuse it in `ollama.py` and `health.py` instead of per-call construction. *(Resolves F-BE-1, F-BE-6.)*
4. **Record the embedding dimension** for the configured model and use it when creating Qdrant
   collections. *(Resolves F-OL-3.)*

### Should-do with Phase 2 work
5. Extend `Settings` with `DATABASE_URL`/`QDRANT_URL`/`REDIS_URL`, upload limits, and chunk params;
   add validation + `extra="forbid"` (or explicit aliases) to catch typo'd env keys. *(F-BE-2, F-BE-3.)*
6. Extend `/health/ready` to include Postgres/Qdrant/Redis once their clients exist. *(F-BE-11.)*
7. Give embeddings their own (shorter) timeout; keep chat timeout configurable. *(F-BE-7.)*
8. Validate non-empty input and validate/raise on malformed LLM responses instead of defaulting to `""`. *(F-BE-9, F-BE-10, F-BE-8.)*
9. Add the missing tests in §6.3 — prioritize embedding dimension and forced-degraded readiness.

### Hardening / docs
10. Replace the placeholder DB password and document a rotation path; consider Docker secrets later. *(F-DK-3.)*
11. Bind the API to `127.0.0.1` in local dev, or add auth before exposing on `0.0.0.0`. *(F-BE-12.)*
12. Reconcile docs: update `TECH_STACK.md` Next.js version and Docker-daemon note; fix the README
    install command; add `!.env.example` to `apps/web/.gitignore`. *(F-FE-1, F-DK-5, README note, stale note.)*
13. Verify `deploy.resources.limits` are enforced (or switch to `mem_limit`) and consider dropping
    Qdrant gRPC 6334 if unused. *(F-DK-2, F-DK-1.)*

---

## 9. Phase 2 readiness assessment

Question: can the current architecture support each Phase 2 capability? Assessment below is based on
reading the code/config; nothing was implemented.

| # | Capability | Ready? | Required changes |
|---|---|---|---|
| 1 | GitHub repository ingestion | Partial | No fetcher code. `httpx` available; needs GitHub API client + optional token in settings. No redesign. |
| 2 | Documentation URL ingestion | Partial | Needs an HTML→text extractor (`trafilatura`/readability) — **not a current dependency**. SSRF guards required (Phase 6 note). |
| 3 | File uploads | No | Needs `python-multipart`, size/MIME validation; no upload endpoint yet. |
| 4 | Document chunking | No | Needs a splitter (`langchain-text-splitters`/`tiktoken`) — **not a dependency**; chunk params not in settings. |
| 5 | Embedding generation | Code ready / runtime unverified | `generate_embedding` exists and defaults to `nomic-embed-text`, but the **model is not installed** and the path is unverified (§4.7). |
| 6 | Qdrant upserts | No | `qdrant-client` **not a dependency**; no collection creation; must use 768-dim + payload indexes. |
| 7 | PostgreSQL metadata | No | No `SQLAlchemy`/`SQLModel` + `asyncpg`; no schema/models/migrations; `DATABASE_URL` absent. |
| 8 | Redis background jobs (ARQ) | No | `arq` **not a dependency**; no worker process; `REDIS_URL` absent. |

### Architectural changes required before implementation
- **Client lifecycle (gating):** add `lifespan` and shared clients for Ollama, Postgres, Qdrant, Redis (F-BE-1/F-BE-6).
- **Configuration:** extend `Settings` with data-store URLs, GITHUB token, upload limits, chunk params (F-BE-2).
- **Dependencies to add (with approval):** `qdrant-client`, `sqlalchemy`/`sqlmodel` + `asyncpg` (+ Alembic optional), `arq`, `trafilatura`, `python-multipart`, `tiktoken`/`langchain-text-splitters`.
- **Observability/readiness:** extend `/health/ready` to the new dependencies (F-BE-11).
- **Vector contract:** fix embedding dimension (768) and design Qdrant payload schema for citations (F-OL-3).
- **Workflow:** `git init` and commit the Phase 1 baseline before Phase 2 begins (F-DK-4).

### Verdict

The architecture is **compatible with Phase 2 without redesign**. The modular-monolith shape,
async FastAPI, `pydantic-settings` config, direct Ollama client, and the three healthy data-store
containers are the right foundation. However, Phase 2 is **not yet unblocked**: the approved models
are missing, embeddings are unverified, there is no client lifecycle management, and none of the
Phase 2 data-store/queue dependencies exist. Close the four **must-do** items in §8 first.

**Overall Phase 1 status: code quality PASS; environment/verification INCOMPLETE.**

---

*End of audit. No files were changed except this report; no commits or pushes were made.*
