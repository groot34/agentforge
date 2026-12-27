# Task 018 Report — RAG retrieval quality audit

**Date:** 2026-12-27
**Status:** Complete — audited, baseline established, one justified improvement implemented, regression
tests added, validated (backend `pytest` **335 passed, 0 skipped** live; Ruff clean). **Committed and
pushed** (`7bf8395` feature + `3062d4a` docs); owner-reviewed and published.
**Scope guardrails honoured:** no new dependency, no reranking model, no external/paid service, no
LangChain/LangGraph, no rewrite of the retrieval architecture, no API-contract change, no change to the
Ollama/Qdrant integrations or to synchronous behaviour.

---

## 1. Retrieval architecture findings

The RAG path is `POST /chat/ask` (`app/routers/chat.py`) → `RagService` (`app/services/rag.py`) →
`RetrievalService` (`app/services/retrieval.py`) → `VectorStore.search` (`app/services/vector_store.py`)
→ `QdrantClient.search` (`app/services/qdrant.py`).

| Question (from the brief) | Finding |
|---|---|
| How embeddings & similarity scores are used | The question is embedded with the approved `nomic-embed-text` (768-dim) via the shared Ollama path; Qdrant returns **cosine** similarity scores on each hit. The score was carried through to the citation (`SourceModel.score`) but was **never used as a gate**. |
| How `top_k` is applied | Applied as Qdrant's `limit` (`settings.rag_top_k`, default 4; request `top_k` 1–20 overrides). It caps the number of hits returned; it does not decide relevance. |
| Whether similarity thresholds exist | **No.** `QdrantClient.search` sent no `score_threshold`, and `RetrievalService` did no post-filtering. Every one of the 4 nearest chunks was returned regardless of score. |
| How irrelevant chunks are handled | They were **not** handled — a weak match was returned and passed to the model as context. |
| Whether duplicate/overlapping chunks affect context | The chunker (`chunk_overlap=100`) repeats text across adjacent chunks, but each chunk is a **distinct Qdrant point** with its own id/index, so no identical-point duplication occurs and no de-duplication step exists (nor is one currently needed). |
| How document filtering works | An optional `document_id` becomes a Qdrant payload filter (`match_filter(DOCUMENT_ID_KEY, document_id)`) applied inside `VectorStore.search`; it restricts retrieval to one document. Unchanged by Task 018. |
| How retrieved context is assembled | `build_prompt` numbers the chunks as `<context>` blocks in **descending score** order (the order Qdrant returns them), with the question appended. Ordering was already correct. |
| Whether citation metadata is preserved | **Yes, accurately.** Citations are built from the retrieved chunks themselves (never from the model); `RetrievalService._to_chunk` strips reserved payload keys (`document_id`, `chunk_index`, `chunk_count`, `text`) so caller metadata does not leak into `metadata`. Verified by the Task 010/018 tests. |
| How insufficient-context is determined | Solely by `if not chunks:` in `RagService.answer`. With no relevance gate, this branch was effectively **unreachable for a populated collection**: there is always at least one nearest neighbour, so the model was always called. |

## 2. Baseline evaluation results (before any change)

A deterministic evaluation was added at
`services/api/tests/test_retrieval_quality.py`. It replaces only the two collaborators that need a live
stack — a `_FakeStore` returns **controlled, fixed** scored hits per known question (honouring `limit`
and the `document_id` filter), and an `httpx.MockTransport` serves `/api/chat` — while the **real**
`RetrievalService` and `RagService` run on top. No model download, no live service, no paid API.

Synthetic corpus: `doc-cats`, `doc-planets`, `doc-python`. Questions: `Q_CATS` (answer present),
`Q_MIXED` (two documents), `Q_UNRELATED` (not in the knowledge base).

Baseline = `rag_min_score == 0.0` (the floor disabled ⇒ the pre-Task-018 behaviour):

