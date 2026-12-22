# LightRAG vs NOVA: benchmark and decision

**Date:** 2026-12-22 · **LightRAG:** `lightrag-hku` 1.5.8 · **LLM:** Adaption `qwen4-35b-a3b` ·
**Embeddings (both systems):** local `BAAI/bge-small-en-v1.5` · **Dataset:** `sample_data/eval.json`
(17 questions, 2 unanswerable, 7 discovery cases) over the 18-document Altair Logistics sample.

Raw results: [`lightrag.json`](lightrag.json). Reproduce with
`.venv-lightrag\Scripts\python scripts\bench_lightrag.py --data-dir <seeded data dir>` (see the script header).

## Decision

**LightRAG stays optional and off.** It did not beat NOVA on any metric, it is 13× (vector mode) to ≈ 280× (graph
modes) slower per query, and it costs credits where NOVA is free. NOVA's custom knowledge graph and six discovery signals
remain the production path; nothing in the app, the Docker image or Supabase was changed.

## Results

| System | Retrieval hit@1 | hit@5 | MRR | Discovery hit@1 | hit@3 | MRR | Query latency (median / p95) | Credits |
|---|:-:|:-:|:-:|:-:|:-:|:-:|---|---|
| **NOVA** (hybrid search + six-signal discovery) | **1.00** | **1.00** | **1.00** | **0.86** | **1.00** | **0.93** | **14 ms / 17 ms** | **0** |
| LightRAG `naive` (vector only) | 0.88 | 1.00 | 0.93 | 0.71 | 0.86 | 0.82 | 179 ms / 250 ms | 0 per query |
| LightRAG `local` (entity graph) | 0.88 | 1.00 | 0.93 | 0.71 | 0.86 | 0.82 | 3.96 s / 7.81 s* | keyword call per query |
| LightRAG `hybrid` (entities + relations) | 0.88 | 1.00 | 0.93 | 0.71 | 0.86 | 0.82 | 3–8 s* | keyword call per query |
| LightRAG `mix` (graph + vector) | 0.88 | 1.00 | 0.93 | 0.71 | 0.86 | 0.82 | 3–8 s* | keyword call per query |
| Fusion: NOVA + LightRAG `mix` (RRF) | 0.94 | 1.00 | 0.97 | 0.86 | 1.00 | 0.93 | NOVA + LightRAG | as LightRAG |

\* Graph modes call the LLM to extract query keywords for every new question (measured 3.96 s median,
7.81 s p95 in `local` mode). Repeated questions hit LightRAG's cache (0.5–1.2 s).

**Indexing cost (one-off, 18 documents):** 36 extraction calls, ≈ 0.032 credits, ≈ 2 minutes, producing
302 entities and 455 relations. NOVA indexes the same documents locally for free in a few seconds.
**Query cost:** ≈ 0.00003 credits per new question (keyword extraction). Small, but every visitor question
would spend credits and count against Adaption rate limits.

### What the numbers show

- **The graph added no ranking benefit here.** All four LightRAG modes rank identically: LightRAG
  re-orders the selected chunks by vector similarity, so on this corpus the graph only changes which
  chunks are candidates, and the result equals plain vector search (`naive`).
- **Retrieval misses (LightRAG):** "Why was raw telemetry from the first winter unavailable?" and "Why did
  we move to one staging environment per team?" rank the right document second. NOVA's lexical +
  semantic fusion and intent boosts rank both first.
- **Discovery miss (LightRAG):** the Google Maps proposal → the earlier decision that chose MapLibre
  *instead of Google Maps*. Similarity alone surfaces documents about Google Maps; NOVA's
  **decision-reversal** signal is what catches that the option was explicitly rejected before.
- **Fusion hurts retrieval slightly** (hit@1 1.00 → 0.94) and leaves discovery unchanged.
- **No abstention:** LightRAG returned 6–17 sources for each unanswerable question; NOVA's relevance gate
  abstains on both (1.00).
- **Access control held:** with LightRAG results passed through NOVA's scoping, the member persona saw 0 of
  the 2 leadership-only documents (0 leaks across 8 queries).
- **Ceiling effect:** NOVA already scores 1.00 on most metrics of this small synthetic set (also used to
  tune NOVA), so the dataset cannot show LightRAG *exceeding* NOVA, only matching or trailing it.
  A larger, independently written evaluation set is the fair next test.

### Operational findings

- Extraction with a reasoning model is fragile: with a 2,000-token output cap, 8 of 18 documents failed
  ("ran out of tokens while reasoning"); at 6,000 tokens 3 failed (two reasoning overruns, one HTTP 429
  rate limit). LightRAG does not retry failed documents, so the bridge now purges and re-inserts them
  (`LightRAGBridge._retry_failed`); after one retry all 18 were indexed. The table above uses the
  complete index.
- **Persistence on Supabase:** LightRAG's PostgreSQL *graph* store (`PGGraphStorage`) requires the Apache
  AGE extension, which Supabase does not offer. KV, vector (pgvector) and document-status stores could
  live in Supabase, but the graph would need a NetworkX file (lost on every Render restart) or a custom
  storage class. Not built, because LightRAG did not prove better; doing so would also change the
  production database and needs the owner's approval.
- **Footprint:** the LightRAG environment is ≈ 290 MB (pandas, google-genai, tiktoken, networkx…), a real
  risk for Render's 512 MB free plan. It is kept out of `requirements.txt` and the Docker image.

## How the integration is kept safe

`backend/nova/lightrag_bridge.py` (optional, imported only when `requirements-lightrag.txt` is installed):

- every LightRAG model call goes through `LLMClient.complete()`: credit budget, daily cap, response cache
  and usage log apply, plus a per-run `max_credits` cap;
- NOVA's local embedder is reused, so no remote embedding calls;
- only verbatim chunks are mapped back to NOVA source ids; LightRAG's LLM-written entity/relation
  descriptions are never shown or cited, so NOVA's quote verification still governs every citation;
- results go through `retrieval.eligible_sources`: persona visibility, as-of dates and superseded versions.

## When to revisit

Re-run the benchmark if real users report discovery misses (Insights → discovery precision), on a larger
corpus, or with an independently written evaluation set. If LightRAG then wins, the integration path is:
fuse its candidates into discovery as an extra ranked list (keeping the six signals as the decision
maker), store KV/vectors in a dedicated Supabase schema, and solve graph persistence. All of that needs
approval before touching production.

**Credits spent on this evaluation:** ≈ 0.059 in total (two full index builds, one retry and the query
runs), logged in the throwaway benchmark databases.
