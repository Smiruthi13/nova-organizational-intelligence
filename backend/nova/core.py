"""NOVA service object: owns storage, embedder, LLM client and the in-memory
vector index, and implements the ingestion pipeline including memory evolution.

    parse -> metadata -> version detection -> chunk -> embed -> extract units
    -> verify -> store -> entities -> evolution links -> conflicts -> discovery
"""
from __future__ import annotations

import difflib
import json
import logging
import threading
import time
from dataclasses import dataclass

import numpy as np

from .config import Settings
from .db import open_database
from .embeddings import from_blob, get_embedder, to_blob
from .extract import HeuristicExtractor, extract_entities, llm_extract
from .llm import LLMClient
from .storage import DocumentStore
from .text import Meta, chunk_text, content_hash, extract_metadata, keywords, series_key

log = logging.getLogger("nova.core")

PERSONAS = {
    "member": ("all",),
    "lead": ("all", "team"),
    "executive": ("all", "team", "leadership"),
}


@dataclass
class Matrix:
    ids: np.ndarray
    vecs: np.ndarray
    meta: list[dict]


class Nova:
    def __init__(self, settings: Settings, llm_transport=None, embedder=None, storage_http=None):
        self.settings = settings
        if not settings.database_url:
            settings.data_dir.mkdir(parents=True, exist_ok=True)
        self.db = open_database(settings.database_url, settings.db_path, settings.db_schema)
        self.llm = LLMClient(settings, self.db, transport=llm_transport)
        self.store = DocumentStore(settings, self.db, http=storage_http)
        self.embedder = embedder or get_embedder(settings.embedder, settings.embed_model,
                                                 str(settings.model_dir))
        self._index_lock = threading.Lock()
        self._chunks: Matrix | None = None
        self._memories: Matrix | None = None
        self._ensure_embedder_consistency()

    # ------------------------------------------------------------------ index
    def _ensure_embedder_consistency(self) -> None:
        prev = self.db.kv_get("embedder")
        if prev and prev != self.embedder.name:
            log.warning("Embedder changed from %s to %s: re-embedding", prev, self.embedder.name)
            self.reembed_all()
        self.db.kv_set("embedder", self.embedder.name)

    def invalidate(self) -> None:
        with self._index_lock:
            self._chunks = None
            self._memories = None

    def chunk_matrix(self) -> Matrix:
        with self._index_lock:
            if self._chunks is None:
                rows = self.db.all("""SELECT c.id, c.embedding, c.source_id FROM chunks c""")
                self._chunks = self._build(rows)
            return self._chunks

    def memory_matrix(self) -> Matrix:
        with self._index_lock:
            if self._memories is None:
                rows = self.db.all("""SELECT m.id, m.embedding, m.source_id FROM memories m""")
                self._memories = self._build(rows)
            return self._memories

    def _build(self, rows: list[dict]) -> Matrix:
        dim = self.embedder.dim
        ids, vecs, meta = [], [], []
        for r in rows:
            v = from_blob(r["embedding"], dim)
            if v is None:
                continue
            ids.append(r["id"])
            vecs.append(v)
            meta.append({"source_id": r["source_id"]})
        if not vecs:
            return Matrix(np.zeros(0, dtype=np.int64), np.zeros((0, dim), dtype=np.float32), [])
        return Matrix(np.array(ids), np.vstack(vecs), meta)

    def embed(self, texts: list[str]) -> np.ndarray:
        return self.embedder.embed(texts)

    def reembed_all(self) -> dict:
        chunks = self.db.all("SELECT id, heading, text FROM chunks")
        mems = self.db.all("SELECT id, title, statement, rationale FROM memories")
        with self.db.tx() as c:
            for batch in _batches(chunks, 64):
                vecs = self.embed([(r["heading"] + "\n" + r["text"]).strip() for r in batch])
                c.executemany("UPDATE chunks SET embedding=? WHERE id=?", [(to_blob(v), r["id"]) for v, r in zip(vecs, batch)])
            for batch in _batches(mems, 64):
                vecs = self.embed([_mem_text(r) for r in batch])
                c.executemany("UPDATE memories SET embedding=? WHERE id=?", [(to_blob(v), r["id"]) for v, r in zip(vecs, batch)])
        self.invalidate()
        return {"chunks": len(chunks), "memories": len(mems)}

    # ------------------------------------------------------------------ access
    def visible_sources(self, persona: str = "executive") -> set[int]:
        allowed = PERSONAS.get(persona, PERSONAS["member"])
        q = ",".join("?" * len(allowed))
        return {r["id"] for r in self.db.all(f"SELECT id FROM sources WHERE visibility IN ({q})", allowed)}

    def touch_memories(self, ids: list[int]) -> None:
        if not ids:
            return
        with self.db.tx() as c:
            now = self.db.now()
            c.executemany("UPDATE memories SET access_count = access_count + 1, last_accessed = ? WHERE id=?",
                          [(now, i) for i in set(ids)])

    # ------------------------------------------------------------------ ingest
    def ingest(self, raw_text: str, filename: str = "", overrides: dict | None = None,
               use_llm: bool | None = None, run_discovery: bool = True, original: bytes | None = None,
               content_type: str = "") -> dict:
        t0 = time.perf_counter()
        overrides = {k: v for k, v in (overrides or {}).items() if v not in (None, "")}
        meta, body = extract_metadata(raw_text, filename)
        for k, v in overrides.items():
            if hasattr(meta, k):
                setattr(meta, k, v)
        if not body.strip():
            raise ValueError("Document has no extractable text")
        meta.visibility = meta.visibility if meta.visibility in ("all", "team", "leadership") else "all"
        h = content_hash(body)
        dup = self.db.one("SELECT id, title FROM sources WHERE content_hash=?", (h,))
        if dup:
            return {"source_id": dup["id"], "title": dup["title"], "duplicate": True}

        skey = series_key(meta.title)
        prev = self.db.one("""SELECT id, version, doc_date FROM sources WHERE series_key=? AND superseded_by IS NULL
                              AND (project=? OR project='' OR ?='') ORDER BY version DESC LIMIT 1""",
                           (skey, meta.project, meta.project)) if skey else None
        # A newer version must not be dated before the version it replaces.
        if prev and meta.doc_date and prev["doc_date"] and meta.doc_date < prev["doc_date"]:
            prev = None
        version = (prev["version"] + 1) if prev else 1

        chunks = chunk_text(body)
        chunk_vecs = self.embed([(c.heading + "\n" + c.text).strip() for c in chunks])

        want_llm = self.settings.llm_extraction if use_llm is None else use_llm
        people = [p.strip() for p in meta.authors.replace(";", ",").split(",") if p.strip()]
        extraction = None
        if want_llm and self.llm.available():
            extraction = llm_extract(self.llm, meta.title, body, chunks)
        heuristic = HeuristicExtractor().extract(body, chunks, people, meta.project)
        if extraction is None:
            extraction = heuristic
        else:
            # union entity sets; keep heuristic summary if model gave none
            for k, v in heuristic.entities.items():
                extraction.entities.setdefault(k, v)
            extraction.summary = extraction.summary or heuristic.summary

        units = extraction.units
        mem_vecs = self.embed([_mem_text({"title": u.title, "statement": u.statement, "rationale": u.rationale}) for u in units]) if units else []

        with self.db.tx() as c:
            sid = c.insert("""INSERT INTO sources(title, kind, project, team, authors, doc_date, visibility, filename, content,
                               content_hash, summary, version, series_key, extraction) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (meta.title, meta.kind, meta.project, meta.team, meta.authors, meta.doc_date, meta.visibility,
                             filename, body, h, extraction.summary, version, skey, extraction.origin))
            chunk_ids: dict[int, int] = {}
            for ch, v in zip(chunks, chunk_vecs):
                chunk_ids[ch.ordinal] = c.insert("INSERT INTO chunks(source_id, ordinal, heading, text, embedding) VALUES (?,?,?,?,?)",
                                                 (sid, ch.ordinal, ch.heading, ch.text, to_blob(v)))
            mem_ids = []
            for u, v in zip(units, mem_vecs):
                mid = c.insert("""INSERT INTO memories(source_id, chunk_id, type, title, statement, rationale, evidence, mem_date,
                                 project, confidence, origin, embedding) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                              (sid, chunk_ids.get(u.chunk_ordinal) if u.chunk_ordinal is not None else None, u.type, u.title,
                               u.statement, u.rationale, u.evidence, u.mem_date or meta.doc_date, meta.project,
                               u.confidence, u.origin, to_blob(v)))
                mem_ids.append(mid)
            self._store_entities(c, sid, extraction.entities, list(zip(mem_ids, units)), body)
            if prev:
                c.execute("UPDATE sources SET superseded_by=? WHERE id=?", (sid, prev["id"]))
            if original is not None:
                self.store.save(c, sid, filename or f"{meta.title}.txt", original, content_type)
        self.invalidate()

        evolution = self._link_versions(prev["id"], sid) if prev else None
        from . import conflicts, discovery  # local import avoids cycles
        found_conflicts = conflicts.detect_for_source(self, sid)
        found_disc = discovery.discover_for_source(self, sid) if run_discovery else []
        return {
            "source_id": sid, "title": meta.title, "kind": meta.kind, "project": meta.project, "date": meta.doc_date,
            "version": version, "replaces": prev["id"] if prev else None, "chunks": len(chunks), "memories": len(units),
            "entities": len(extraction.entities), "extraction": extraction.origin, "evolution": evolution,
            "conflicts": len(found_conflicts), "discoveries": len(found_disc),
            "elapsed_ms": int((time.perf_counter() - t0) * 1000), "duplicate": False,
        }

    def _store_entities(self, c, sid: int, ents: dict[str, str], mems: list, body: str) -> None:
        lower_body = body.lower()
        for name, typ in ents.items():
            norm = name.lower().strip()
            if not norm:
                continue
            row = c.execute("SELECT id, type FROM entities WHERE norm=?", (norm,)).fetchone()
            if row:
                eid = row[0]
                if row[1] == "topic" and typ != "topic":
                    c.execute("UPDATE entities SET type=? WHERE id=?", (typ, eid))
            else:
                eid = c.insert("INSERT INTO entities(name, norm, type) VALUES (?,?,?)", (name, norm, typ))
            c.execute("INSERT INTO mentions(entity_id, source_id, memory_id, count) VALUES (?,?,NULL,?)",
                      (eid, sid, max(1, lower_body.count(norm))))
            for mid, u in mems:
                if norm in (u.statement + " " + u.evidence + " " + u.rationale).lower():
                    c.execute("INSERT INTO mentions(entity_id, source_id, memory_id, count) VALUES (?,?,?,1)", (eid, sid, mid))

    def _link_versions(self, old_sid: int, new_sid: int) -> dict:
        """Memory evolution: pairs units of the old and new version. Changed units get
        a 'supersedes' link; the old version's units are marked superseded but kept."""
        old = self.db.all("SELECT id, type, statement, embedding FROM memories WHERE source_id=?", (old_sid,))
        new = self.db.all("SELECT id, type, statement, embedding FROM memories WHERE source_id=?", (new_sid,))
        dim = self.embedder.dim
        changed, unchanged, removed = [], [], []
        matched_new: set[int] = set()
        with self.db.tx() as c:
            for o in old:
                ov = from_blob(o["embedding"], dim)
                best, best_s = None, 0.0
                for n in new:
                    nv = from_blob(n["embedding"], dim)
                    if ov is None or nv is None:
                        continue
                    s = float(np.dot(ov, nv))
                    if s > best_s:
                        best, best_s = n, s
                if best and best_s >= 0.97 or (best and o["statement"].strip() == best["statement"].strip()):
                    unchanged.append(o["id"])
                    matched_new.add(best["id"])
                elif best and best_s >= 0.72:
                    changed.append({"old": o["id"], "new": best["id"], "similarity": round(best_s, 3)})
                    matched_new.add(best["id"])
                    c.execute("""INSERT INTO links(from_memory, to_memory, relation, score, detail, status)
                                 VALUES (?,?,?,?,?,'confirmed') ON CONFLICT DO NOTHING""",
                              (best["id"], o["id"], "supersedes", best_s, json.dumps({"reason": "newer version of the same document"})))
                    c.execute("UPDATE memories SET superseded_by=? WHERE id=?", (best["id"], o["id"]))
                else:
                    removed.append(o["id"])
                c.execute("UPDATE memories SET status='superseded' WHERE id=?", (o["id"],))
        added = [n["id"] for n in new if n["id"] not in matched_new]
        return {"changed": changed, "unchanged": len(unchanged), "removed": removed, "added": added}

    # ------------------------------------------------------------------ queries
    def source_detail(self, sid: int) -> dict | None:
        s = self.db.one("SELECT * FROM sources WHERE id=?", (sid,))
        if not s:
            return None
        s.pop("content_hash", None)
        s["chunks"] = self.db.all("SELECT id, ordinal, heading, text FROM chunks WHERE source_id=? ORDER BY ordinal", (sid,))
        s["memories"] = self.db.all("""SELECT id, type, title, statement, rationale, evidence, status, confidence, origin, chunk_id
                                       FROM memories WHERE source_id=? ORDER BY id""", (sid,))
        s["entities"] = self.db.all("""SELECT e.id, e.name, e.type, SUM(m.count) n FROM mentions m JOIN entities e ON e.id=m.entity_id
                                       WHERE m.source_id=? AND m.memory_id IS NULL GROUP BY e.id ORDER BY n DESC LIMIT 40""", (sid,))
        s["versions"] = self.db.all("""SELECT id, title, version, doc_date, created_at, superseded_by FROM sources
                                       WHERE series_key=? AND series_key!='' ORDER BY version""", (s["series_key"],))
        s["document"] = self.store.info(sid)
        return s

    def diff(self, old_id: int, new_id: int) -> dict:
        a = self.db.one("SELECT id, title, version, content FROM sources WHERE id=?", (old_id,))
        b = self.db.one("SELECT id, title, version, content FROM sources WHERE id=?", (new_id,))
        if not a or not b:
            raise KeyError("source not found")
        lines = list(difflib.unified_diff(a["content"].splitlines(), b["content"].splitlines(), lineterm="", n=1))
        links = self.db.all("""SELECT l.score, n.id new_id, n.statement new_statement, o.id old_id, o.statement old_statement
                               FROM links l JOIN memories n ON n.id=l.from_memory JOIN memories o ON o.id=l.to_memory
                               WHERE l.relation='supersedes' AND n.source_id=? AND o.source_id=?""", (new_id, old_id))
        return {"old": {k: a[k] for k in ("id", "title", "version")}, "new": {k: b[k] for k in ("id", "title", "version")},
                "diff": lines[2:], "changed_memories": links}

    def delete_source(self, sid: int) -> bool:
        docs = self.db.all("SELECT backend, path FROM documents WHERE source_id=?", (sid,))
        with self.db.tx() as c:
            # deleting the latest version re-activates the version it replaced
            prev_ids = [r["id"] for r in c.execute("SELECT id FROM sources WHERE superseded_by=?", (sid,)).fetchall()]
            c.execute("UPDATE sources SET superseded_by=NULL WHERE superseded_by=?", (sid,))
            for pid in prev_ids:
                c.execute("UPDATE memories SET status='current', superseded_by=NULL WHERE source_id=?", (pid,))
            n = c.execute("DELETE FROM sources WHERE id=?", (sid,)).rowcount
            c.execute("DELETE FROM entities WHERE id NOT IN (SELECT DISTINCT entity_id FROM mentions)")
        self.store.delete_external(docs)
        self.invalidate()
        return n > 0

    def reset(self) -> None:
        docs = self.db.all("SELECT backend, path FROM documents")
        with self.db.tx() as c:
            for t in ("discoveries", "links", "mentions", "entities", "memories", "chunks", "documents", "sources",
                      "messages", "conversations", "query_log"):
                c.execute(f"DELETE FROM {t}")
        self.db.after_bulk_delete()
        self.store.delete_external(docs)
        self.invalidate()


def _mem_text(r: dict) -> str:
    return f"{r.get('title', '')}. {r.get('statement', '')} {r.get('rationale', '') or ''}".strip()


def _batches(items: list, n: int):
    for i in range(0, len(items), n):
        yield items[i:i + n]


__all__ = ["Nova", "PERSONAS", "Meta", "keywords", "extract_entities"]
