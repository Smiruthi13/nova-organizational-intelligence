"""Copy a whole NOVA database from one backend to another (e.g. local SQLite -> Supabase).

Rows keep their ids, so links, discoveries and citations stay valid. The target must be
empty (or `replace=True`). Identity sequences are advanced past the copied ids.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from .db import TABLES_IN_ORDER, Database, PostgresDatabase

# generated / virtual columns that must not be inserted
SKIP_COLUMNS = {"tsv"}


def _columns(db: Database, table: str) -> list[str]:
    if db.dialect == "sqlite":
        cols = [r["name"] for r in db.all(f"PRAGMA table_info({table})")]
    else:
        cols = [r["column_name"] for r in db.all(
            """SELECT column_name FROM information_schema.columns WHERE table_name=? AND table_schema=current_schema()
               ORDER BY ordinal_position""", (table,))]
    return [c for c in cols if c not in SKIP_COLUMNS]


def copy_database(src: Database, dst: Database, replace: bool = False, batch: int = 500, log=print) -> dict:
    if dst.scalar("SELECT COUNT(*) FROM sources") and not replace:
        raise RuntimeError("Target database already holds sources; pass replace=True to overwrite it")
    counts = {}
    with dst.tx() as c:
        for t in reversed(TABLES_IN_ORDER):
            c.execute(f"DELETE FROM {t}")
    for t in TABLES_IN_ORDER:
        cols = [col for col in _columns(src, t) if col in set(_columns(dst, t))]
        rows = src.all(f"SELECT {', '.join(cols)} FROM {t}")
        # self-referencing FKs (superseded_by) are restored after all rows exist
        deferred = [col for col in ("superseded_by",) if col in cols]
        ins_cols = [col for col in cols if col not in deferred]
        sql = f"INSERT INTO {t} ({', '.join(ins_cols)}) VALUES ({', '.join('?' * len(ins_cols))})"
        with dst.tx() as c:
            for i in range(0, len(rows), batch):
                c.executemany(sql, [tuple(_value(r[col]) for col in ins_cols) for r in rows[i:i + batch]])
            for col in deferred:
                c.executemany(f"UPDATE {t} SET {col}=? WHERE id=?",
                              [(r[col], r["id"]) for r in rows if r[col] is not None])
        counts[t] = len(rows)
        log(f"  {t:15} {len(rows):6} rows")
    if isinstance(dst, PostgresDatabase):
        with dst.tx() as c:
            for t in TABLES_IN_ORDER:
                if "id" in _columns(dst, t):
                    c.execute(f"SELECT setval(pg_get_serial_sequence('{t}', 'id'), COALESCE((SELECT MAX(id) FROM {t}), 0) + 1, false)")
    elif dst.dialect == "sqlite":
        dst.after_bulk_delete()  # rebuild FTS
    return counts


def _value(v):
    return bytes(v) if isinstance(v, memoryview) else v


USAGE_TABLES = ("llm_usage", "llm_cache")


def import_usage(src_path: Path, dst: Database, log=print) -> dict:
    """Appends AI usage history and the response cache from another SQLite file.

    The source is opened read-only (never migrated or modified). Keeps the credit
    budget accurate when moving to a new database, and avoids paying twice for
    answers that are already cached.
    """
    src = sqlite3.connect(f"file:{Path(src_path).as_posix()}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    counts = {}
    try:
        usage = [dict(r) for r in src.execute("""SELECT purpose, model, prompt_tokens, completion_tokens, cost, cost_source,
                                                 cached, ok, error, latency_ms, created_at FROM llm_usage ORDER BY id""")]
        cache = [dict(r) for r in src.execute("SELECT key, response, created_at FROM llm_cache")]
    finally:
        src.close()
    existing = {(r["created_at"], r["purpose"], r["prompt_tokens"], r["completion_tokens"])
                for r in dst.all("SELECT created_at, purpose, prompt_tokens, completion_tokens FROM llm_usage")}
    new_usage = [u for u in usage if (u["created_at"], u["purpose"], u["prompt_tokens"], u["completion_tokens"]) not in existing]
    with dst.tx() as c:
        c.executemany("""INSERT INTO llm_usage(purpose, model, prompt_tokens, completion_tokens, cost, cost_source, cached, ok,
                         error, latency_ms, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                      [tuple(u.values()) for u in new_usage])
        c.executemany("INSERT INTO llm_cache(key, response, created_at) VALUES (?,?,?) ON CONFLICT(key) DO NOTHING",
                      [(r["key"], r["response"], r["created_at"]) for r in cache])
    counts = {"llm_usage": len(new_usage), "llm_cache": len(cache),
              "credits": round(sum(float(u["cost"] or 0) for u in new_usage), 6)}
    log(f"  imported {counts['llm_usage']} usage rows ({counts['credits']} credits) and up to {counts['llm_cache']} cached responses")
    return counts


def inspect_target(url: str) -> dict:
    """Read-only look at a PostgreSQL target: no migrations, no writes."""
    import psycopg
    from .db import secure_url
    out = {"tables": {}, "schema_version": None}
    with psycopg.connect(secure_url(url), connect_timeout=15, prepare_threshold=None) as conn:
        conn.read_only = True
        present = {r[0] for r in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()")}
        for t in ["schema_migrations", *TABLES_IN_ORDER]:
            if t in present:
                out["tables"][t] = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        if "schema_migrations" in present:
            out["schema_version"] = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
        out["database_size"] = conn.execute("SELECT pg_size_pretty(pg_database_size(current_database()))").fetchone()[0]
    return out


def source_counts(src: Database) -> dict:
    return {t: src.scalar(f"SELECT COUNT(*) FROM {t}") for t in TABLES_IN_ORDER}
