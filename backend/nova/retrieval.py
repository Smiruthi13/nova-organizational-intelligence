"""Hybrid retrieval: full-text search (SQLite FTS5 BM25 or PostgreSQL ts_rank) plus
dense vectors, fused by magnitude with an RRF tiebreaker, and filtered by persona
visibility, project and time scope."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np

from .text import STOPWORDS, keywords, tokenize

RRF_K = 60
WHY_RX = re.compile(r"\b(why|reason|rationale|decid\w*|decision|chose|choose|justif\w*)\b", re.I)
CURRENT_RX = re.compile(r"\b(current(ly)?|latest|now|today|presently|still|newest|up[- ]to[- ]date)\b", re.I)
HOW_RX = re.compile(r"\b(how (did|do|to|was)|fix\w*|solv\w*|resolv\w*|workaround|root cause)\b", re.I)


@dataclass
class Scope:
    persona: str = "executive"
    project: str = ""
    as_of: str = ""                 # ISO date: answer as the organisation knew it then
    include_history: bool = False   # include superseded versions
    kinds: list[str] = field(default_factory=list)


def query_terms(text: str, max_terms: int = 24) -> list[str]:
    """Distinct non-stopword terms for lexical search (escaped by the DB layer)."""
    seen: list[str] = []
    for w in tokenize(text):
        w = re.sub(r"[^a-z0-9]", "", w)
        if len(w) < 2 or w in STOPWORDS or w in seen:
            continue
        seen.append(w)
        if len(seen) >= max_terms:
            break
    return seen


def eligible_sources(nova, scope: Scope) -> dict[int, dict]:
    rows = nova.db.all("""SELECT id, title, kind, project, doc_date, version, series_key, superseded_by, visibility, created_at
                          FROM sources""")
    visible = nova.visible_sources(scope.persona)
    out: dict[int, dict] = {}
    if scope.as_of:
        # latest version of each series that existed on the as_of date
        best: dict[str, dict] = {}
        for r in rows:
            d = r["doc_date"] or r["created_at"][:10]
            if d > scope.as_of:
                continue
            key = r["series_key"] or f"#{r['id']}"
            if key not in best or r["version"] > best[key]["version"]:
                best[key] = r
        candidates = list(best.values())
    else:
        candidates = [r for r in rows if scope.include_history or r["superseded_by"] is None]
    for r in candidates:
        if r["id"] not in visible:
            continue
        if scope.project and r["project"].lower() != scope.project.lower():
            continue
        if scope.kinds and r["kind"] not in scope.kinds:
            continue
        out[r["id"]] = r
    return out


def search_chunks(nova, query: str, scope: Scope, k: int = 8, extra_terms: str = "") -> list[dict]:
    sources = eligible_sources(nova, scope)
    if not sources:
        return []
    ranked: dict[int, dict] = {}

    # --- lexical
    words = query_terms(query + " " + extra_terms)
    if words:
        rank = 0
        for r in nova.db.fts_chunks(words, 60):
            if r["source_id"] not in sources:
                continue
            rank += 1
            ranked.setdefault(r["id"], {"lex_rank": None, "vec_rank": None, "cos": 0.0, "bm25": 0.0})
            ranked[r["id"]].update(lex_rank=rank, bm25=float(r["score"]))

    # --- dense
    m = nova.chunk_matrix()
    qv = nova.embed([query + (" " + extra_terms if extra_terms else "")])[0]
    if len(m.ids):
        sims = m.vecs @ qv
        order = np.argsort(-sims)
        rank = 0
        for idx in order[:200]:
            if m.meta[idx]["source_id"] not in sources:
                continue
            rank += 1
            cid = int(m.ids[idx])
            ranked.setdefault(cid, {"lex_rank": None, "vec_rank": None, "cos": 0.0, "bm25": 0.0})
            ranked[cid].update(vec_rank=rank, cos=float(sims[idx]))
            if rank >= 60:
                break
        # cosine for lexical-only hits too
        pos = {int(i): j for j, i in enumerate(m.ids)}
        for cid, info in ranked.items():
            if info["vec_rank"] is None and cid in pos:
                info["cos"] = float(sims[pos[cid]])

    if not ranked:
        return []
    for info in ranked.values():
        info["rrf"] = sum(1.0 / (RRF_K + r) for r in (info["lex_rank"], info["vec_rank"]) if r)
    top = sorted(ranked.items(), key=lambda kv: -kv[1]["rrf"])[: max(k * 3, 20)]
    ids = [cid for cid, _ in top]
    rows = {r["id"]: r for r in nova.db.all(
        f"SELECT id, source_id, ordinal, heading, text FROM chunks WHERE id IN ({','.join('?' * len(ids))})", ids)}

    qkw = keywords(query)
    why, how = bool(WHY_RX.search(query)), bool(HOW_RX.search(query))
    current = bool(CURRENT_RX.search(query))
    mem_types = _memory_types_by_chunk(nova, ids)
    max_bm25 = max((info["bm25"] for _, info in top), default=0.0) or 1.0
    results = []
    for cid, info in top:
        r = rows.get(cid)
        if not r:
            continue
        src = sources[r["source_id"]]
        overlap = len(qkw & keywords(r["text"] + " " + r["heading"] + " " + src["title"])) / max(1, len(qkw))
        # Score fusion keeps magnitudes (RRF alone discards them): dense similarity,
        # query-term coverage and normalised BM25, with RRF as a small tiebreaker.
        score = 0.55 * info["cos"] + 0.25 * overlap + 0.2 * (info["bm25"] / max_bm25) + 2.0 * info["rrf"]
        # intent-aware nudges: decision rationale for "why", solutions for "how"
        types = mem_types.get(cid, set())
        if why and "decision" in types:
            score += 0.02
        if how and types & {"solution", "lesson"}:
            score += 0.02
        results.append({
            "chunk_id": cid, "source_id": r["source_id"], "title": src["title"], "kind": src["kind"],
            "project": src["project"], "date": src["doc_date"], "version": src["version"],
            "superseded": src["superseded_by"] is not None, "heading": r["heading"], "text": r["text"],
            "score": round(score, 4), "cos": round(info["cos"], 4), "bm25": round(info["bm25"], 3),
            "lexical": info["lex_rank"] is not None, "overlap": round(overlap, 3),
        })
    if current:
        _prefer_recent(results)
    results.sort(key=lambda x: -x["score"])
    # diversity: at most 3 chunks per source in the final list
    per_source: dict[int, int] = {}
    final = []
    for r in results:
        if per_source.get(r["source_id"], 0) >= 3:
            continue
        per_source[r["source_id"]] = per_source.get(r["source_id"], 0) + 1
        final.append(r)
        if len(final) >= k:
            break
    return final


def _prefer_recent(results: list[dict], window: float = 0.06, bonus: float = 0.05) -> None:
    """'What is the current X?': among near-equal top passages, newer documents win."""
    if not results:
        return
    best = max(r["score"] for r in results)
    near = [r for r in results if r["score"] >= best - window and r["date"]]
    if len(near) < 2:
        return
    newest = max(r["date"] for r in near)
    for r in near:
        if r["date"] == newest:
            r["score"] = round(r["score"] + bonus, 4)


def _memory_types_by_chunk(nova, chunk_ids: list[int]) -> dict[int, set]:
    if not chunk_ids:
        return {}
    out: dict[int, set] = {}
    for r in nova.db.all(f"SELECT chunk_id, type FROM memories WHERE chunk_id IN ({','.join('?' * len(chunk_ids))})", chunk_ids):
        out.setdefault(r["chunk_id"], set()).add(r["type"])
    return out


def search_memories(nova, query: str, scope: Scope, k: int = 8, types: list[str] | None = None) -> list[dict]:
    sources = eligible_sources(nova, scope)
    m = nova.memory_matrix()
    if not len(m.ids) or not sources:
        return []
    qv = nova.embed([query])[0]
    sims = m.vecs @ qv
    ranked: dict[int, dict] = {}
    order = np.argsort(-sims)
    rank = 0
    for idx in order[:300]:
        if m.meta[idx]["source_id"] not in sources:
            continue
        rank += 1
        ranked[int(m.ids[idx])] = {"vec_rank": rank, "cos": float(sims[idx]), "lex_rank": None}
        if rank >= 50:
            break
    words = query_terms(query)
    if words:
        rank = 0
        for r in nova.db.fts_memories(words, 50):
            if r["source_id"] not in sources:
                continue
            rank += 1
            ranked.setdefault(r["id"], {"vec_rank": None, "cos": 0.0, "lex_rank": None})["lex_rank"] = rank
    if not ranked:
        return []
    ids = list(ranked)
    rows = nova.db.all(f"""SELECT m.id, m.type, m.title, m.statement, m.rationale, m.evidence, m.status, m.mem_date, m.project,
                           m.source_id, m.access_count, s.title source_title FROM memories m JOIN sources s ON s.id=m.source_id
                           WHERE m.id IN ({','.join('?' * len(ids))})""", ids)
    out = []
    for r in rows:
        if types and r["type"] not in types:
            continue
        info = ranked[r["id"]]
        r["score"] = round(sum(1.0 / (RRF_K + x) for x in (info["vec_rank"], info["lex_rank"]) if x), 5)
        r["cos"] = round(info["cos"], 4)
        out.append(r)
    out.sort(key=lambda x: -x["score"])
    return out[:k]
