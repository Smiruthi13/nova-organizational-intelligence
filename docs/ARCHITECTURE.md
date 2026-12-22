# NOVA architecture

## Design goals

1. **Runs well on a laptop.** The target machine is an i5-12450H with 16 GB of RAM and no discrete GPU. Locally, NOVA runs as one Python process with one SQLite file. In production the same code runs against PostgreSQL (Supabase). Embeddings use an ONNX model on the CPU. The server measured about 260 MB of RAM with the sample organization loaded. Ingesting a document takes 0.2–1 s.
2. **AI is optional and metered.** Every feature has a local path. The LLM adds generation and better extraction, behind a budget guard.
3. **Evidence first.** Every knowledge unit, answer and discovery points back to a verbatim span of a source.
4. **Explainable.** Discovery and conflict decisions come from named signals and rules that the UI shows. They are not black-box scores.

## Components

```
frontend/            static SPA (index.html, styles.css, app.js) served by FastAPI at /
backend/nova/
  config.py          env/.env settings, price table, key handling (never serialised)
  db.py              storage layer: SQLiteDatabase (WAL, FTS5) | PostgresDatabase (pool, tsvector);
                     portable SQL with ? placeholders, insert-returning-id, migrations runner
  migrations/        versioned schema per dialect (sqlite/, postgres/), recorded in schema_migrations
  storage.py         original files: in the database, or a Supabase Storage bucket
  transfer.py        copy a whole database between backends (SQLite -> Supabase), ids preserved
  text.py            parsing (PDF/DOCX/HTML/VTT…), metadata, heading-aware chunking, tokens
  embeddings.py      fastembed (bge-small, 384-d) or hashing fallback
  llm.py             OpenAI-compatible client: cache, budget, usage log, tolerant JSON
  extract.py         heuristic + LLM knowledge-unit extraction, quote verification, entities
  core.py            Nova service: ingest pipeline, versions/evolution, vector index cache
  retrieval.py       scopes (persona, project, as-of, history), hybrid search
  answer.py          relevance gate, LLM/extractive answers, citation verification
  discovery.py       Forgotten Knowledge Discovery, radar, recurring issues, dormant knowledge
  conflicts.py       value / polarity / choice contradiction rules, AI verification
  insights.py        decision log, timeline, graph, analytics, project brief
  evaluation.py      golden-set metrics
  app.py             FastAPI routes
sample_data/         fictional "Altair Logistics" (18 docs over 2.5 years: md, pdf, docx, vtt, eml) + eval.json
scripts/nova_cli.py  seed / ingest / eval / ask / usage / check / migrate / copy-to-postgres
scripts/make_sample_files.py   regenerates the binary sample documents
tests/               pytest suite (fake LLM transport — no network, no credits)
```

## Data model

| Table | Purpose |
|---|---|
| `sources` | One row per document version. `series_key` groups versions and `superseded_by` links to the next version. `visibility` holds `all`, `team` or `leadership`. |
| `chunks` + `chunks_fts` | Heading-aware passages, each with an embedding BLOB/BYTEA. FTS5 (SQLite) or a generated `tsvector` column with a GIN index (Postgres) provides lexical search. |
| `memories` + `memories_fts` | Knowledge units: type, statement, rationale, **verbatim evidence**, date, status (`current`/`superseded`), access count and embedding. |
| `entities`, `mentions` | People, projects, teams and technologies, with mentions at both source and unit level. |
| `links` | Typed relations between units: `supersedes` (evolution) and `contradicts` (conflicts), each with a review status. |
| `discoveries` | Each surfaced historical connection, with its signal breakdown, explanation, cached AI explanation and user feedback. |
| `conversations`, `messages` | Persistent chat. The full answer payload is stored so evidence can be replayed. |
| `llm_usage`, `llm_cache` | Every AI call (tokens, cost, latency, cache hit, errors) and the response cache. |
| `query_log` | Feeds analytics: answer rate, grounding and knowledge gaps. |
| `documents` | Original uploaded files: metadata, SHA-256, and either the bytes or a Storage object path. |
| `conversations.client_id` | Anonymous per-browser id, so visitors of a shared demo only see their own chats. |
| `kv`, `schema_migrations` | Runtime settings, last evaluation, embedder name; applied migrations. |

## Data flow

### Ingest (`Nova.ingest`)

