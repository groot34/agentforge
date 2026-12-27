# Task 005 Report — Local Model Installation & Verification

**Date:** 2026-12-14 · **Repository:** `D:\Project\AgentForge`
**Scope:** install and verify the two approved local models (chat + embeddings), confirm Qdrant
768-dim compatibility, run the full suite, and update the handover docs.
**Constraints honoured:** free/local-only · no paid APIs · `qwen3:14b` not used · no LangChain/LangGraph ·
Phase 2 not started · no new dependencies · **nothing committed or pushed**.

---

## 1. Models installed

Both approved models were pulled via native Windows Ollama (explicit owner approval):

| Model | Role | Size | Status |
|---|---|---|---|
| `qwen2.5:3b-instruct` | Chat | 1.9 GB | Installed & verified |
| `nomic-embed-text:latest` | Embeddings | 274 MB | Installed & verified |
| `qwen3:14b` | Not approved | 9.3 GB | Left untouched (not removed) |

`ollama list` after install:
```
NAME                       ID              SIZE      MODIFIED
nomic-embed-text:latest    0a109f422b47    274 MB    2 seconds ago
qwen2.5:3b-instruct        357c53fb659c    1.9 GB    2 minutes ago
qwen3:14b                  bdbd181c33f2    9.3 GB    3 months ago
```
Disk before/after: 152 GB free on `D:` (ample). Only the two approved models were downloaded.

## 2. Download sizes

- `qwen2.5:3b-instruct` — **1.9 GB** (report showed a ~1.9 GB blob at ~1.8–2.1 MB/s).
- `nomic-embed-text` — **274 MB**.
- Total added: **≈ 2.2 GB** (plus small manifests).

## 3. Chat verification

Exercised through the Python service (`app.services.ollama.generate_response`), not just the endpoint:

| Field | Observed |
|---|---|
| Response text | `'pong'` (prompt: "Reply with exactly one word: pong") |
| Reported model | `qwen2.5:3b-instruct` |
| Prompt tokens | 36 |
| Completion tokens | 2 |
| Cold latency | 7.55 s (includes loading the model into VRAM) |
| **Warm throughput** | **≈ 23.6 tok/s** (26 completion tokens in 1.10 s) |

The cold-call figure is dominated by model load; the warm figure is the meaningful one. Applies to the
4 GB VRAM GTX 1650 with Docker containers also running.

## 4. Embedding verification and dimensions

Exercised through `app.services.ollama.generate_embedding`:

| Check | Result |
|---|---|
| Model | `nomic-embed-text` |
| Vector length | **768** (matches `OLLAMA_EMBED_DIM`) |
| All values finite | ✅ yes |
| L2 norm | ≈ **1.0** (normalised) |
| Sample (first 5) | `[0.01345, 0.06001, -0.16465, -0.026016, 0.068518]` |
| Cold latency | 22.9 s (includes model load) |
| Warm latency | ≈ 3.2 s |

**Error handling (verified via the service):**

| Scenario | Expected | Observed |
|---|---|---|
| Empty chat prompt | `ValueError` | ✅ `ValueError` |
| Empty embedding text | `ValueError` | ✅ `ValueError` |
| Unknown model (chat & embed) | `OllamaError` | ✅ `OllamaError` (404) |
| Unreachable host (chat & embed) | `OllamaError` | ✅ `OllamaError` (connection refused) |

Backend config (`OLLAMA_EMBED_DIM=768`) matches the real output — no code change required.

## 5. Qdrant compatibility test

Performed over Qdrant's REST API (`127.0.0.1:6333`, v1.13.6) using the existing shared `httpx` — **no
new dependency added**. Temporary collection `agentforge_task005_tmp`:

| Step | Result |
|---|---|
| Create 768-dim Cosine collection | `200` → `True` |
| Upsert 2 points (real embedding + decoy) | `200` → `completed` |
| Search with the real vector | `200`; hit id=1 score **1.0**, decoy id=2 score 0.01345 |
| Collection config read-back | `{'size': 768, 'distance': 'Cosine'}`, 2 points |
| Delete collection | `200` → `True` |
| Confirm gone | `404` |

Cleanup confirmed — no permanent collection or ingestion code was introduced.

## 6. Performance observations

- **Chat:** ≈ 23.6 tok/s warm on `qwen2.5:3b-instruct`; acceptable for interactive use on this hardware.
- **Embeddings:** ≈ 3.2 s warm per text; fine for batch/async ingestion, noticeable for synchronous UI.
- **Cold starts** (first call per model) load the model into VRAM: ~7.6 s (chat), ~22.9 s (embed). Long
  idle periods will re-trigger loads; keep this in mind for the ingestion workers.
- Docker containers (Qdrant/Postgres/Redis) were running concurrently; figures include that contention.

## 7. Pytest and Ruff results

| Check | Command | Result |
|---|---|---|
| Backend tests | `.\.venv\Scripts\python.exe -m pytest -q` | **15 passed, 0 skipped** (14.84 s) |
| Backend lint | `.\.venv\Scripts\python.exe -m ruff check app tests` | **All checks passed!** |

The two previously-skipped Ollama integration tests (`test_generate_response_returns_text`,
`test_generate_embedding_returns_vector`) now **run and pass**; nothing was weakened or deleted.
Frontend lint/typecheck were unchanged by this task (no frontend edits).

## 8. Files modified

**Created:** `docs/TASK_005_REPORT.md`.
**Modified (docs only):** `README.md`, `docs/TECH_STACK.md`, `docs/PROJECT_STATE.md`,
`docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`, `docs/DECISIONS.md`,
`docs/TASK_005_REPORT.md`.
**Application code:** **unchanged** (no source/test edits were needed — the existing implementation
already handled the approved models correctly).

## 9. Remaining blockers

1. **Nothing committed.** Git is initialized (`main`, Task 004) but has **no commits**; commit/push was
   explicitly out of scope for Task 005.
2. `qwen3:14b` (~9.3 GB, not approved) remains installed and occupies disk — a candidate for removal
   once approved, but it was **not** removed automatically.

## 10. Recommended next task

**Task 008 — Qdrant integration & minimal embed-search vertical slice** (detailed in
`docs/NEXT_TASK.md`, awaiting owner approval; it was originally drafted as "Task 006", later renumbered
to "Task 007", and finally to "Task 008"). It adds the first Phase 2 dependency: a Qdrant client
via lifespan, an idempotent 768-dim Cosine collection bootstrap, and an `upsert_text` / `search`
service reusing `generate_embedding()` — proving the retrieval primitive in code before any fetchers
or chunkers. It notes a decision to make: thin REST client over the shared httpx (no new dependency)
vs. adding `qdrant-client` (needs approval). Do **not** start Phase 2 before this is approved.

---

*Stop here for architectural review. Nothing was committed or pushed.*
