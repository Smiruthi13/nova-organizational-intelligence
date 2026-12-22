# Contributing to NOVA

Thanks for your interest! Issues and pull requests are welcome.

## Development setup

```bash
python3.12 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate  (or just run .\run.ps1)
pip install -r requirements-dev.txt
cp .env.example .env                 # AI is optional; leave ADAPTION_API_KEY empty for local mode
PYTHONPATH=backend uvicorn nova.app:app --reload
```

## Before opening a pull request

```bash
python -m pytest -q                                          # full suite, no network, no AI credits
NOVA_DATA_DIR=$(mktemp -d) PYTHONPATH=backend python scripts/nova_cli.py seed
NOVA_DATA_DIR=<same dir> PYTHONPATH=backend python scripts/nova_cli.py eval   # golden metrics
```

CI runs the suite on SQLite **and** PostgreSQL, checks the frontend syntax and builds the Docker
image. Please keep all of them green.

## Conventions

- **Portable SQL only.** Write `?` placeholders through `db.tx()`; no SQLite-only functions.
  Schema changes are new numbered files in **both** `backend/nova/migrations/sqlite/` and
  `backend/nova/migrations/postgres/`.
- **Every AI feature needs a non-AI fallback.** All model calls go through
  `LLMClient.complete()`, which enforces the cache, the budget and usage logging.
- **Evidence first.** Knowledge units, answers and discoveries must cite verbatim source text.
- **Frontend:** no build step and no libraries. Insert server text with `textContent`, never as
  raw HTML.
- **Never commit secrets** or real organisational documents. Sample data lives in
  `sample_data/altair/` (a fictional company); editing it can change the evaluation results.
- Thresholds are calibrated for the neural embedder: after changing extraction or scoring,
  re-run the golden evaluation and check that every metric still holds.