1. **Parse.** Extract text from the file.
2. **Metadata.** Read front matter or email headers, and guess the document type.
3. **De-duplicate.** Skip the document if its SHA-256 matches an existing source.
4. **Version detection.** Compare `series_key` (the normalised title) with existing documents. A match within the same project, with an equal or later date, becomes a new version of that document.
5. **Chunk and embed** locally.
6. **Extract knowledge units:**
   - The heuristic extractor always runs. It uses sentence cues, section headings, speaker and label prefixes (`Decision:`), and rationale cues (`because`, `due to`).
   - The LLM extractor runs if it is enabled. Each unit it returns must quote the document, and a quote must reach at least 0.6 trigram coverage or the unit is **dropped**.
7. **Store** the source, chunks, units and entity mentions in one transaction.
8. **Evolution.** Pair the old version's units with the new version's units by embedding similarity:
   - ≥ 0.97: unchanged;
   - 0.72–0.97: changed, which creates a `supersedes` link;
   - otherwise: removed.
   The old version's units are marked superseded but kept.
9. **Conflicts.** Compare the new units with current units from other documents.
10. **Discovery.** Treat each new issue or decision as a trigger, and score it against older knowledge.

### Ask (`answer.ask`)

1. **Follow-up resolution.** A short or pronoun-led question inherits keywords from the previous turn. This step makes no LLM call.
2. **Hybrid retrieval** over eligible sources only. A source is eligible if it passes all of these:
   - persona visibility;
   - project filter;
   - as-of date (the latest version per series at that date);
   - superseded filter.
3. **Score** each candidate passage:
   `0.55·cosine + 0.25·query-term coverage + 0.2·normalised BM25 + 2·RRF`, plus small intent boosts. At most 3 passages come from any one source.
4. **Relevance gate.** Abstain, and log a knowledge gap, unless the top cosine is ≥ 0.64 or a passage covers at least a third of the query terms.
5. **Answer.** The LLM returns JSON containing the answer with `[S#]` markers and one quote per citation.
6. **Server-side verification:**
   - each quote is fuzzy-matched against its cited passage;
   - unknown `[S#]` references are removed;
   - grounding = 0.6·(verified quotes) + 0.4·(share of claims that carry a citation).
7. **Extractive fallback** when there is no key, the budget is exhausted or the call fails. It picks intent-weighted sentences and cites them.
8. **"You may have forgotten" panel.** NOVA runs the radar against sources the answer did not use, with a stricter threshold.

### Forgotten Knowledge Discovery

