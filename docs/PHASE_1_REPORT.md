# Phase 1 Report — Foundation Setup

Date: 2026-12-14. Scope: environment verification, monorepo scaffold, Docker infrastructure, FastAPI foundation, Next.js foundation. No application features, no LangChain/LangGraph, no commits.

## 1. Implementation details

### Monorepo layout (created)

```
AgentForge/
├── .env.example               # all env vars documented (root)
├── .gitignore
├── README.md                  # rewritten: overview, prereqs, install, startup, troubleshooting
├── apps/
│   └── web/                   # Next.js 16.5.1, React 19, TS, Tailwind v4, App Router
│       ├── app/page.tsx       # AgentForge landing page (dark dev theme)
│       ├── app/layout.tsx     # metadata updated
│       ├── components/backend-status.tsx  # live API status pill (polls /health, 5s)
│       └── .env.local         # NEXT_PUBLIC_API_URL (gitignored)
├── services/
│   └── api/                   # FastAPI, Python 3.12, src-layout-lite
│       ├── pyproject.toml     # deps: fastapi, uvicorn, httpx, pydantic, pydantic-settings
│       ├── .env.example
│       ├── .venv/             # created (gitignored)
│       ├── app/
│       │   ├── main.py            # create_app() factory, CORS, router wiring
│       │   ├── config.py          # pydantic-settings, env/.env driven
│       │   ├── routers/health.py  # GET /health, GET /health/ready
│       │   └── services/ollama.py # generate_response(), generate_embedding() — raw HTTP, no LC/LG
│       └── tests/
│           ├── test_health.py     # ASGI transport tests, no external deps
│           └── test_ollama.py     # live Ollama tests, auto-skip when unreachable/model missing
├── infra/
│   ├── docker-compose.yml     # qdrant + postgres + redis only (no Ollama, no apps)
│   └── .env                   # local overrides (gitignored)
└── docs/                      # existing docs preserved + this report
```

### Docker infrastructure (`infra/docker-compose.yml`)

- `qdrant/qdrant:v1.13.6` — ports 6333/6334 bound to `127.0.0.1`, volume `qdrant_data`, memory limit 1 GB, healthcheck via `/readyz`.
- `postgres:16-alpine` — port bound to `127.0.0.1:${POSTGRES_PORT}`, volume `postgres_data`, `pg_isready` healthcheck, memory limit 512 MB.
- `redis:7-alpine` — port 6379 on localhost, AOF persistence, `maxmemory 256mb` + `allkeys-lru`, `redis-cli ping` healthcheck, memory limit 384 MB.
- All services `restart: unless-stopped`, named volumes, env-driven config, resource limits set for the 16 GB host.

### FastAPI foundation

- `Settings` (pydantic-settings): Ollama host/models/timeout, API host/port/log level, CORS origins. `.env` aware, sensible defaults.
- `GET /health` → `{"status":"ok"}` (liveness).
- `GET /health/ready` → checks Ollama `/api/version`; 200 `ready` or 503 `degraded` with per-check detail.
- `app/services/ollama.py`: `generate_response(prompt, system?, model?, temperature?)` → `ChatResult` (text, model, token counts); `generate_embedding(text)` → `EmbeddingResult` (vector, model). httpx.AsyncClient, timeout from settings, `OllamaError` on any failure. Raw `/api/chat` and `/api/embed` — no framework abstraction, per plan.
- Structured logging via `logging.basicConfig` with configurable level.

### Frontend foundation

- Next.js 16.5.1 (Turbopack), React 19, TypeScript, Tailwind CSS v4, App Router.
- Landing page: dark developer aesthetic, feature grid, tech badges.
- `BackendStatus` client component: polls `GET {NEXT_PUBLIC_API_URL}/health` every 5 s, shows online/offline/checking with pulsing indicator.
- No chat UI — intentionally deferred to Phase 3.

## 2. Architecture decisions

