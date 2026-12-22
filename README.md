# NOVA — Organizational Memory & Intelligence Platform

NOVA turns scattered documents, meeting transcripts, emails and reports into a **living, searchable memory**. It answers questions with **verified citations**. It tracks how knowledge **changes over time**, flags **contradictions**, and keeps a **decision log with the reasoning** behind each decision.

Its core feature is **Forgotten Knowledge Discovery**. When new work resembles something the organization has already solved or decided, NOVA surfaces the old record without being asked, explains why it is relevant, and cites both sides.


![flow](docs/flow.svg)

---

## Quick start (Windows 11)

```powershell
cd path\to\NOVA
.\run.ps1
```

Then open **http://127.0.0.1:8000** and click **Settings → Load sample organisation** (or run `scripts\nova_cli.py seed`).

On first run, `run.ps1` creates `.venv`, installs the requirements and copies `.env.example` to `.env`. The local embedding model (about 70 MB) downloads once, on the first start.

### Enable the AI (Adaption)

Edit `.env`:

```ini
NOVA_LLM_PROVIDER=adaption
ADAPTION_API_KEY=pt_live_...        # never leaves the server, never shown in the UI
ADAPTION_MODEL=qwen4-35b-a3b        # or gemma-4-26b-a4b-it (also very cheap)
NOVA_CREDIT_BUDGET=125              # hard stop
```

Restart `run.ps1`, then use **Settings → Test connection**. The test costs about 20 tokens (a tiny fraction of a credit).

Without a key, NOVA still works fully in local mode:
- search, discovery, conflicts, evolution, the graph and analytics all run locally;
- answers are *extractive*: cited sentences, with no generated text.

### Choosing a provider

**Settings → Generative AI provider** switches at runtime between the providers configured on the server, lists their models and tests the connection. Keys and endpoints come only from `.env`; the browser can never point NOVA at another URL.

| Provider | Use | Cost |
|---|---|---|
| `adaption` | Cloud AI, default (`ADAPTION_API_KEY`) | credits, tracked, with total budget and daily cap |
| `ollama` | Local development only (`OLLAMA_MODEL=qwen3:4b`) | free; **refused when `NOVA_ENV=production`** |
| `openai` | Any other OpenAI-compatible endpoint (`NOVA_LLM_BASE_URL`, `NOVA_LLM_API_KEY`) | depends |
| `none` | Local extractive mode | free |

`qwen3:4b` in Ollama is a *thinking-only* model. NOVA asks for short reasoning (`reasoning_effort=low`) and reserves token room for it. Even so, on a laptop CPU (≈7 tokens/s) a grounded answer can take several minutes. If the model runs out of tokens, NOVA falls back to the cited extractive answer and logs the reason. For snappier local answers, pull a non-thinking *instruct* variant and set `OLLAMA_MODEL` to it.

---

## What it does

| Brief requirement | How NOVA delivers it |
|---|---|
| **3.1 Ingestion** | PDF, DOCX, TXT/MD, HTML, CSV/JSON, VTT/SRT transcripts (speaker tags), `.eml` emails, pasted text. Original files are kept and downloadable. Metadata comes from front matter or email headers; the type is auto-detected. Text is split into heading-aware chunks, then into **knowledge units**: decision, issue, solution, lesson, action, event, fact. Each unit is backed by a verbatim quote. Entities are people, projects, teams and technologies. |
| **3.2 Retrieval** | Hybrid search: full-text (SQLite FTS5 BM25 locally, PostgreSQL `tsvector` in production) plus local embeddings, with magnitude-aware fusion and intent boosts ("why" → rationale, "how did we fix" → solutions). Answers cite `[S#]` passages and every quote is **verified server-side**. Follow-up questions are resolved from conversation history. Persistent conversations. |
| **3.3 Memory** | Re-uploading a document creates a **new version**: old knowledge is marked superseded but kept, and changed units are linked. You can view a version diff. **As-of** queries answer as the organization knew things on a given date. |
| **3.4 GenAI** | Used where it adds value: optional extraction (one call per document, quotes verified), grounded answers, discovery explanations, conflict verification and project briefs. Responses are cached. A budget hard stop and per-call token caps control spend. |
| **3.5 UX** | A single-page app: Overview, Ask (with an evidence panel), Discover, Memory (decision log, timeline, conflicts, units, project brief), Library, Knowledge graph, Insights and Settings. |
| **4 Advanced** | Knowledge graph · memory evolution · conflict detection · decision intelligence · knowledge discovery · role-based retrieval (personas) · knowledge analytics (gaps, usage, recurring problems, dormant knowledge). |
| **4.1 Innovation** | **Forgotten Knowledge Discovery**: runs on every ingest and through the Radar. Five explainable signals, issue → past-fix chaining, and a "you may have forgotten" panel next to answers. Feedback (useful/dismissed) measures precision. |
| **5.1 Evaluation** | Golden set (`sample_data/eval.json`). Free metrics: retrieval hit@k/MRR, abstention, discovery hit@3, conflict recall. Optional AI metrics: key-fact coverage, citation verification, expected source cited, credits spent. |
| **5.2 Cloud** | Free-tier production setup: Render (Docker web service, `render.yaml`) + Supabase PostgreSQL (all data **and original files**). Versioned migrations, health checks, admin token, rate limits, daily credit cap. Step-by-step in [docs/DEPLOY.md](docs/DEPLOY.md). **Not deployed yet; it needs your approval.** |