See [AI.md](AI.md#forgotten-knowledge-discovery) for the scoring.
- **Triggers:** new issues and decisions at ingest time, or free text in the Radar.
- **Candidates:** strictly older units from other documents. Versions of the same document are excluded.
- **Chaining:** when a candidate is a *similar past issue*, NOVA follows it to the solution or lesson recorded in the same document.

### Knowledge graph (custom, not LightRAG)

NOVA's graph is built in-house; it uses no graph library or GraphRAG framework.
- **Construction (ingest):** `extract.extract_entities` finds people (authors, transcript speakers), projects, teams,
  technologies (a curated term list) and repeated capitalised phrases. Optional AI extraction adds entities too.
  Each is stored once in `entities` (normalised name + type), with `mentions` rows per source and per knowledge unit.
- **Relations:** `links` holds typed, evidence-backed edges between knowledge units: `supersedes` / `evolves`
  (versions) and `contradicts` (conflicts). Discoveries are stored separately with their full signal breakdown.
- **Graph view:** `insights.graph` derives entity–entity edges on the fly from co-occurrence in the same document,
  weighted by the number of shared documents, after persona filtering (top 70 entities, 400 strongest edges).
- **Use in retrieval and discovery:** retrieval is hybrid FTS + vectors (no graph traversal). Entities feed
  Forgotten Knowledge Discovery's *entities* signal (20 % of relevance, weighted by entity type), the
  decision-reversal check, issue → fix chaining within a document, and conflict candidate pairing.

**Why not LightRAG (measured).** The optional bridge (`lightrag_bridge.py`) and benchmark ([benchmarks/LIGHTRAG.md](benchmarks/LIGHTRAG.md)) show LightRAG trailing NOVA on retrieval (hit@1 0.88 vs 1.00) and discovery (hit@3 0.86 vs 1.00), with 13–280× higher latency and per-document credits; it stays off. [LightRAG](https://github.com/HKUDS/LightRAG) builds a knowledge graph by asking an LLM to
extract entities and relations from every chunk, and answers with graph-plus-vector retrieval (local/global modes).
It was assessed for Forgotten Knowledge Discovery and not adopted:
- *Cost:* LLM calls for every chunk at ingest plus keyword extraction per query, against a 125-credit budget, where
  NOVA's discovery runs free on CPU.
- *Evidence and explainability:* LightRAG's entity and relation descriptions are LLM-written summaries; NOVA requires
  every unit and discovery to rest on verified verbatim quotes and named, inspectable signals.
- *Time and access:* discovery needs "strictly older", superseded-version and persona-visibility rules that a
  generic graph store does not model; NOVA applies them in SQL on every path.
- *Infrastructure:* its default stores are local files (NetworkX, JSON, nano-vectordb), which Render's free plan
  would lose on every restart; its PostgreSQL graph backend relies on Apache AGE, which Supabase does not offer.
- *No measured gap:* discovery hit@3 is 1.00 on the golden set, including multi-hop issue → fix and reversal cases.

Revisit this if real-world feedback (discovery precision in Insights) shows misses that need multi-hop relations
across documents; a lightweight typed-relation table would be the first step before a framework.

## Personas (role-based retrieval)

The `X-Nova-Persona` header (`member`, `lead`, `executive`) maps to the set of visibilities a user can see. It filters:
- sources, search, answers and the evidence shown;
- discoveries, conflicts, the decision log and the timeline;
- the graph, entities and analytics.

This is a demonstration of the mechanism, not authentication. A real deployment would map SSO groups to personas.

## Reliability and scalability

- **Two storage backends, one code path.** Feature modules write portable SQL; `db.py` translates placeholders, returns inserted ids and provides `fts_chunks` / `fts_memories`. The test suite runs unchanged on both (`NOVA_TEST_DATABASE_URL`), and the golden evaluation scores 1.0 on both.
- **SQLite in WAL mode** allows concurrent readers locally. **PostgreSQL** uses a small psycopg pool (`prepare_threshold=None` for Supabase's pooler). Writes (ingest, admin) go through one lock, so versioning stays consistent.
- **The vector index** is an in-memory NumPy matrix, rebuilt lazily after writes. Brute-force cosine search over 100k chunks × 384 dimensions measured about 9 ms on this CPU. Beyond about 1M chunks, swap in pgvector or a FAISS IVF index behind the same `search_chunks` interface.
- **Embedder changes** (for example, the hashing fallback replaced by fastembed) are detected at startup, and everything is re-embedded automatically.
- **Failures are contained:**
  - a per-file error during upload does not stop the batch;
  - when the LLM fails, rate-limits or returns nothing, NOVA falls back to extractive output;
  - malformed or empty model output is never cached;
  - `/healthz` (liveness) never touches the database, so a paused database cannot cause a restart loop. `/api/health` reports database readiness.
- **Scaling out** means putting ingestion on a task queue and running several stateless API replicas, with a shared rate limiter such as Postgres or Redis. The module boundaries already separate those concerns.

## Cloud deployment

**Target (all free tiers):**
- Render web service (Docker, `render.yaml`) for the UI and API;
- Supabase PostgreSQL for all persistent data, including original files;
- Adaption for generative AI.

Step-by-step instructions, the security model and operations are in [DEPLOY.md](DEPLOY.md). **Status:** live at <https://nova-demo-vrtv.onrender.com> (Render free plan + Supabase).

```
Browser ──HTTPS──> Render (NOVA container, 1 uvicorn worker, model baked in)
                     ├── Supabase Postgres (session pooler, TLS): data, vectors, files, usage
                     └── Adaption API (HTTPS): answers / explanations, credit-capped
```

**Production mode** (`NOVA_ENV=production`):
- refuses to start without `DATABASE_URL`;
- requires `NOVA_ADMIN_TOKEN` for admin actions;
- applies per-IP rate limits and a daily credit cap;
- sends security headers (CSP, HSTS);
- disables `/api/docs`;
- refuses local LLMs;
- seeds the fictional sample organisation into an empty database.

**Expected footprint:** image about 700 MB, about 260 MB of RAM. The first request after Render's idle sleep takes about 1 minute; after that, searches take about 300 ms.
