# AgentForge Learning Guide

What to understand at each phase. Read before/while implementing; don't skip the "why".

## Phase 1 — Foundation

- **Docker & Compose:** images vs containers, volumes, networks, `depends_on`, port mapping. Why infra in containers = reproducibility.
- **FastAPI:** routes, dependency injection, async/await, Pydantic models, `lifespan` for startup/shutdown.
- **Env config:** 12-factor config; secrets never in code.
- **Ollama basics:** it's an HTTP server; models are files; `num_ctx`, temperature, quantization (Q4_K_M = 4-bit weights).
- **Embeddings intuition:** text → fixed-size vector; similar meanings → nearby vectors (cosine similarity).

## Phase 2 — Ingestion

- **Chunking:** why split docs (context limits); chunk size/overlap trade-offs; semantic vs fixed splitting; keeping metadata for citations.
- **Vector DB concepts:** collections, points, payloads, distance metrics (cosine), upsert vs insert, filtering.
- **Job queues:** why ingestion is async (slow, retryable); producer/worker pattern; idempotency.
- **Parsing:** HTML → text loses structure; GitHub repos need file-type-aware handling (code vs docs).

## Phase 3 — RAG

- **Retrieval:** embedding the query, top-k search, score thresholds, hybrid search (vector + BM25) as an upgrade.
- **Prompt engineering:** system vs user roles, context delimiting, instruction hierarchy, citation formatting.
- **Context windows:** what fits, what to truncate, lost-in-the-middle effect.
- **Failure modes:** retrieval misses, irrelevant chunks, hallucinated answers, prompt injection via ingested content.
- **Streaming:** SSE vs WebSockets; why SSE fits one-way LLM output.

## Phase 4 — Agents (LangGraph)

- **Why agents:** multi-step questions need loops, not single prompt→response.
- **State graphs:** nodes = functions, edges = transitions, state = typed dict/Pydantic; conditional routing.
- **Tool calling:** model emits structured call → you execute → feed result back; function schemas.
- **ReAct pattern:** reason → act → observe loop.
- **Guardrails:** step limits, verification steps, graceful "cannot answer" paths.

## Phase 5 — Evaluation & Observability

- **RAG eval:** retrieval metrics (recall@k, MRR, nDCG) vs generation metrics (faithfulness, answer relevance); golden datasets.
- **LLM-as-judge:** using a model to grade answers — biases and mitigations.
- **Hallucination detection:** citation grounding, claim verification, self-consistency.
- **Observability:** traces/spans, token accounting, latency percentiles, eval-driven regression.
- **Langfuse/self-hosted tracing:** open-source LangSmith alternative if needed.

## Phase 6 — Production

- **AuthN/Z:** sessions vs JWT, OAuth providers, least privilege.
- **Security:** prompt injection defenses, upload validation, SSRF protection on URL ingestion, dependency scanning.
- **CI/CD:** GitHub Actions lint/typecheck/test; Docker builds; image tagging.
- **Ops basics:** health checks, log aggregation, backups for Postgres/Qdrant volumes, resource limits.

## Cross-cutting concepts to revisit

- Quantization & model size vs quality trade-offs.
- Cost/latency budgeting on local hardware (measure tokens/sec early).
- When to add complexity: add a component only when a measured problem demands it.
