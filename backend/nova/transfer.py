"""Copy a whole NOVA database from one backend to another (e.g. local SQLite -> Supabase).

Rows keep their ids, so links, discoveries and citations stay valid. The target must be
empty (or `replace=True`). Identity sequences are advanced past the copied ids.
"""
from __future__ import annotations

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
