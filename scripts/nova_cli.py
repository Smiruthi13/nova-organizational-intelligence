"""NOVA command line.

    python scripts/nova_cli.py seed [--llm]          load the sample organisation
    python scripts/nova_cli.py ingest PATH... [--llm] ingest files or folders
    python scripts/nova_cli.py eval [--llm]          run the golden-set evaluation
    python scripts/nova_cli.py ask "question" [--llm]
    python scripts/nova_cli.py usage                 AI credit usage
    python scripts/nova_cli.py migrate               apply schema migrations (DATABASE_URL or local SQLite)
    python scripts/nova_cli.py copy-to-postgres URL|env [--replace] [--dry-run]
                                                     copy the local SQLite memory into PostgreSQL (e.g. Supabase)
    python scripts/nova_cli.py import-usage OTHER.db  append AI usage history + response cache from another SQLite file
    python scripts/nova_cli.py check                 show the effective configuration (no secrets)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from nova import answer, evaluation  # noqa: E402
from nova.config import ROOT, settings  # noqa: E402
from nova.core import Nova  # noqa: E402
from nova.db import open_database  # noqa: E402
from nova.transfer import copy_database, import_usage, inspect_target, source_counts  # noqa: E402
from nova.retrieval import Scope  # noqa: E402
from nova.seed import seed  # noqa: E402
from nova.text import SUPPORTED_EXTENSIONS, parse_file  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description="NOVA organizational memory CLI")
    ap.add_argument("command", choices=["seed", "ingest", "eval", "ask", "usage", "migrate", "copy-to-postgres", "check", "import-usage"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--llm", action="store_true", help="allow AI calls (spends credits)")
    ap.add_argument("--replace", action="store_true", help="copy-to-postgres: overwrite a non-empty target")
    ap.add_argument("--dry-run", action="store_true", help="copy-to-postgres: show what would be copied; write nothing")
    a = ap.parse_args()
    if a.command == "check":
        print(json.dumps(settings.public(), indent=2))
        print("database:", "postgres" if settings.database_url else f"sqlite {settings.db_path}")
        return
    if a.command == "migrate":
        db = open_database(settings.database_url, settings.db_path, settings.db_schema)
        print("applied:", db.migrate() or "nothing (up to date)", "| schema version:", db.schema_version())
        return
    if a.command == "copy-to-postgres":
        if not a.args:
            ap.error("copy-to-postgres needs the target postgresql:// URL (or 'env' to use DATABASE_URL)")
        url = settings.database_url if a.args[0] == "env" else a.args[0]
        if not url.startswith(("postgres://", "postgresql://")):
            ap.error("target must be a postgresql:// URL (or 'env' with DATABASE_URL set)")
        src = open_database("", settings.db_path)
        if a.dry_run:
            target = inspect_target(url)
            print(json.dumps({"source": str(settings.db_path), "source_rows": source_counts(src),
                              "target": target, "would_replace": bool(target["tables"].get("sources"))}, indent=2))
            print("dry run: nothing was written")
            return
        dst = open_database(url, settings.db_path, settings.db_schema)
        print(f"Copying {settings.db_path} -> {dst.describe()}")
        copy_database(src, dst, replace=a.replace)
        print("verify:", json.dumps({t: (src.scalar(f"SELECT COUNT(*) FROM {t}"), dst.scalar(f"SELECT COUNT(*) FROM {t}"))
                                     for t in ("sources", "chunks", "memories", "discoveries", "documents", "llm_usage")}))
        print("done")
        return
    if a.command == "import-usage":
        if not a.args:
            ap.error("import-usage needs the path of the SQLite file to read")
        db = open_database(settings.database_url, settings.db_path, settings.db_schema)
        import_usage(Path(a.args[0]), db)
        return
    nova = Nova(settings)
    if a.command == "seed":
        for r in seed(nova, use_llm=a.llm):
            print(f"{r['title'][:55]:56} v{r.get('version', 1)} units={r.get('memories', '-')} conflicts={r.get('conflicts', 0)} discoveries={r.get('discoveries', 0)}")
    elif a.command == "ingest":
        files = [f for p in a.args for f in (Path(p).rglob("*") if Path(p).is_dir() else [Path(p)]) if f.suffix.lower() in SUPPORTED_EXTENSIONS]
        for f in files:
            r = nova.ingest(parse_file(f.name, f.read_bytes()), filename=f.name, use_llm=a.llm)
            print(f"{f.name}: {'duplicate' if r.get('duplicate') else str(r['memories']) + ' units'}")
    elif a.command == "eval":
        rep = evaluation.run(nova, ROOT / "sample_data" / "eval.json", with_llm=a.llm)
        print(json.dumps({k: ({kk: vv for kk, vv in v.items() if kk != "rows"} if isinstance(v, dict) else v) for k, v in rep.items()}, indent=2))
    elif a.command == "ask":
        r = answer.ask(nova, " ".join(a.args), Scope(), mode="auto" if a.llm else "extractive", persist=False)
        print(r["answer"])
        for s in r.get("sources", []):
            if s.get("cited"):
                print(f"  [{s['ref']}] {s['title']} ({s['date']})")
    elif a.command == "usage":
        print(json.dumps(nova.llm.status(), indent=2))


if __name__ == "__main__":
    main()