| Dimension | Baseline observation |
|---|---|
| Relevant retrieval | `Q_CATS` → `[cats-0 (0.83), cats-1 (0.71)]`, one document — correct. |
| **Irrelevant-query rejection** | `Q_UNRELATED` → **all three weak hits returned** (`cats-0` 0.14, `planets-0` 0.09, `python-0` 0.05); `RagService` called the model and returned **non-empty `sources`**. The honest no-context path did not fire. |
| Multi-document retrieval | `Q_MIXED` → `[cats-0 (0.77), planets-0 (0.72), cats-1 (0.54)]`, both documents present, descending score — correct. |
| Document filtering | `retrieve(Q_MIXED, document_id=CATS_ID)` → only `cats-*` — correct. |
| Citation correctness | Each `SourceModel` matched its `RetrievedChunk` exactly (point id, document id, chunk index, score); caller metadata (`{"source": "cats.txt"}`) preserved, reserved keys stripped — correct. |
| Insufficient-context | Only fired when the store returned **nothing at all**; unreachable for a non-empty collection. |

## 3. Defects identified

1. **No relevance gate (genuine defect).** Retrieval always returned up to `top_k` nearest chunks with
   no similarity threshold, so an unrelated question could be answered from weak noise while still
   emitting citations. Demonstrated by `test_baseline_without_floor_admits_irrelevant_chunks`.
