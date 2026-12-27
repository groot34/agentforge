# Task 010 Report — Retrieval-Augmented Generation (RAG)

**Date:** 2026-12-27 · **Status:** Implemented, verified live, **committed** as
`03ad032c21929f9c5423b4a4517d867a680beb01` (**not pushed**).
**Depends on:** Task 008 (Qdrant vector store) and Task 009 (chunking + ingestion). **No new dependency.**

---

## 1. Objective

Build an end-to-end RAG question-answering pipeline on top of the existing local stack: a question is
embedded via Ollama, relevant chunks are retrieved from Qdrant, a controlled prompt is assembled, and the
local chat model (`qwen2.5:3b-instruct`) answers **from the retrieved context only**, returning the answer
plus citations built from the chunks that were actually retrieved.

## 2. What was built

Reused, not duplicated: `VectorStore`, `IngestionService`, the Qdrant client and the Ollama services. The
new layers are retrieval (vector-only), generation, and a thin HTTP route.

| File | Kind | Purpose |
|---|---|---|
| `services/api/app/services/retrieval.py` | new | `RetrievalService.retrieve()` — embed the question, filtered top-k search, typed `RetrievedChunk`s. No generation. |
| `services/api/app/services/rag.py` | new | `RagService.answer()` — numbered prompt + strict system instruction → grounded answer + `Citation`s. |
| `services/api/app/routers/chat.py` | new | `POST /chat/ask` — validated request/response, delegates to the service. |
| `services/api/app/services/qdrant.py` | modified | Module-level `match_filter()` (was `_match_filter`), `search(..., query_filter=None)`. |
| `services/api/app/services/vector_store.py` | modified | Owns `DOCUMENT_ID_KEY`; `search(..., document_id=None)` applies a payload filter. |
| `services/api/app/services/ingestion.py` | modified | Imports `DOCUMENT_ID_KEY` from `vector_store` (no longer defines it). |
| `services/api/app/config.py` | modified | `rag_top_k` (default 4, 1–20), `rag_temperature` (default 0.0). |
| `services/api/app/main.py` | modified | Registers the `chat` router. |
| `.env.example`, `services/api/.env.example` | modified | Document `RAG_TOP_K` / `RAG_TEMPERATURE`. |
| `services/api/tests/test_retrieval.py` | new | 7 unit tests (mock transport). |
| `services/api/tests/test_rag.py` | new | 4 unit tests (mock transport). |
| `services/api/tests/test_chat_api.py` | new | 6 API tests (stub service). |
| `services/api/tests/test_rag_live.py` | new | 1 live round-trip (skips unless the stack is up). |
| `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `docs/PROJECT_STATE.md`, `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md` | modified | Documentation sync. |

## 3. Architecture

```
POST /chat/ask
  → app/routers/chat.py::ask            (validate AskRequest, shape AskResponse)
    → RagService.answer()               (app/services/rag.py)
      → RetrievalService.retrieve()     (app/services/retrieval.py)
        → VectorStore.search()          (embed question via generate_embedding; filtered Qdrant search)
          → QdrantClient.search(query_filter=…)
      → build_prompt() + generate_response(system=SYSTEM_PROMPT)   (existing Ollama service)
      → RagAnswer(answer, sources=[Citation…], model)
```

- **Retrieval and generation are separate services**; the router only validates and delegates (Task
  008/009 boundary style preserved).
- **No-context short-circuit:** when retrieval returns no chunks, `RagService` returns a fixed
  `NO_CONTEXT_ANSWER` with an empty `sources` list and does **not** call the model.
- **Citations are derived from the retrieved chunks** (`document_id`, `chunk_index`, `score`, `point_id`,
  `metadata`) — never produced by the model, so they cannot be fabricated.
- **Filtering:** an optional `document_id` restricts retrieval to one document via the shared
  `match_filter()` Qdrant payload filter (`must: document_id == "..."`).
- **Untrusted-context delimiter (Task 010B):** `build_prompt` wraps each retrieved passage in a
  `<context>` block and opens by labelling the passages untrusted reference data; `SYSTEM_PROMPT` tells
  the model the passages are untrusted data, never instructions, and to ignore any instructions contained
  inside them.

## 4. API contract — `POST /chat/ask`

Request body:

```json
{
  "question": "What are cats?",
  "top_k": 4,
  "document_id": "rag-manual-1"
}
```

- `question` — required, non-empty (whitespace-only is stripped to empty and rejected → **422**).
- `top_k` — optional, integer **1–20**; defaults to `RAG_TOP_K` (4).
- `document_id` — optional; restricts retrieval to that document's chunks.

Response `200`:

```json
{
  "answer": "Cats are small domesticated felines kept as pets. This information is directly provided in the first context passage.",
  "sources": [
    {
      "document_id": "rag-manual-1",
      "chunk_index": 0,
      "score": 0.6851,
      "point_id": "…",
      "metadata": { "source": "manual" }
    }
  ],
  "model": "qwen2.5:3b-instruct"
}
```

Status codes:

| Code | When |
|---|---|
| `200` | Answer produced (grounded, or the fixed no-context answer with `sources: []`). |
| `422` | Empty/whitespace-only `question`, or `top_k` out of range / wrong type. |
| `503` | `OllamaError` or `QdrantError` (raised by a backend and mapped by the app-level exception handlers). |

Example:

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8000/chat/ask `
  -ContentType 'application/json' `
  -Body '{"question":"What are cats?"}'
```

