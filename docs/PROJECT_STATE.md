# Project State — AgentForge

Single source of truth for the current repository state. Update after every task.
**Last updated:** 2026-12-27 (Task 007).

> Legend: **Implemented** = code exists · **Tested** = executed and observed passing ·
> **Unverified** = code exists but has not produced a real result yet. Never assume a piece of
> functionality works just because code exists.

---

## 1. Current phase

**Phase 1 — Foundation, with Task 004 corrections and Task 005 model verification applied.**
Phases 0 (audit/planning) and 1 (scaffold) are complete. Phase 2 (ingestion pipeline) has **not** started.
Task 006 (GitHub baseline & repository preparation) and Task 007 (initial commit & push) are complete:
repository hygiene, the two engineering tracks in the docs, and the initial foundation commit
**committed and pushed** to `origin/main` (see §11).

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
| Frontend | Next.js landing page + backend status indicator | Implemented, Tested (lint + typecheck) |
| Infra | Qdrant + PostgreSQL 16 + Redis 7 via Docker Compose | Implemented, running (healthy) |
| Infra | Qdrant 768-dim cosine collection (create/insert/search) | Verified manually over REST; **no client code yet** |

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
│       │   ├── main.py           # app factory + lifespan
│       │   ├── config.py         # pydantic-settings
│       │   ├── clients.py        # shared httpx.AsyncClient factory + dependency
│       │   ├── routers/health.py # /health, /health/ready
│       │   └── services/ollama.py# generate_response(), generate_embedding()
│       ├── tests/                # test_health.py, test_ollama.py, test_ollama_unit.py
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
| Node.js / npm | 24.12.0 / 10.8.0 |
| Next.js / React | 16.5.1 / 19.3.1 |
| TypeScript / Tailwind CSS | 5.x / 4.3.3 |
| ESLint / eslint-config-next | ^10 / 16.5.1 |
| Docker / Compose | 29.5.3 / v5.1.4 |
| Qdrant / PostgreSQL / Redis (images) | `qdrant/qdrant:v1.13.6` / `postgres:16-alpine` / `redis:7-alpine` |
| Ollama | 0.34.4 (native Windows) |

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
| `agentforge-postgres` | **15432** → 5432 | healthy |
| `agentforge-qdrant` | 6333 (HTTP), 6334 (gRPC) | healthy |
| `agentforge-redis` | 6379 | healthy |

Ollama listens on `127.0.0.1:11434` (native, not containerised).
The FastAPI API (`:8000`) and Next.js web (`:3000`) are **not** started by the infrastructure — run them manually.

## 7. Verified test results

`services/api`, command `.\.venv\Scripts\python.exe -m pytest -q` on 2026-12-14 (Task 005):

```
15 passed, 0 skipped
```

- All tests now run: health tests, the readiness-degraded test, the `httpx.MockTransport` Ollama unit
  tests, **and** the two live Ollama integration tests (which previously skipped because the approved
  models were not pulled).
- `ruff check app tests` → **clean**. Frontend `npm run lint` → clean; `npx tsc --noEmit` → clean.

Live model verification (Task 005, native Ollama 0.34.4):

| Check | Observed |
|---|---|
| Chat (`qwen2.5:3b-instruct`) | `"pong"`; warm ≈ **23.6 tok/s** (26 tokens in 1.10 s) |
| Embedding (`nomic-embed-text`) | **768** floats, all finite, L2 norm ≈ 1.0; warm ≈ 3.2 s |
| Empty input | `ValueError` (chat + embed) |
| Bad model / unreachable host | `OllamaError` (chat + embed) |
| `/health` | 200 `{"status":"ok"}` |
| `/health/ready` | 200 `{"status":"ready","checks":{"ollama":"ok"}}` |
| Qdrant 768-dim cosine | create → upsert 2 pts → search (self-sim 1.0, decoy 0.013) → delete (404 after) |

## 8. Known limitations (honest)

- **No persistence/ingestion code** — the 768-dim Qdrant check was done by hand over REST; there is no
  Qdrant/Postgres/Redis client, schema, collection bootstrap, chunker, or job queue yet.
- `/health/ready` checks **Ollama only**; Postgres/Qdrant/Redis checks are pending until their clients exist.
- No authentication; API binds `0.0.0.0` in the default config (dev-only).
- No Dockerfiles / application containers (planned for a later phase).
- Chat was validated with a short prompt only; long-context and streaming behaviour are untested.

## 9. Current blockers

None blocking. The initial commit is **committed and pushed** (Task 007). The docs updated after the
push are a new, uncommitted change set — deliberately left for review (no amend; no second commit).
`qwen3:14b` (~9.3 GB, not approved) still occupies disk but was not touched.

## 10. What is implemented vs. tested vs. unverified (summary)

- **Implemented + Tested (live):** settings/config, lifespan HTTP client, health endpoints, Ollama chat
  and 768-dim embeddings against the approved models, Ollama validation & error paths, frontend shell.
- **Verified manually (no code):** Qdrant 768-dim cosine create/insert/search.
- **Not implemented:** ingestion, chunking, Qdrant/Postgres/Redis clients, ARQ jobs, RAG, agents.

## 11. Git & remote status (Task 007)

| Item | Value |
|---|---|
| Branch | `main` (tracks `origin/main`) |
| Initial commit | `93113460a8e27b6427435cc1ac8cfc56b6c629e0` (`chore: initialise AgentForge project foundation`) |
| Remote | `origin` → `https://github.com/groot34/agentforge` (public) |
| Remote HEAD | `93113460a8e27b6427435cc1ac8cfc56b6c629e0` (matches local) |
| Push | `git push -u origin main` → `9311346` pushed; upstream set |
| Working tree | clean at push time (51 files committed) |

After the push, the handover docs were updated for Task 007, producing a **new uncommitted change set**
that was intentionally **not** amended into the commit and **not** committed.