- **Port remap for Postgres:** host `5432` is owned by a native Windows PostgreSQL service; `55432` sits inside a Windows excluded port range (Hyper-V/WSL reservation, `netsh interface ipv4 show excludedportrange`). Chose `15432` — verified free. Documented in `.env.example` and README.
- **Ollama stays native:** confirmed running on Windows (`localhost:11434`, v0.34.4). Not containerized — preserves GPU access per requirement.
- **No LangChain/LangGraph yet:** direct httpx integration first, per task spec.
- **Test strategy:** health tests always run (ASGI transport, zero deps); Ollama tests auto-skip when server unreachable or configured model not pulled — suite stays green on machines without models.
- **Next.js 16 note:** project generated with Next 16.5.1 + Tailwind v4 (`@theme` CSS-based config, `LayoutProps` typed routes). Code written against installed version's conventions.

## 3. Commands executed (verification)

| Check | Command | Result |
|---|---|---|
| Docker daemon | `docker info` | Server 29.5.3, Docker Desktop WSL2 — OK |
| Compose | `docker compose version` | v5.1.4 — OK |
| Ollama | `ollama --version`, `GET /api/version` | v0.34.4, `{"version":"0.34.4"}` — OK |
| Infra up | `docker compose up -d` | All 3 containers started (after port fix) |
| Qdrant | `curl localhost:6333/readyz` | `all shards are ready` — OK |
| Postgres | `docker exec … pg_isready` | `accepting connections` — OK |
| Redis | `docker exec … redis-cli ping` | `PONG` — OK |
| Pytest | `pytest -q` | **3 passed, 2 skipped** (skips = models not pulled) |
| Ruff | `ruff check app tests` | All checks passed |
| API live | `curl localhost:8000/health` | `{"status":"ok"}` — OK |
| API ready | `curl localhost:8000/health/ready` | `{"status":"ready","checks":{"ollama":"ok"}}` — OK |
| Chat (real model) | `generate_response(…, model="qwen3:14b")` | Returned `pong` — **OK but slow** (CPU-bound, needed 600 s timeout incl. model load) |
| Web dev | `npm run dev` + `curl localhost:3000` | HTTP 200, page renders — OK |
| Web lint | `npm run lint` | Clean, no warnings |

## 4. Problems encountered

1. **Port 5432 conflict** — native Windows `postgres` process owns it. Fixed via `POSTGRES_PORT=15432`.
2. **Port 55432 forbidden** — inside Windows excluded port range; `netsh` showed ~54k range reserved. Moved to 15432.
3. **create-next-app path error** — failed when `apps/` didn't exist; created dir, retried, succeeded.
4. **`pip install -e ".[dev]"`** — `dependency-groups.dev` is not an pip extra; installed runtime deps via `-e .`, dev tools explicitly.
5. **qwen3:14b too slow for 120 s timeout** — read-timeout on first call; succeeded with 600 s timeout. Confirms approved 3B model choice; 14B not viable for iteration on this hardware.
6. **Ruff BLE001** — broad `except Exception` in readiness probe; narrowed to `(httpx.HTTPError, OSError)`.

## 5. Known limitations / honest gaps

- **Ollama chat/embed tests skipped** — `qwen2.5:3b-instruct` and `nomic-embed-text` NOT pulled (download not yet approved). Verified chat path manually with installed `qwen3:14b` instead.
- **Embedding generation unverified end-to-end** — no embedding-capable model installed. Code path is identical in structure to chat (same client/timeout/error handling) but has not produced a real vector yet.
- **`/health/ready` only checks Ollama** — Postgres/Qdrant/Redis clients don't exist yet; checks added when clients land (Phase 2).
- **qwen3:14b remains installed** (~9.3 GB disk). Recommend `ollama rm qwen3:14b` once approved models are pulled, to free RAM/disk.
- **No auth, no persistence layer, no ingestion** — by design; Phase 2+.
- Not production-ready; dev-only configuration.

## 6. Blockers

- **Model downloads pending approval** — required to un-skip the two Ollama tests and verify embeddings.

## 7. Next milestone — Phase 2: Ingestion pipeline

- Postgres schema (sources, documents, chunks, jobs) via SQLModel/SQLAlchemy + asyncpg.
- Qdrant client + collection setup.
- ARQ/Redis job queue.
- Fetchers: GitHub repo, URL (trafilatura), file upload.
- Chunking → embed → upsert pipeline.
- Job status endpoints.

*Awaiting architectural review before any commits.*
