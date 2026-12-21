"""Storage layer with two interchangeable backends.

* SQLite (local development, tests): one file, WAL mode, FTS5 for lexical search.
* PostgreSQL (production, e.g. Supabase): connection pool, tsvector + GIN for
  lexical search.

Application code writes portable SQL with `?` placeholders and goes through the
small API below (`tx`, `all`, `one`, `scalar`, `Conn.execute`, `Conn.insert`,
`fts_*`). Schema changes are versioned migrations in `migrations/<dialect>/`.

Vectors are stored as float32 bytes next to the rows they describe and cached in
memory by the retrieval layer (fine up to ~10^5 chunks; see ARCHITECTURE.md).
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

log = logging.getLogger("nova.db")

MIGRATIONS = Path(__file__).parent / "migrations"
TABLES_IN_ORDER = ["sources", "chunks", "memories", "entities", "mentions", "links", "discoveries", "conversations",
                   "messages", "query_log", "llm_usage", "llm_cache", "kv", "documents"]


class Row(dict):
    """Dict row that also supports positional access (row[0])."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _terms(words: list[str]) -> list[str]:
    return [w for w in (re.sub(r"[^a-z0-9]", "", w.lower()) for w in words) if len(w) >= 2]


class _Cursor:
    def __init__(self, raw, lastrowid=None):
        self._raw = raw
        self.lastrowid = lastrowid if lastrowid is not None else getattr(raw, "lastrowid", None)

    @property
    def rowcount(self) -> int:
        return self._raw.rowcount

    def fetchone(self):
        r = self._raw.fetchone()
        return Row(r) if r is not None else None

    def fetchall(self):
        return [Row(r) for r in self._raw.fetchall()]


class Conn:
    """Transaction-scoped connection wrapper with portable SQL."""

    def __init__(self, db: "Database", raw):
        self.db = db
        self.raw = raw

    def execute(self, sql: str, params: tuple | list = ()) -> _Cursor:
        return _Cursor(self.db._exec(self.raw, sql, params))

    def executemany(self, sql: str, seq) -> None:
        self.db._execmany(self.raw, sql, seq)

    def insert(self, sql: str, params: tuple | list = ()) -> int | None:
        """INSERT returning the new id, or None if ON CONFLICT DO NOTHING skipped it."""
        return self.db._insert(self.raw, sql, params)