## Credit usage

Embeddings, search, discovery, conflict rules, the graph and analytics are **local and free**. Estimated costs for the sample organization with `qwen4-35b-a3b` (prompt sizes taken from the code's caps; not yet measured against the live API):

| Action | Approx. tokens | Approx. credits |
|---|---|---|
| AI extraction, per document | 1.5k in / 0.6k out | ≈ 0.0003 |
| One grounded answer | 2.5k in / 0.4k out | ≈ 0.0003 |
| Discovery / conflict explanation | 0.4k in / 0.2k out | ≈ 0.0001 |

Identical requests are served from the cache at 0 credits. Spend is tracked internally and shown only to administrators (Settings → AI budget, after unlocking with the admin token); regular users never see credits, tokens, call counts or model names. The 125-credit budget is a hard stop.

The figures above are estimates from Adaption's published per-token prices. If the provider reports a `usage.cost` field, NOVA records that value instead.

## Commands

```powershell
.\run.ps1                                              # start the app on 127.0.0.1:8000
.venv\Scripts\python -m pytest -q                      # run all tests (no network, no credits)
.venv\Scripts\python -m pytest tests/test_llm.py -k budget   # a single test
.venv\Scripts\python scripts\nova_cli.py seed          # load the sample org into ./data
.venv\Scripts\python scripts\nova_cli.py eval          # offline evaluation (add --llm for AI metrics)
.venv\Scripts\python scripts\nova_cli.py ask "Why did we choose Postgres?"   # extractive answer
.venv\Scripts\python scripts\nova_cli.py ingest C:\path\to\folder --llm
.venv\Scripts\python scripts\nova_cli.py usage         # credits used so far
.venv\Scripts\python scripts\nova_cli.py check         # effective configuration (no secrets)
.venv\Scripts\python scripts\nova_cli.py migrate       # apply schema migrations (DATABASE_URL or local SQLite)
.venv\Scripts\python scripts\nova_cli.py copy-to-postgres env   # copy ./data/nova.db into DATABASE_URL
$env:NOVA_TEST_DATABASE_URL="postgresql://..."; .venv\Scripts\python -m pytest -q   # same suite on PostgreSQL
```

## Storage

| | Local development | Production (Render + Supabase) |
|---|---|---|
| Database | SQLite file `data/nova.db` | Supabase PostgreSQL via `DATABASE_URL` (session pooler) |
| Lexical search | FTS5 + BM25 | `tsvector` generated columns + GIN + `ts_rank` |
| Original files | `documents` table | `documents` table (or a private Supabase Storage bucket with `NOVA_STORAGE=supabase`) |
| Schema | versioned migrations in `backend/nova/migrations/<dialect>/`, applied at start-up | same |

Nothing is written to the container's disk in production. With `NOVA_ENV=production`, NOVA refuses to start without `DATABASE_URL`.

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): components, data model, data flow, cloud plan and costs
- [docs/AI.md](docs/AI.md): models, techniques, the role of each, evaluation and responsible AI
- [docs/DEMO.md](docs/DEMO.md): a reproducible walkthrough with the sample dataset
- [docs/DEPLOY.md](docs/DEPLOY.md): free deployment on Supabase + Render, security settings, operations

## Third-party components (disclosure)

| Component | Role |
|---|---|
| FastAPI, Uvicorn, Pydantic, python-multipart | HTTP API |
| SQLite (FTS5) via Python stdlib | local storage and lexical search |
| PostgreSQL (Supabase Free), psycopg 3 + psycopg-pool | production storage and lexical search |
| Render (Free web service), Docker | production hosting |
| Ollama + `qwen3:4b` (optional, local only) | local generative AI for development |
| NumPy | vector maths |
| fastembed + ONNX Runtime, model `BAAI/bge-small-en-v1.5` | local embeddings |
| pypdf, python-docx | document parsing |
| httpx | LLM HTTP client |
| Adaption Labs API (default model `qwen4-35b-a3b`) | generative AI |
| pytest | tests |

The frontend is plain HTML, CSS and JavaScript with no third-party libraries. The force-directed graph and the charts are hand-written.

I reviewed a public reference repository (`echo-organizational-memory`) only for ideas. No code was copied.
- **Ideas kept:** server-side citation checks and a silent-unless-confident discovery gate.
- **Gaps NOVA adds:** conflict detection, analytics, a first-class decision log, access personas, and explainable discovery signals.

The sample company, **Altair Logistics**, is fictional.