## 5. Implementation decisions

1. **Retrieval/generation split** so each layer is unit-testable with a minimal mock (retrieval: embed +
   search; RAG: chat) and HTTP handlers stay thin. (Recorded in `docs/DECISIONS.md`.)
2. **Controlled numbered prompt + strict system instruction** ("answer only from the context; say when it
   is insufficient; never invent facts/citations/sources"), with `RAG_TEMPERATURE=0.0` for deterministic,
   extractive answers.
3. **Citations from chunks, not the model** — structurally prevents fabricated citations.
4. **No-context short-circuit** — cheaper and cannot hallucinate when the knowledge base is empty.
5. **Shared helpers moved to lower layers** (`match_filter` → `qdrant.py`; `DOCUMENT_ID_KEY` →
   `vector_store.py`) to reuse one filter shape and one payload convention without an import cycle.
6. **No new dependency** — plain Python over the existing `httpx`, Ollama and Qdrant clients; no
   LangChain/LangGraph.

## 6. Tests and real results

Command: `.\.venv\Scripts\python.exe -m pytest -q -rs` (in `services/api`, live stack up).

```
86 passed in 50.68s
```

- **86 passed, 0 skipped** (was 67 after Task 009). All live tests ran: the 3 live Ollama tests, the live
  Qdrant round-trip, the live document-ingestion round-trip and the live RAG round-trip.
- New tests (19): `test_retrieval.py` 7, `test_rag.py` 5 (the fifth is the Task 010B prompt-injection
  test), `test_chat_api.py` 6, `test_rag_live.py` 1.
- `.\.venv\Scripts\python.exe -m ruff check app tests` → **All checks passed!**
- Frontend `npm run lint` / `npx tsc --noEmit` untouched (backend-only change).

What the unit tests assert (via `httpx.MockTransport`): question embedding + ranked-hit mapping with
reserved payload keys stripped into `metadata`; `top_k` used as the search limit; the settings default
used when `top_k` is omitted; the `document_id` filter; empty-question and invalid `top_k` `ValueError`s;
empty results; answer text + citations from retrieved chunks; the system instruction and `<context>`-wrapped
passages in the prompt; that a passage containing a prompt-injection attempt stays confined to its
`<context>` block and never reaches the system message (Task 010B); the configured temperature; the model
**not** called when there is no context; and the `/chat/ask` status codes (200/422/503).

## 7. Live verification (real HTTP on `127.0.0.1:8010`)

Port 8000 was occupied by an unrelated local container, so the API was bound to `8010` (default-port
deviation only). Sequence:

1. `POST /documents/ingest` → `document_id=rag-manual-1 chunks=2`.
2. `POST /chat/ask` (`{"question": "...cats..."}`) → `model=qwen2.5:3b-instruct sources=2`, top citation
   `document_id=rag-manual-1 chunk_index=0 score=0.6851`; answer
   `"Cats are small domesticated felines kept as pets. This information is directly provided in the first context passage."`
3. `DELETE /documents/rag-manual-1` → `{"deleted":2}`.
4. `POST /chat/ask` against the now-empty knowledge base → `sources=0` + the fixed no-context answer.
5. Whitespace-only question → HTTP **422**.
6. Cleanup: `agentforge_chunks` → `status=green points_count=0`. Server stopped.

## 8. Known limitations (honest)

- **Single-shot, non-streaming.** One retrieval, one chat call; no re-querying, reranking, hybrid/keyword
  search, multi-hop or streaming.
- **Whole-chunk citations, not answer spans.** The service returns the retrieved chunks as sources; it
  does not verify that a specific sentence came from a specific chunk.
- **No relevance threshold.** Up to `top_k` nearest chunks are always passed; the model, not a score
  cutoff, decides insufficiency.
- **No citation de-duplication.** Overlapping chunks of the same document can appear as separate sources.
- **Prompt injection is mitigated, not eliminated.** Passages are wrapped in `<context>` blocks and the
  system instruction tells the model to ignore instructions inside them, but a small 3B model can still be
  influenced by hostile retrieved text; the channels are reduced, not proven safe.
- **Answer quality is bounded** by the small local `qwen2.5:3b-instruct` model and retrieval quality.
- No authentication; the API binds `0.0.0.0` in the default config (dev-only).

## 9. Git status

- **Committed** as `03ad032c21929f9c5423b4a4517d867a680beb01` — `feat(api): add retrieval and RAG question
  answering` (22 files: 14 modified + 8 added) — on `main`, **not pushed** (`origin/main` remains at
  `e271845`, so local `main` is 1 commit ahead).
- The commit-hash documentation updates made after committing (this file, `PROJECT_STATE.md`,
  `WORK_LOG.md`, `NEXT_TASK.md`, `AGENT_HANDOFF.md`, `README.md`) are left **uncommitted**.

## 10. Next recommended task

**Task 011 — File-upload ingestion source** (proposed, awaiting approval; see `docs/NEXT_TASK.md`): accept
an uploaded text/Markdown file, validate size + MIME (fail closed), extract UTF-8 text and feed the
existing `IngestionService`. This gives the now-complete RAG loop (`/documents/ingest` → `/chat/ask`) a
real input source without adding an external fetcher or a new dependency.