2. **Ineffective insufficient-context decision (genuine defect, consequence of #1).** Because it was
   decided purely by `if not chunks`, a populated knowledge base could never reach the honest
   no-context reply. Demonstrated by the same baseline test (the model *was* called for a question the
   knowledge base could not answer).

Investigated but **not** defects (recorded, deliberately not "fixed"):
- Duplicate/overlapping chunks — chunks are distinct points with distinct ids/indices; no duplication
  observed, so no de-duplication logic was added (speculative complexity).
- Context ordering — already descending by score.
- Citation accuracy — already correct; sources always derived from the real chunks.

## 4. Improvements implemented and why

One focused improvement, the smallest change that fixes both defects at once:

- **`Settings.rag_min_score` (default `0.3`, range 0.0–1.0; `0.0` disables)** in
  `services/api/app/config.py`. Conservative default (a *noise floor*, not an aggressive cut), because
  `nomic-embed-text` similarity is corpus-dependent.
- **`RetrievalService._apply_relevance_floor`** in `services/api/app/services/retrieval.py` drops every
  chunk whose score is **below** the floor before returning. A chunk exactly equal to the floor is kept
  (`>=`).

Why this single change is sufficient and justified:
- It adds the missing relevance gate (defect #1).
- Because `RagService` already short-circuits on an empty chunk list, the same change makes the
  insufficient-context reply genuinely reachable (defect #2) — no second code path was needed.
- It preserves the API contracts (`AskResponse`/`SourceModel` unchanged), the citation structure, the
  local-first architecture, the Ollama/Qdrant integrations and the synchronous behaviour.
- It adds **no** dependency and applies the floor in `RetrievalService`, not in Qdrant, so the search
  request stays as it was.
- Default `0.3` was chosen conservatively: the live RAG round-trip (see §6) clears it comfortably
  (a genuinely relevant chunk scored ≈ 0.69), while the baseline's noise hits (0.05–0.14) are rejected.

`RagService.answer`'s docstring was updated to state that the insufficient-context answer also applies
when every retrieved chunk falls below the floor. No behaviour beyond the floor was changed.

### Regression tests added
`services/api/tests/test_retrieval.py` — `_settings`/`_service` now take `min_score` (default 0.3) and:
- `test_retrieve_drops_chunks_below_relevance_floor`
- `test_retrieve_floor_disabled_returns_every_hit`
- `test_retrieve_floor_equal_score_is_kept`

`services/api/tests/test_retrieval_quality.py` — the evaluation, including the baseline-vs-shipped
contrast (`test_baseline_without_floor_admits_irrelevant_chunks` vs
`test_irrelevant_question_is_rejected_by_floor`).

## 5. Before/after comparison (same evaluation, deterministic)

| Case | Baseline (`min_score=0.0`) | Shipped (`min_score=0.3`) |
|---|---|---|
| `Q_UNRELATED` retrieved chunks | `[cats-0 0.14, planets-0 0.09, python-0 0.05]` | `[]` |
| `Q_UNRELATED` `sources` | non-empty (noise) | `[]` |
| `Q_UNRELATED` answer | model-generated from noise | `NO_CONTEXT_ANSWER` |
| `Q_UNRELATED` model calls | 1 (`/api/chat`) | 0 |
| `Q_CATS` retrieved chunks | `[cats-0 0.83, cats-1 0.71]` | `[cats-0 0.83, cats-1 0.71]` (unchanged) |
| `Q_MIXED` retrieved chunks | `[cats-0, planets-0, cats-1]` | `[cats-0, planets-0, cats-1]` (unchanged) |
| `document_id=CATS_ID` filter | only `cats-*` | only `cats-*` (unchanged) |
| Citation mapping | exact | exact (unchanged) |

The improvement is **demonstrated**, not asserted: the unrelated question is rejected only under the
floor, and every relevant-retrieval, multi-document, filtering and citation result is unchanged.

## 6. Test and Ruff results

Commands (run in `services/api`, live stack up: API + Qdrant + Ollama + Redis):

```
.\.venv\Scripts\python.exe -m pytest -q -rs   ->  335 passed, 0 skipped   (live integration tests ran)
.\.venv\Scripts\ruff.exe check app tests      ->  All checks passed!      (exit 0)
```

- Focused run of the Task 018 files (`test_retrieval.py` + `test_retrieval_quality.py`): **30 passed**.
- The full suite grew from the Task 015 baseline of 323 to **335** (2 net new evaluation tests, 3 new
  regression tests, plus the pre-existing suite) with **0 skips** — Ollama/Qdrant/Redis were up, so the
  live tests ran (including the live RAG round-trip, which passes with the default `0.3` floor).
- Frontend was **not** touched by Task 018, so `npm run lint` / `npx tsc --noEmit` were not re-run.

## 7. Remaining limitations (honest)

- **The floor is a heuristic, not a relevance model.** A single global cosine cutoff cannot be optimal
  for every corpus; `0.3` is deliberately conservative and may still admit a weakly-relevant chunk, or
  (for a dense, topically-uniform corpus) reject a genuine-but-low-scoring one. It is configurable and
  can be disabled (`0.0`).
- **Retrieval is still dense-only and single-shot** — no hybrid/BM25 keyword leg, no reranking, no
  re-querying, no multi-hop and no streaming. Answer quality remains bounded by the small local
  `qwen2.5:3b-instruct`.
- **Citations are whole-chunk references, not answer spans** — the service still does not verify that a
  specific sentence came from a specific chunk.
- **No cross-document de-duplication** beyond the floor; overlapping chunks of one document can still
  appear as separate sources when they all clear the floor.
- **The evaluation is synthetic and controlled** — it fixes the scored hits rather than embedding real
  documents, so it proves pipeline behaviour (gating, filtering, citation mapping, insufficient-context
  handling), not absolute retrieval quality on a real corpus.
- **`top_k` is a hard cap, not adaptive** — a document with more than `top_k` relevant chunks is
  truncated to the nearest `top_k`.

## 8. Files

- **Modified:** `services/api/app/config.py` (`rag_min_score`); `services/api/app/services/retrieval.py`
  (`_apply_relevance_floor`); `services/api/app/services/rag.py` (docstring);
  `services/api/tests/test_retrieval.py` (3 regression tests + `min_score` plumbing);
  `README.md` (RAG config + test list); `docs/DECISIONS.md` (Task 018 entry); `docs/PROJECT_STATE.md`,
  `docs/WORK_LOG.md`, `docs/NEXT_TASK.md`, `docs/AGENT_HANDOFF.md`.
- **Created:** `services/api/tests/test_retrieval_quality.py`; this report.

## 9. Git

**Committed and pushed.** Two commits on `main`: `7bf8395` (`feat(rag): add configurable retrieval
relevance threshold` — implementation + tests) and `3062d4a` (`docs: record Task 018 retrieval quality
evaluation` — documentation). Pushed fast-forward to `origin/main`
(`https://github.com/groot34/agentforge`). Local `main` and `origin/main` are **in sync** at `3062d4a`
(0 ahead / 0 behind) and the working tree is **clean** after publication. A follow-up
`docs: record Task 018 publication state` commit corrected the docs that had described Task 018 as
uncommitted (see §11 of `docs/PROJECT_STATE.md`).
