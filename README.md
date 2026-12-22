<div align="center">

# NOVA

### Organizational memory that remembers what your team forgot

NOVA turns documents, meeting transcripts, emails and reports into a living, searchable memory.
It answers with **verified citations**, tracks how knowledge **changes over time**, flags
**contradictions**, and surfaces **forgotten solutions** before you repeat old mistakes.

[![CI](https://github.com/Smiruthi13/nova-organizational-intelligence/actions/workflows/ci.yml/badge.svg)](https://github.com/Smiruthi13/nova-organizational-intelligence/actions/workflows/ci.yml)
[![Live demo](https://img.shields.io/badge/demo-live-34d399?logo=render&logoColor=white)](https://nova-demo-vrtv.onrender.com)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Supabase-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-ready-2496ED?logo=docker&logoColor=white)
![Frontend](https://img.shields.io/badge/frontend-vanilla%20JS-F7DF1E?logo=javascript&logoColor=black)

[**Live demo**](https://nova-demo-vrtv.onrender.com) · [Features](#features) · [Architecture](#architecture) · [Quick start](#quick-start) · [Docs](docs/README.md)

<img src="docs/screenshots/overview.png" alt="NOVA overview dashboard" width="100%">

</div>

---

## Why NOVA

Every organization pays a hidden tax: decisions are re-debated, incidents are re-investigated
and lessons are re-learned. The knowledge exists *somewhere*, in a postmortem from two years
ago or another team's design review, but nobody thinks to look.

Search only helps when you know what to ask. **NOVA works the other way round.** Every time new
work arrives (a standup note, a proposal, an incident), it checks the organization's history
and speaks up when something relevant was already solved, decided or explicitly rejected.

> *"This problem closely resembles an issue recorded 1.7 years ago in “Incident Postmortem -
> Atlas Telemetry Gateway Timeouts” (Atlas). The same record documents a solution. … It comes
> from a different project, so the team may not know about it."*
> A real discovery from the bundled sample organization.

## What makes it different

| | |
|---|---|
| 🧠 **Forgotten Knowledge Discovery** | Runs on every ingest. Six explainable signals decide what to surface: semantic similarity, distinctive shared terms, shared systems and people, whether the old record actually helps, how forgotten it is, and **decision reversals**. Issues are chained to the fixes recorded alongside them. |
| ✅ **Evidence first** | Every knowledge unit, answer and discovery points to a verbatim quote. Citations are **verified server-side**: invented quotes are flagged, and AI-extracted facts that cannot be found in the source are discarded. |
| 🕰️ **Memory that evolves** | Re-uploading a document creates a new version. Old knowledge is kept but marked superseded, and you can ask questions **as of any date**. |
| ⚖️ **Contradiction detection** | Conflicting numbers, policies and choices across documents are flagged for review, with both sides cited. |
| 🔌 **AI optional, never required** | Search, discovery, conflicts, the graph and analytics run locally on CPU. Generative AI adds fluent answers and explanations; every AI feature has a non-AI fallback, a response cache and hard spend limits. |

## Features

<table>
<tr>
<td width="50%" valign="top">

**Ask**: grounded Q&A with a sources panel that highlights the exact quote, follow-up
questions, saved conversations, and project and date options.

<img src="docs/screenshots/ask.png" alt="Grounded answer with verified citations">

</td>
<td width="50%" valign="top">

**Discoveries**: forgotten knowledge surfaced automatically, a "check before you start" search
for any problem, and recurring problems across projects.

<img src="docs/screenshots/discover.png" alt="Forgotten knowledge discovery">

</td>
</tr>
<tr>
<td valign="top">

**Memory**: decisions with their reasoning, a timeline, contradictions, every key point
(knowledge unit), and project summaries.

<img src="docs/screenshots/memory.png" alt="Decision log">

</td>
<td valign="top">

**Insights**: knowledge growth and mix, questions memory could not answer, the most
mentioned people and systems, and a built-in accuracy check.

<img src="docs/screenshots/insights.png" alt="Knowledge analytics">

</td>
</tr>
</table>

**Works on any screen.** The interface is responsive from phones to wide monitors, in light and
dark mode, with a first-run guide, a Help glossary and plain-language labels for first-time users.
It follows WCAG-minded basics: keyboard navigation, visible focus, labelled controls and
reduced-motion support.

<img src="docs/screenshots/mobile.png" alt="NOVA on a phone: home, sources drawer and a discovery" width="100%">

- **Ingestion:** PDF, DOCX, Markdown/TXT, HTML, CSV/JSON, VTT/SRT transcripts with speakers,
  `.eml` emails and pasted text. Metadata comes from front matter or email headers, document
  types are auto-detected, and originals are kept and downloadable.
- **Knowledge units:** decisions, issues, solutions, lessons, actions, events and facts,
  plus the people, projects, teams and technologies they mention.
- **Hybrid retrieval:** full-text search (SQLite FTS5 or PostgreSQL `tsvector`) fused with local
  embeddings, with intent boosts ("why" favours rationale, "how did we fix" favours solutions).
- **Knowledge graph** of people, projects and systems, with a hand-written force-directed layout.
- **Role-based views:** member, lead and executive personas filter every query, answer,
  discovery and graph by document visibility, including the context sent to the AI.

## Architecture

```mermaid
flowchart LR
    subgraph Client["Browser (vanilla JS SPA)"]
        UI["Home · Ask · Discoveries · Memory<br/>Documents · Connections · Insights · Settings"]
    end
    subgraph Server["FastAPI service (one process)"]
        ING["Ingest pipeline<br/>parse → chunk → embed → extract<br/>→ version → conflicts → discovery"]
        RET["Hybrid retrieval<br/>FTS + vectors · scopes"]
        ANS["Answers<br/>citation verification · fallback"]
        DISC["Discovery & conflicts<br/>explainable signals"]
        LLM["LLM client<br/>cache · budget · usage log"]
        EMB["Local embeddings<br/>bge-small (ONNX, CPU)"]
    end
    DB[("SQLite (local)<br/>PostgreSQL / Supabase (prod)")]
    AI["Generative AI<br/>Adaption · OpenAI-compatible<br/>Ollama (local dev only)"]
    UI -- "REST /api" --> Server
    ING --> EMB
    RET --> EMB
    ING & RET & ANS & DISC --> DB
    ANS & DISC & ING -. optional .-> LLM
    LLM -. HTTPS .-> AI
```

![Data flow](docs/flow.svg)

- **One service object** (`core.Nova`) owns the database, the embedder, the LLM client and an
  in-memory vector index. Discovery and conflict detection run **at ingest time** and store
  their results, so pages load instantly.
- **Dual storage backend:** the same portable SQL runs on SQLite (WAL + FTS5) locally and on
  PostgreSQL (`tsvector` + GIN) in production, with versioned migrations for both.
- **Production hardening:** an admin token for configuration and destructive actions, per-IP
  rate limits, a daily AI spend cap, strict security headers (CSP, HSTS), row-level security on
  every data table, liveness and readiness probes, and a non-root container.

Read more in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/AI.md](docs/AI.md).

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Python 3.12, FastAPI, Uvicorn, Pydantic |
| Embeddings | fastembed + ONNX Runtime, `BAAI/bge-small-en-v1.5` (384-d, CPU), with a hashing fallback |
| Storage | SQLite + FTS5 (local); PostgreSQL 17 on Supabase via psycopg 3 + pool (production) |
| Generative AI | Adaption Labs API (OpenAI-compatible, default `qwen4-35b-a3b`), any OpenAI-compatible endpoint, or Ollama for local development |
| Parsing | pypdf, python-docx, and the standard library's email, HTML and CSV parsers |
| Frontend | Plain HTML, CSS and JavaScript: no framework, no build step, no third-party libraries |
| Hosting | Docker on Render (free tier) + Supabase (free tier) |
| Quality | pytest on SQLite and PostgreSQL, golden-set evaluation, GitHub Actions CI |

## Quick start

**Requirements:** Python 3.12. No API key is needed: without one, NOVA runs fully in local mode
and assembles cited answers directly from your documents.

<details open>
<summary><b>Windows (PowerShell)</b></summary>

```powershell
git clone https://github.com/Smiruthi13/nova-organizational-intelligence.git
cd nova-organizational-intelligence
.\run.ps1          # creates .venv, installs dependencies, copies .env.example to .env, starts the app
```
</details>

<details>
<summary><b>macOS / Linux</b></summary>

```bash
git clone https://github.com/Smiruthi13/nova-organizational-intelligence.git
cd nova-organizational-intelligence
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
PYTHONPATH=backend uvicorn nova.app:app --port 8000
```
</details>

<details>
<summary><b>Docker</b></summary>

```bash
docker build -t nova .
docker run -p 8000:8000 -e NOVA_LLM_PROVIDER=none nova
```
</details>

Open **http://127.0.0.1:8000**, then choose **Settings → Load sample organisation** to explore
*Altair Logistics*, a fictional company with planted decisions, incidents and contradictions.
The embedding model (about 70 MB) downloads once, on first start.

### Enabling generative AI (optional)

Add your key to `.env` (git-ignored and never sent to the browser) and restart:

```ini
NOVA_LLM_PROVIDER=adaption          # or openai (any OpenAI-compatible endpoint), ollama (local dev) or none
ADAPTION_API_KEY=<your key>
NOVA_CREDIT_BUDGET=125              # all-time hard stop
```

Use **Settings → Test connection** to check it. Every configuration option is documented in
[`.env.example`](.env.example).

## Deployment

NOVA runs on free tiers: **Render** (a Docker web service defined in [`render.yaml`](render.yaml))
and **Supabase** PostgreSQL for all data and original files. Secrets are entered in the Render
dashboard and never stored in Git. The step-by-step guide, environment reference and security
model are in [docs/DEPLOY.md](docs/DEPLOY.md).

> The live demo runs on Render's free plan and sleeps when idle, so the first request after a
> quiet period can take up to a minute.

## Testing and evaluation

```bash
python -m pytest -q                                            # full suite: no network, no AI credits
NOVA_TEST_DATABASE_URL=postgresql://... python -m pytest -q    # the same suite on PostgreSQL
PYTHONPATH=backend python scripts/nova_cli.py seed             # load the sample organisation
PYTHONPATH=backend python scripts/nova_cli.py eval             # golden-set evaluation
python scripts/smoke_test.py https://<your-app>                # end-to-end checks against a running server
```

The golden set (`sample_data/eval.json`) covers retrieval, abstention, discovery, conflict
detection and memory evolution. Current offline results on the sample organisation:

| Retrieval hit@1 (17 questions) | MRR | Abstention | Discovery hit@3 (7 cases) | Conflict recall | Evolution |
|:-:|:-:|:-:|:-:|:-:|:-:|
| 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | ✓ |

An optional LightRAG (graph RAG) integration was benchmarked on the same set and did not beat NOVA; see
[docs/benchmarks/LIGHTRAG.md](docs/benchmarks/LIGHTRAG.md).

These scores show that the pipeline works end to end on a small synthetic set that was also
used for tuning. They are not a claim about generalisation; see
[docs/AI.md](docs/AI.md#evaluation).

## Project structure

```
backend/nova/        FastAPI app, ingest pipeline, retrieval, discovery, conflicts, insights, LLM client
  migrations/        versioned schema for sqlite/ and postgres/
frontend/            single-page app (index.html, styles.css, app.js)
sample_data/altair/  fictional organisation (Markdown, PDF, DOCX, VTT, EML) + golden evaluation set
scripts/             CLI (seed, ingest, ask, eval, migrate, copy-to-postgres), smoke test, sample generator
tests/               pytest suite with a fake LLM transport
docs/                architecture, AI, demo walkthrough, deployment, screenshots
```

## Security

Keys and connection strings live only in environment variables, and no API response ever
contains them (tests enforce this). AI usage and spend are tracked on the server and visible to
administrators only. Please report vulnerabilities privately: see [SECURITY.md](SECURITY.md).

## Contributing

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for setup, checks and
conventions.

## Acknowledgements

Built with FastAPI, fastembed and ONNX Runtime, the `BAAI/bge-small-en-v1.5` embedding model,
psycopg, pypdf and python-docx. A public reference project was reviewed for ideas only; all
code, architecture and UI in this repository are original. **Altair Logistics** and everyone
in the sample data are fictional.
