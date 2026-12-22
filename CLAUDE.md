# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

NOVA is an organizational memory platform built for the TRIVORA 2026 "Project Echo" hackathon. `PROJECT ECHO.pdf` is the authoritative brief. **Never modify it.**

The stack:
- Python 3.12 backend: FastAPI, NumPy and fastembed embeddings, with SQLite + FTS5 locally and PostgreSQL (Supabase) in production;
- a dependency-free vanilla-JS single-page app in `frontend/`, served by the backend at `/`.

The deployment target uses free tiers only: Render (Docker, `render.yaml`) plus Supabase Postgres (see `docs/DEPLOY.md`). Do not deploy, create cloud resources, create or push to GitHub, or make paid API calls without the user's approval. The user has a limited Adaption credit budget (125). `.env` holds the real key; never print it, and never put keys in `.env.example`, which is committed.

## Commands

```powershell
.\run.ps1                                           # create .venv if needed, start on http://127.0.0.1:8000
.venv\Scripts\python -m pytest -q                   # full suite (~2 min, no network, no credits)
.venv\Scripts\python -m pytest tests/test_llm.py -k budget   # single test
.venv\Scripts\python scripts\nova_cli.py seed|eval|ask "..."|ingest PATH|usage|check|migrate|copy-to-postgres   # --llm allows AI calls
$env:NOVA_TEST_DATABASE_URL="postgresql://..."; .venv\Scripts\python -m pytest -q   # same suite on Postgres (throwaway schema per instance)
.venv\Scripts\python scripts\make_sample_files.py   # regenerate the PDF/DOCX/VTT/EML samples
```

- Running modules directly needs `PYTHONPATH=backend`. `pytest.ini` sets it for tests.
- Set `HF_HUB_DISABLE_SYMLINKS_WARNING=1` to silence a Windows warning.
- The embedding model is cached in `data/models` (`NOVA_MODEL_DIR`) and shared across data directories.
- Use `NOVA_DATA_DIR=<tmp>` for throwaway databases. Never test against `./data/nova.db`, which holds the user's real memory.

## Architecture (read across files)

- **`core.Nova`** is the single service object. It owns:
  - `db` (`db.Database`, a SQLite file);
  - `llm` (`llm.LLMClient`);
  - `embedder`;
  - lazily built in-memory vector matrices (`chunk_matrix`, `memory_matrix`). **Call `nova.invalidate()` after any write** to chunks or memories.

  Feature modules (`answer`, `discovery`, `conflicts`, `insights`, `evaluation`) are plain functions that take `nova` as their first argument. `app.py` keeps one `Nova` instance in `_state["nova"]`. Tests swap it with `monkeypatch.setitem`.
- **Ingest pipeline** (`Nova.ingest`), in order:
  1. metadata and version detection via `series_key`;
  2. chunk and embed;
  3. heuristic extraction, plus optional LLM extraction whose units are dropped unless the quote is verified;
  4. store;
  5. `_link_versions` (evolution);
  6. `conflicts.detect_for_source`;
  7. `discovery.discover_for_source`.

  Discovery and conflicts therefore run **at ingest time** and persist their results in the `discoveries` and `links` tables.
- **Knowledge units** (the `memories` table) always carry verbatim `evidence`. Old document versions are never deleted: their units get `status='superseded'` and the source gets `superseded_by`.
- **Scoping** (`retrieval.Scope` and `eligible_sources`) is the single place that applies:
  - persona visibility;
  - project;
  - `as_of` time travel (latest version per series at that date);
  - history.

  Every read path must go through it, or through `nova.visible_sources(persona)`. The persona comes from the `X-Nova-Persona` header.
- **LLM usage** goes only through `LLMClient.complete()`. It handles the response cache, the credit budget hard stop (`BudgetExceeded`), usage logging and tolerant JSON parsing. Every caller must have a non-LLM fallback. The API key is read lazily from the environment via `Settings.api_key` and must never appear in any response. `tests/test_llm.py::test_api_never_exposes_key` enforces this.
- **Storage** (`db.py`): feature code writes portable SQL with `?` placeholders through `db.tx()` → `Conn.execute` / `Conn.insert` (insert returning the id, or None on `ON CONFLICT DO NOTHING`), `db.all/one/scalar`, and `db.fts_chunks/fts_memories`. Do not use SQLite-only SQL (`datetime('now')`, `julianday`, `GROUP_CONCAT`, `INSERT OR …`, `lastrowid`); use `db.now()` and Python-side date maths instead. Schema changes are new files in **both** `migrations/sqlite/` and `migrations/postgres/`. Original files go through `nova.store` (`storage.py`).
- **Production mode** (`NOVA_ENV=production`, `app.py`): Postgres required; admin token (`X-Nova-Admin`) on settings, seed, delete, wipe and reindex; per-IP rate limits; daily credit cap; Ollama refused. Conversations are scoped by the `X-Nova-Client` header.
- **AI usage is admin-only** (`app.is_admin`/`admin_view`): for non-admins, `/api/settings` returns only `PUBLIC_SETTINGS`, `/api/insights` drops `llm`, `/api/ask` drops `llm`, `/api/usage` is admin-gated, and AI error messages are generic. Credits, tokens, calls, provider and model names must never reach a regular user's UI. Tracking and limits are unchanged.
- **Thresholds are calibrated for the neural embedder** (bge-small). The hashing fallback uses different values:
  - `answer._cos_threshold`;
  - `discovery.INGEST_THRESHOLD`, `RADAR_THRESHOLD` and `ANSWER_THRESHOLD`;
  - `_Corpus.sem_lo` and `sem_hi`;
  - `conflicts.sem_min`.

  After changing extraction rules or scoring, re-run `scripts/nova_cli.py eval` on a fresh `NOVA_DATA_DIR` and check that every golden metric is still met. Then run the tests.

## Conventions

- The frontend has no build step and no libraries. Build DOM nodes with the `h()` helper. Insert server text with `textContent` or `esc()` and never as raw HTML. Syntax-check with `node --check` on a `.mjs` copy.
- On Windows, write files from Python with `encoding="utf-8"`. Writing without it silently produced cp1252 output once.
- Sample data (`sample_data/altair/`) is a fictional company with planted scenarios that `sample_data/eval.json` and the tests depend on. Editing those documents can change the evaluation results.