class Database:
    dialect = "abstract"

    # -- to implement
    @contextmanager
    def tx(self) -> Iterator[Conn]:  # pragma: no cover
        raise NotImplementedError
        yield

    def _read(self, sql: str, params) -> list[Row]:  # pragma: no cover
        raise NotImplementedError

    # -- shared API
    def all(self, sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self._read(sql, params)]

    def one(self, sql: str, params: tuple | list = ()) -> dict[str, Any] | None:
        rows = self._read(sql, params)
        return dict(rows[0]) if rows else None

    def scalar(self, sql: str, params: tuple | list = ()) -> Any:
        rows = self._read(sql, params)
        return rows[0][0] if rows else None

    def kv_get(self, key: str, default: Any = None) -> Any:
        v = self.scalar("SELECT value FROM kv WHERE key=?", (key,))
        return json.loads(v) if v is not None else default

    def kv_set(self, key: str, value: Any) -> None:
        with self.tx() as c:
            c.execute("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                      (key, json.dumps(value)))

    def now(self) -> str:
        return utcnow()

    def ping(self) -> bool:
        return self.scalar("SELECT 1") == 1

    # -- migrations
    def migrate(self) -> list[str]:
        applied_now = []
        with self.tx() as c:
            c.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
        done = {r["version"] for r in self.all("SELECT version FROM schema_migrations")}
        for f in sorted((MIGRATIONS / self.dialect).glob("*.sql")):
            if f.stem in done:
                continue
            log.info("Applying migration %s (%s)", f.stem, self.dialect)
            self._run_script(f.read_text(encoding="utf-8"))
            with self.tx() as c:
                c.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (?,?)", (f.stem, utcnow()))
            applied_now.append(f.stem)
        return applied_now

    def schema_version(self) -> str:
        return self.scalar("SELECT MAX(version) FROM schema_migrations") or ""

    def close(self) -> None:  # pragma: no cover
        pass


# --------------------------------------------------------------------------- SQLite
class SQLiteDatabase(Database):
    dialect = "sqlite"

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self.write_lock = threading.RLock()
        self.migrate()

    def connect(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA synchronous=NORMAL")
            self._local.conn = conn
        return conn

    @contextmanager
    def tx(self) -> Iterator[Conn]:
        with self.write_lock:
            conn = self.connect()
            try:
                yield Conn(self, conn)
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def _read(self, sql, params):
        return [Row(dict(r)) for r in self.connect().execute(sql, params).fetchall()]

    def _exec(self, raw, sql, params):
        cur = raw.execute(sql, params)
        return _SqliteCursorAdapter(cur)

    def _execmany(self, raw, sql, seq):
        raw.executemany(sql, seq)

    def _insert(self, raw, sql, params):
        cur = raw.execute(sql, params)
        return cur.lastrowid if cur.rowcount else None

    def _run_script(self, script: str) -> None:
        with self.write_lock:
            self.connect().executescript(script)

    # lexical search -----------------------------------------------------
    def fts_chunks(self, words: list[str], limit: int) -> list[dict]:
        terms = _terms(words)
        if not terms:
            return []
        q = " OR ".join(f'"{t}"' for t in terms)
        return self.all("""SELECT c.id, c.source_id, -bm25(chunks_fts) AS score FROM chunks_fts
                           JOIN chunks c ON c.id = chunks_fts.rowid WHERE chunks_fts MATCH ?
                           ORDER BY bm25(chunks_fts) LIMIT ?""", (q, limit))

    def fts_memories(self, words: list[str], limit: int) -> list[dict]:
        terms = _terms(words)
        if not terms:
            return []
        q = " OR ".join(f'"{t}"' for t in terms)
        return self.all("""SELECT m.id, m.source_id, -bm25(memories_fts) AS score FROM memories_fts
                           JOIN memories m ON m.id = memories_fts.rowid WHERE memories_fts MATCH ?
                           ORDER BY bm25(memories_fts) LIMIT ?""", (q, limit))

    def after_bulk_delete(self) -> None:
        with self.tx() as c:
            c.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('rebuild')")
            c.execute("INSERT INTO memories_fts(memories_fts) VALUES('rebuild')")

    def describe(self) -> str:
        return f"sqlite:{self.path.name}"

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None


class _SqliteCursorAdapter:
    def __init__(self, cur):
        self._cur = cur
        self.lastrowid = cur.lastrowid

    @property
    def rowcount(self):
        return self._cur.rowcount

    def fetchone(self):
        r = self._cur.fetchone()
        return dict(r) if r is not None else None

    def fetchall(self):
        return [dict(r) for r in self._cur.fetchall()]


# --------------------------------------------------------------------------- PostgreSQL
def _pg_sql(sql: str) -> str:
    # portable '?' placeholders -> psycopg '%s'; literal '%' must be doubled
    return sql.replace("%", "%%").replace("?", "%s")


class PostgresDatabase(Database):
    dialect = "postgres"

    def __init__(self, url: str, schema: str = "", min_size: int = 1, max_size: int = 6):
        import psycopg
        from psycopg.rows import dict_row
        from psycopg.types.numeric import FloatLoader
        from psycopg_pool import ConnectionPool

        self._psycopg = psycopg
        self.schema = schema
        self._url = url

        def configure(conn):
            conn.adapters.register_loader("numeric", FloatLoader)  # AVG/SUM -> float, not Decimal
            if schema:
                conn.execute(f'SET search_path TO "{schema}"')
                conn.commit()

        kwargs = {"row_factory": dict_row, "prepare_threshold": None, "autocommit": False,
                  "connect_timeout": 10, "application_name": "nova"}
        self.pool = ConnectionPool(url, min_size=min_size, max_size=max_size, kwargs=kwargs, configure=configure,
                                   open=True, timeout=30, max_idle=300, check=ConnectionPool.check_connection)
        self.pool.wait(timeout=30)
        if schema:
            with self.tx() as c:
                c.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
        self.migrate()

    @contextmanager
    def tx(self) -> Iterator[Conn]:
        with self.pool.connection() as conn:
            with conn.transaction():
                yield Conn(self, conn)

    def _read(self, sql, params):
        with self.pool.connection() as conn:
            with conn.transaction():
                return [Row(r) for r in conn.execute(_pg_sql(sql), params).fetchall()]

    def _exec(self, raw, sql, params):
        return raw.execute(_pg_sql(sql), params)

    def _execmany(self, raw, sql, seq):
        with raw.cursor() as cur:
            cur.executemany(_pg_sql(sql), list(seq))

    def _insert(self, raw, sql, params):
        row = raw.execute(_pg_sql(sql.rstrip().rstrip(";") + " RETURNING id"), params).fetchone()
        return row["id"] if row else None

    def _run_script(self, script: str) -> None:
        with self.pool.connection() as conn:
            with conn.transaction():
                conn.execute(script)

    # lexical search -----------------------------------------------------
    def fts_chunks(self, words: list[str], limit: int) -> list[dict]:
        terms = _terms(words)
        if not terms:
            return []
        q = " or ".join(terms)
        return self.all("""SELECT c.id, c.source_id, ts_rank(c.tsv, q, 1) AS score
                           FROM chunks c, websearch_to_tsquery('english', ?) q WHERE c.tsv @@ q
                           ORDER BY score DESC LIMIT ?""", (q, limit))

    def fts_memories(self, words: list[str], limit: int) -> list[dict]:
        terms = _terms(words)
        if not terms:
            return []
        q = " or ".join(terms)
        return self.all("""SELECT m.id, m.source_id, ts_rank(m.tsv, q, 1) AS score
                           FROM memories m, websearch_to_tsquery('english', ?) q WHERE m.tsv @@ q
                           ORDER BY score DESC LIMIT ?""", (q, limit))

    def after_bulk_delete(self) -> None:
        pass

    def describe(self) -> str:
        info = self._psycopg.conninfo.conninfo_to_dict(self._url)
        return f"postgres:{info.get('host', '?')}/{info.get('dbname', '?')}"

    def drop_schema(self) -> None:
        """Test helper: removes this instance's private schema."""
        if self.schema:
            with self.tx() as c:
                c.execute(f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE')

    def close(self) -> None:
        self.pool.close()


def secure_url(url: str) -> str:
    """Remote Postgres must use TLS: add sslmode=require unless the URL already chooses a mode."""
    from psycopg.conninfo import conninfo_to_dict, make_conninfo
    info = conninfo_to_dict(url)
    host = str(info.get("host", ""))
    if "sslmode" not in info and host not in ("", "localhost", "127.0.0.1", "::1") and not host.startswith("/"):
        return make_conninfo(url, sslmode="require")
    return url


def open_database(database_url: str, sqlite_path: Path, schema: str = "") -> Database:
    if database_url.startswith(("postgres://", "postgresql://")):
        return PostgresDatabase(secure_url(database_url), schema=schema)
    return SQLiteDatabase(sqlite_path)
