"""Persistent storage for original uploaded files.

Backends (NOVA_STORAGE):
* db        — bytes stored in the `documents` table of the main database. With
              Supabase this is Postgres, so nothing ever touches Render's disk.
* supabase  — Supabase Storage bucket via its REST API (service-role key, server
              side only). Metadata stays in `documents`; bytes live in the bucket.

Either way the extracted text is always stored in `sources.content`, so search,
answers and discovery never depend on the original file being available.
"""
from __future__ import annotations

import hashlib
import logging
import re
from typing import Callable

import httpx

log = logging.getLogger("nova.storage")

HTTP = Callable[..., httpx.Response]


class StorageError(RuntimeError):
    pass


def _safe_name(name: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "file"
    return name[:120]


class DocumentStore:
    def __init__(self, settings, db, http: HTTP | None = None):
        self.settings = settings
        self.db = db
        self.http = http or self._http

    @staticmethod
    def _http(method: str, url: str, **kw) -> httpx.Response:
        with httpx.Client(timeout=30) as client:
            return client.request(method, url, **kw)

    @property
    def backend(self) -> str:
        s = self.settings
        if s.storage == "supabase" and s.supabase_url and s.supabase_service_key:
            return "supabase"
        return "db"

    def _headers(self) -> dict:
        key = self.settings.supabase_service_key
        return {"Authorization": f"Bearer {key}", "apikey": key}

    def _object_url(self, path: str) -> str:
        s = self.settings
        return f"{s.supabase_url}/storage/v1/object/{s.supabase_bucket}/{path}"

    # ------------------------------------------------------------------ API
    def save(self, conn, source_id: int, filename: str, data: bytes, content_type: str = "") -> int:
        """Stores the original file within the caller's transaction (`conn`)."""
        digest = hashlib.sha256(data).hexdigest()
        ctype = content_type or "application/octet-stream"
        if self.backend == "supabase":
            path = f"{digest[:2]}/{digest}/{_safe_name(filename)}"
            r = self.http("POST", self._object_url(path), content=data,
                          headers={**self._headers(), "Content-Type": ctype, "x-upsert": "true"})
            if r.status_code >= 400:
                raise StorageError(f"Supabase Storage upload failed (HTTP {r.status_code})")
            return conn.insert("""INSERT INTO documents(source_id, filename, content_type, size, sha256, backend, path)
                                  VALUES (?,?,?,?,?,?,?)""", (source_id, filename, ctype, len(data), digest, "supabase", path))
        return conn.insert("""INSERT INTO documents(source_id, filename, content_type, size, sha256, backend, data)
                              VALUES (?,?,?,?,?,?,?)""", (source_id, filename, ctype, len(data), digest, "db", data))

    def info(self, source_id: int) -> dict | None:
        return self.db.one("""SELECT id, filename, content_type, size, sha256, backend, created_at FROM documents
                              WHERE source_id=? ORDER BY id DESC LIMIT 1""", (source_id,))

    def load(self, source_id: int) -> tuple[dict, bytes] | None:
        row = self.db.one("SELECT * FROM documents WHERE source_id=? ORDER BY id DESC LIMIT 1", (source_id,))
        if not row:
            return None
        if row["backend"] == "supabase":
            r = self.http("GET", self._object_url(row["path"]), headers=self._headers())
            if r.status_code >= 400:
                raise StorageError(f"Supabase Storage download failed (HTTP {r.status_code})")
            data = r.content
        else:
            data = bytes(row["data"] or b"")
        row.pop("data", None)
        return row, data

    def delete_external(self, rows: list[dict]) -> None:
        """Best-effort removal of bucket objects after their DB rows were deleted."""
        paths = [r["path"] for r in rows if r.get("backend") == "supabase" and r.get("path")]
        if not paths or self.backend != "supabase":
            return
        try:
            self.http("DELETE", f"{self.settings.supabase_url}/storage/v1/object/{self.settings.supabase_bucket}",
                      json={"prefixes": paths}, headers=self._headers())
        except httpx.HTTPError as e:  # orphaned objects are harmless; log and continue
            log.warning("Could not delete stored objects: %s", type(e).__name__)

    def status(self) -> dict:
        n, size = 0, 0
        row = self.db.one("SELECT COUNT(*) AS n, COALESCE(SUM(size),0) AS size FROM documents")
        if row:
            n, size = row["n"], row["size"]
        return {"backend": self.backend, "files": n, "bytes": int(size or 0)}
