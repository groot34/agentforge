# Work Log — AgentForge

Chronological record of completed tasks. **Append only — never rewrite history.**
Each entry: task id, date, work completed, files, commands executed, real test results, problems,
and the git commit reference (or "none").

---

## Task 000/001 — Phase 0 (audit/planning) & Phase 1 (foundation)

**Date:** 2026-12-14
**Work completed:** Environment audit; monorepo scaffold; Docker Compose infra (Qdrant/Postgres/Redis);
FastAPI foundation (settings, health endpoints, direct Ollama integration); Next.js foundation
(landing page + backend status).
**Files created/modified:** documented in `docs/PHASE_1_REPORT.md` (README, `.gitignore`, `.env.example`,
`apps/web/*`, `services/api/*`, `infra/docker-compose.yml`, `infra/.env`, `docs/*`).
**Commands executed:** see the verification table in `docs/PHASE_1_REPORT.md` (`docker compose up -d`,
`pytest -q`, `ruff check`, `curl /health`, `curl /health/ready`, `npm run dev`, `npm run lint`).
**Tests and results:** `pytest -q` → **3 passed, 2 skipped**; ruff clean.
Chat verified once with the non-approved `qwen3:14b` (~1 min/response).
**Problems:** host port 5432 conflict (moved to 15432); port 55432 in a Windows excluded range;
`pip install -e ".[dev]"` does not install the dev group.
**Git commit:** none.

---

## Task 003 — Phase 1 architectural audit (read-only)

**Date:** 2026-12-14
**Work completed:** Read-only audit of frontend, backend, Ollama integration, Docker/security, test
coverage and Phase 2 readiness. **No code changed.**
**Files created/modified:** created `docs/PHASE_1_AUDIT.md` (only file written).
**Commands executed (read-only):** `git status` (result: *not a git repository*); `curl /api/tags`
(installed models); `curl /api/version`; `docker ps`; `pytest -q`; `ruff check`;
`npm ls --depth=0`; `npm run lint`; `npx tsc --noEmit`; port-listener checks.
**Tests and results:** `pytest` → 3 passed, 2 skipped; ruff clean; ESLint clean; `tsc` clean.
**Problems observed:** backend (:8000) and frontend (:3000) were **not running** at audit time; no `.git`;
neither approved model installed; embeddings unverified; per-call `httpx.AsyncClient`.
**Git commit:** none.

---

## Task 004 — Architectural corrections & AI agent handover system

**Date:** 2026-12-14
**Work completed:**
- **Task A (corrections):** introduced FastAPI lifespan with a shared `httpx.AsyncClient`
  (`app/clients.py`), shared with Ollama service + health checks; added Ollama input/response
  validation, an explicit validated embedding-dimension contract, and a separate embedding timeout;
  extended `Settings` with embed dim/timeout and optional `database_url`/`redis_url`/`qdrant_url`;
  clarified liveness/readiness semantics and documented that DB/Qdrant/Redis checks are pending.
- **Task A (docs):** corrected Next.js version (16.5.1) and Docker status in `docs/TECH_STACK.md`,
  added a current model-installation note, fixed the README install command and testing section.
- **Task B (handover):** created `AGENTS.md`, `docs/PROJECT_STATE.md`, `docs/DECISIONS.md`,
  `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`.
- **Task C (git readiness):** inspected ignore/env/compose files; initialized Git (no commit).

