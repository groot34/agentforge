# AgentForge

An open-source, local-first AI knowledge and research platform. Ingests GitHub repositories, documentation URLs, and uploaded documents; indexes them into a local vector store; and answers questions with Retrieval-Augmented Generation (RAG) and autonomous AI agents — all running on your own hardware via Ollama. No API keys, no cloud bills.

## Status

**Phase 1 — Foundation.** Monorepo scaffolded, infrastructure containers running, FastAPI backend with health endpoints and direct Ollama integration, Next.js frontend shell. Both approved local models (`qwen2.5:3b-instruct`, `nomic-embed-text`) are installed and chat + 768-dim embeddings are verified end to end. See `docs/PHASE_1_REPORT.md` for details and `docs/ROADMAP.md` for the full plan.

## Engineering tracks

AgentForge develops on two parallel tracks:

- **AI application engineering** — RAG and advanced retrieval, LangChain/LangGraph, autonomous agents and tool calling, evaluation and observability, backend engineering and deployment. This is the phased roadmap in `docs/ROADMAP.md`.
- **AI model engineering** — PyTorch and Transformers, dataset preparation, training fundamentals, LoRA/QLoRA fine-tuning, and model evaluation and quantisation.

The model-engineering track is designed to run in **free, portable notebooks** (Google Colab, Kaggle) so it never depends on this machine's 4 GB GPU or on any paid or quota-limited resource; the local GPU is used only for what it can genuinely run.

## Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Windows 11 | — | Development OS |
| Python | 3.12.x | FastAPI backend |
| Node.js | 24.x | Next.js frontend |
| npm | 10.x | Ships with Node |
| Git | 2.x | Version control |
| Docker Desktop | 29.x | Must be **running** (WSL2 backend) |
| Docker Compose | v2.x+ | Infrastructure orchestration |
| Ollama | 0.34+ | **Native Windows install** — never in Docker (GPU access) |

Hardware reference (dev machine): i5-10300H, 16 GB RAM, GTX 1650 4 GB VRAM. Models are sized for this — see `docs/TECH_STACK.md`.

## Repository layout

```
AgentForge/
├── apps/
│   └── web/               # Next.js 16 + TypeScript + Tailwind v4 frontend
├── services/
│   └── api/               # FastAPI backend (Python 3.12)
│       ├── app/
│       │   ├── main.py        # App factory, CORS, routers
│       │   ├── config.py      # Pydantic Settings (env-driven)
│       │   ├── routers/health.py
│       │   └── services/ollama.py  # Direct Ollama HTTP integration
│       └── tests/
├── infra/
│   ├── docker-compose.yml    # Qdrant + Postgres + Redis
│   └── .env                  # Local infra overrides (gitignored)
├── docs/                  # Architecture, roadmap, tech stack, guides
├── .env.example           # All environment variables documented
└── .gitignore
```

## Installation

### 1. Infrastructure (Docker)

```powershell
cd infra
copy ..\.env.example .env   # then edit values if needed
docker compose up -d
```

Services: Qdrant (`localhost:6333`), PostgreSQL (`localhost:15432`), Redis (`localhost:6379`). All bound to localhost only. Named volumes persist data.

> **Port note:** host port `15432` is used for Postgres because `5432` is occupied by a native Windows Postgres install and `55432` falls inside a Windows excluded port range on this machine. Override via `POSTGRES_PORT` in `infra/.env`.

### 2. Ollama (native Windows)

Install from <https://ollama.com/download> if missing. Then pull models:

```powershell
ollama pull qwen2.5:3b-instruct
ollama pull nomic-embed-text
ollama serve   # if not already running (usually auto-starts)
```

Verify: `curl http://localhost:11434/api/version`

### 3. Backend (FastAPI)

```powershell
cd services/api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .          # runtime deps
pip install pytest pytest-asyncio ruff   # dev tools (dev group isn't a pip extra)
copy .env.example .env    # optional; defaults work out of the box
uvicorn app.main:app --reload --port 8000
```

Endpoints: `GET /health`, `GET /health/ready`.

### 4. Frontend (Next.js)

```powershell
cd apps\web
npm install
copy .env.example ..\..\.env.example  # reference only
# create .env.local with NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev
```

Open <http://localhost:3000>. The header shows live API status (polls `/health` every 5 s).

## Environment configuration

All variables are documented in `.env.example` (root) and `services/api/.env.example`. Key ones:

- `OLLAMA_HOST`, `OLLAMA_CHAT_MODEL`, `OLLAMA_EMBED_MODEL` — Ollama connection
- `API_PORT`, `API_LOG_LEVEL`, `CORS_ORIGINS` — backend
- `NEXT_PUBLIC_API_URL` — frontend → backend URL
- `POSTGRES_*`, `QDRANT_*`, `REDIS_*` — infrastructure ports/credentials

Never commit `.env` files — they are gitignored.

## Startup summary

| Component | Command | URL |
|---|---|---|
| Infra | `cd infra && docker compose up -d` | Qdrant :6333, PG :15432, Redis :6379 |
| API | `uvicorn app.main:app --reload` (in `services/api`) | http://localhost:8000 |
| Web | `npm run dev` (in `apps/web`) | http://localhost:3000 |

## Testing

```powershell
cd services\api
.\.venv\Scripts\python -m pytest        # unit tests always run; live Ollama tests skip when models are absent
.\.venv\Scripts\python -m ruff check app tests
```

The suite has three groups: health-endpoint tests and Ollama **unit** tests (`test_ollama_unit.py`,
`httpx.MockTransport`, no server needed) always run; the live Ollama integration tests in
`test_ollama.py` run when Ollama is reachable **and** the configured chat/embedding model is pulled
(otherwise they skip). With both approved models installed the full suite runs: **15 passed**.

## Troubleshooting

- **`docker compose up` fails on port bind** — another process owns the port. Check with `Get-NetTCPConnection -LocalPort <port> -State Listen`. Windows also reserves ranges (`netsh interface ipv4 show excludedportrange protocol=tcp`); pick ports outside them.
- **`/health/ready` returns 503** — Ollama not running. Start it (`ollama serve` or launch the app).
- **Ollama 404 on chat/embed** — model not pulled yet: `ollama pull <model>`.
- **Slow responses** — expected with large models on GTX 1650. Use the recommended 3B chat model; see `docs/TECH_STACK.md`.
- **Out of memory** — 16 GB is tight with everything running. Stop unused containers (`docker compose stop`) when not needed.

## Documentation

- `docs/ARCHITECTURE.md` — system design and decisions
- `docs/ROADMAP.md` — phased implementation plan
- `docs/TECH_STACK.md` — audited hardware + stack rationale
- `docs/LEARNING_GUIDE.md` — what to learn at each phase
- `docs/PHASE_1_REPORT.md` — this phase's implementation report
