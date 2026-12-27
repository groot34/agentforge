# Agent Handoff — AgentForge

Onboarding guide for a **completely new coding agent** (or human) joining this repository.
It assumes no access to previous conversations or account-specific memory. Everything you need is
in the repository.

---

## 1. What AgentForge is

An open-source, local-first AI knowledge and research platform. It will ingest GitHub repositories,
documentation URLs and uploaded files, index them locally, and answer questions with RAG and
autonomous AI agents. All inference runs locally via Ollama — no API keys, no cloud bills.

**Current stage:** Phase 1 (foundation) complete, with Task 004 architectural corrections, Task 005
model verification, Task 006 repository preparation, and Task 007 initial commit & push. Phase 2
(ingestion) has not started.

The project runs two parallel **engineering tracks**: AI application engineering (the phased roadmap)
and AI model engineering (PyTorch/Transformers, LoRA/QLoRA, evaluation, quantisation) in free,
portable Colab/Kaggle notebooks. See `README.md` and `docs/ROADMAP.md`.

## 2. Where the repository is

```
D:\Project\AgentForge
```

Windows 11. Backend: `services/api` (Python 3.12). Frontend: `apps/web` (Node 24).
Infrastructure: `infra` (Docker Compose). Docs: `docs`.

## 3. Read these first (in order)

1. `AGENTS.md` — the rules you must follow (conventions, security, testing, git, dependency policy).
2. `docs/PROJECT_STATE.md` — what exists right now, what is tested, what is unverified, current blockers.
3. `docs/NEXT_TASK.md` — the only task you are allowed to work on next.
4. `docs/DECISIONS.md` — why the architecture is the way it is (read before proposing changes).
5. `docs/ARCHITECTURE.md` and `docs/ROADMAP.md` — system design and the phased plan.
6. `docs/PHASE_1_AUDIT.md` — findings that motivated Task 004.
7. `docs/WORK_LOG.md` — what previous tasks actually did.

## 4. How to understand current status

`docs/PROJECT_STATE.md` is authoritative. Key facts:

- Three infra containers (Qdrant, PostgreSQL 16, Redis 7) are expected to be healthy; Ollama runs
  natively on Windows at `127.0.0.1:11434`.
- **Both approved models are installed** (`qwen2.5:3b-instruct`, `nomic-embed-text`) and chat +
  768-dim embeddings have been verified end to end. `qwen3:14b` is also present but **not approved**.
- Backend tests: **15 passed, 0 skipped** (the two live Ollama integration tests now run).
- **Initial commit is done and pushed.** Branch `main` tracks `origin/main`; the foundation commit is
  `9311346` (`chore: initialise AgentForge project foundation`). Remote
  `https://github.com/groot34/agentforge` is public and no longer empty. The Task 007 doc updates are a
  separate, uncommitted change set.
- The FastAPI API and the Next.js web app are **not** started by `docker compose`; run them manually.

## 5. How to run the project

**Infrastructure (Docker Desktop must be running):**
```powershell
cd infra
copy ..\.env.example .env   # first time only; edit if needed
docker compose up -d
```
Ports (localhost only): Qdrant 6333/6334, PostgreSQL **15432**, Redis 6379.

**Backend:**
```powershell
cd services\api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
pip install pytest pytest-asyncio ruff
uvicorn app.main:app --reload --port 8000
```
Endpoints: `GET /health` (liveness) and `GET /health/ready` (readiness — Ollama only so far).

**Frontend:**
```powershell
cd apps\web
npm install
# create .env.local with NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev            # http://localhost:3000
```

**Ollama (native):** must be running for `/health/ready` and any model call.

## 6. How to execute tests

```powershell
cd services\api
.\.venv\Scripts\python.exe -m pytest -q          # expect: 15 passed
.\.venv\Scripts\python.exe -m ruff check app tests
```
```powershell
cd apps\web
npm run lint
npx tsc --noEmit
```
Ollama **unit** tests (`tests/test_ollama_unit.py`) use `httpx.MockTransport` and always run. The live
integration tests (`tests/test_ollama.py`) run because the approved models are installed; they skip
only if Ollama is down or a model is removed.
**Report exactly what ran — never claim untested functionality works.**

## 7. What must not be changed

- Do not download models or run `qwen3:14b` without explicit approval.
- Do not introduce LangChain/LangGraph yet.
- Do not start Phase 2 or add new infrastructure.
- Do not add unnecessary dependencies or any paid service.
- Do not downgrade Next.js.
- Do not delete existing documentation.
- Do not commit or push without explicit approval.
- Preserve the existing architecture and module boundaries; extend, don't rewrite.

## 8. The currently approved task

See `docs/NEXT_TASK.md`. Tasks 005 (model verification), 006 (GitHub baseline & repository
preparation) and 007 (initial commit & push) are **complete** — the foundation commit `9311346` is on
`origin/main`. The next task (Task 008 — Qdrant integration & minimal embed-search vertical slice) is
**proposed and awaiting owner approval**. Do not begin Phase 2 work, commit, or push until it is approved.

## 9. How to update documentation after you finish

After completing a task:

1. Append an entry to `docs/WORK_LOG.md` (task id, date, work, files, commands, **real** results, problems, commit).
2. Update `docs/PROJECT_STATE.md` (phase, implemented/tested/unverified status, blockers).
3. Replace `docs/NEXT_TASK.md` with the next approved task.
4. Add an entry to `docs/DECISIONS.md` if you made an architectural decision.
5. Write `docs/TASK_<id>_REPORT.md` if the task requested a report.

Documentation must reflect the actual repository state — no aspirational or untested claims.

---

*If anything here conflicts with `AGENTS.md`, `AGENTS.md` wins. If reality conflicts with the docs,
report the discrepancy rather than silently "fixing" it.*