**Files created:** `services/api/app/clients.py`, `services/api/tests/test_ollama_unit.py`,
`AGENTS.md`, `docs/PROJECT_STATE.md`, `docs/DECISIONS.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`,
`docs/AGENT_HANDOFF.md`, `docs/TASK_004_REPORT.md`.
**Files modified:** `services/api/app/main.py`, `services/api/app/config.py`,
`services/api/app/services/ollama.py`, `services/api/app/routers/health.py`,
`services/api/tests/test_health.py`, `docs/TECH_STACK.md`, `README.md`,
`services/api/.env.example`.
**Commands executed:** `pytest -q`; `ruff check app tests`; `npm run lint`; `npx tsc --noEmit`;
a `TestClient` lifespan smoke check; `docker ps`; `curl /api/tags`; `git init` + `git status`.
**Tests and results:** `pytest -q` → **13 passed, 2 skipped**; ruff clean; frontend lint + typecheck clean;
lifespan start/stop confirmed (client initialised then closed); `/health` → 200, `/health/ready` → 200
(Ollama reachable).
**Problems:** none blocking. Two Ollama integration tests remain skipped (approved models not pulled).
**Git commit:** none (repository initialized; awaiting approval to commit).

---

## Task 005 — Local model installation & verification

**Date:** 2026-12-14
**Work completed:**
- Pulled the two approved Ollama models (explicit owner approval): `qwen2.5:3b-instruct` (1.9 GB) and
  `nomic-embed-text` (274 MB). `qwen3:14b` left untouched.
- Verified **chat** end to end through the Python service: `generate_response` → `"pong"`,
  model `qwen2.5:3b-instruct`; warm throughput ≈ 23.6 tok/s (26 completion tokens in 1.10 s; cold call
  7.55 s incl. model load).
- Verified **embeddings** end to end: `generate_embedding` → **768** finite floats, L2 norm ≈ 1.0;
  warm latency ≈ 3.2 s (cold 22.9 s incl. load).
- Verified **error handling**: empty prompt/text → `ValueError`; bad model (404) and unreachable host
  → `OllamaError` (chat + embed).
- Verified **Qdrant compatibility** over raw REST (no new dependency): created a 768-dim cosine
  collection, upserted a real embedding + a decoy, searched (self-similarity 1.0, decoy 0.013), then
  deleted the collection (404 afterwards). No permanent ingestion code added.
- Confirmed `/health` → 200 and `/health/ready` → 200 `{"ollama":"ok"}` via a lifespan-aware client.

**Files created/modified:** `docs/TASK_005_REPORT.md` (new); updated `README.md`, `docs/TECH_STACK.md`,
`docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`. No application
code changed.
**Commands executed:** `ollama pull qwen2.5:3b-instruct`; `ollama pull nomic-embed-text`; `ollama list`;
a one-off `services/api` verification script (chat + embeddings + error paths + Qdrant REST); `pytest -q`;
`ruff check app tests`.
**Tests and results:** `pytest -q` → **15 passed, 0 skipped** (the two previously-skipped live Ollama
integration tests now run); ruff clean.
**Problems:** none blocking. Observed cold-start latencies (7.6 s chat / 22.9 s embed) are dominated by
model load; warm latencies are the meaningful figures.
**Git commit:** none (not in scope — commit/push explicitly deferred).

---

## Task 006 — GitHub baseline & repository preparation

**Date:** 2026-12-27
**Work completed:**
- **Git audit (Task A):** confirmed branch `main`, no commits, no remotes; **50 untracked
  (non-ignored) files**; identity `groot34 <121598279+groot34@users.noreply.github.com>` (no-reply —
  no secret). Correctly ignored: `.env`, `infra/.env`, `apps/web/.env.local`, `services/api/.venv`,
  `node_modules`, `.next`, `__pycache__`, `.pytest_cache`, `.ruff_cache`, `next-env.d.ts`.
- **Repository hygiene (Task B):** extended `.gitignore` with model-weight/checkpoint patterns
  (`*.gguf`, `*.safetensors`, `*.ckpt`, `*.pt`, `*.pth`, `*.onnx`, `*.bin`, `outputs/`, `wandb/`,
  `mlruns/`), notebook checkpoints (`.ipynb_checkpoints/`) and coverage artefacts (`.coverage*`,
  `htmlcov/`, `coverage/`). No local files deleted or overwritten; both `.env.example` placeholders kept.
- **Documentation (Task C):** added the two **engineering tracks** (AI application engineering / AI
  model engineering) plus the free **Colab/Kaggle** experimentation strategy to `README.md`,
  `docs/ROADMAP.md`, `docs/DECISIONS.md` and `AGENTS.md`.
- **GitHub connection (Task D):** `gh` 2.93.0 installed and authenticated as `groot34`; remote
  `https://github.com/groot34/agentforge` exists, is **public and empty** (no refs; `git ls-remote`
  returned nothing).
- **Initial commit preparation:** staged the reviewed files with the proposed message
  `chore: initialise AgentForge project foundation`. **Not committed, not pushed.**
- Renumbered the previously-proposed "Task 006 (Qdrant integration)" to **Task 007** in `NEXT_TASK.md`.
  (That renumbering proved provisional: when Task 007 became the initial commit & push, the Qdrant work
  was renumbered once more to **Task 008** — see the Task 007 entry below.)

**Files created/modified:** `.gitignore`, `README.md`, `AGENTS.md`, `docs/ROADMAP.md`,
`docs/DECISIONS.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`,
`docs/AGENT_HANDOFF.md`, `docs/TASK_006_REPORT.md` (new). **No application code changed.**
**Commands executed:** `git status`; `git ls-files --others --exclude-standard`; `git config --list`;
`gh --version`; `gh auth status`; `gh repo view groot34/agentforge`; `git ls-remote`; `git add`
(explicit reviewed files); `git diff --cached --stat`; `git diff --cached --check`; `git grep --cached`.
**Tests and results:** no application tests run (no code changed); `git diff --cached --check` →
clean; secret scan found only documented placeholders (`change-me`, `<password>`).
**Problems:** task-numbering clash (Qdrant work renumbered to Task 007, then again to Task 008); CRLF warnings
on `git add` are expected (`core.autocrlf=true`).
**Git commit:** none (staged, awaiting explicit owner approval).

---

## Task 007 — Commit and push AgentForge foundation

**Date:** 2026-12-27
**Work completed:**
- Re-verified the frozen staged snapshot before acting: branch `main`, **51 staged files** (all `A `),
  **no unstaged/untracked changes**, `git diff --cached --check` **clean**.
- Confirmed identity `groot34 <121598279+groot34@users.noreply.github.com>` and that the remote
  repository was still **empty** (`git ls-remote` → no refs).
- Added the remote and created the initial commit, then pushed and set upstream.

**Commands executed (real results):**
- `git remote add origin https://github.com/groot34/agentforge` → ok.
- `git commit -m "chore: initialise AgentForge project foundation"` →
  root-commit `93113460a8e27b6427435cc1ac8cfc56b6c629e0`, **51 files changed, 10411 insertions(+)**.
- `git push -u origin main` → **`* [new branch] main -> main`**; `branch 'main' set up to track 'origin/main'`.
- Verification: `git branch -vv` → `main 9311346 [origin/main]`;
  `git ls-remote origin` → `refs/heads/main` = `93113460a8e27b6427435cc1ac8cfc56b6c629e0`;
  `git status` → "up to date with 'origin/main'", working tree clean;
  `gh repo view` → `isEmpty: false`, default branch `main`, `PUBLIC`.

**Files created/modified:** `docs/TASK_007_REPORT.md` (new); updated `docs/PROJECT_STATE.md`,
`docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`. **No application code changed.**
**Tests and results:** no application tests run (no code changed); `git diff --cached --check` was clean
pre-commit; push verified against the remote.
**Problems:** none. PowerShell rendered git's push progress on stderr (`NativeCommandError` cosmetic
message only); `push_exit=0` and the remote ref confirmed success. The Task 007 doc updates are a **new
uncommitted change set** (not amended, not re-committed, per instructions).
**Git commit:** `9311346` — `chore: initialise AgentForge project foundation` (pushed to `origin/main`).

---

*For live status see `docs/PROJECT_STATE.md`; for the next task see `docs/NEXT_TASK.md`.*
