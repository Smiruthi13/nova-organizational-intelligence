"""Conflict & staleness detection between knowledge units of different documents.

Cheap, explainable rules run at ingest time; the LLM is only used on demand to
verify a flagged pair (one small call, cached).

Rules (applied to pairs that are about the same subject — high semantic or
lexical overlap plus a shared entity or many shared terms):
  value     the same quantity is stated with different numbers
  polarity  one statement negates / retracts what the other asserts
  choice    two decisions pick different technologies for the same purpose
"""
from __future__ import annotations

import json
import re

import numpy as np

from .embeddings import from_blob
from .llm import LLMUnavailable
from .text import keywords

NEG = re.compile(r"\b(not|no longer|never|don't|do not|stop(ped)?|deprecat\w*|reject\w*|abandon\w*|ban(ned)?|instead of|removed?|drop(ped)?|cancel\w*|disallow\w*|prohibit\w*)\b", re.I)
NUM = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(%|percent|ms|s\b|sec\w*|min\w*|hours?|days?|weeks?|months?|gb|mb|tb|k\b|rps|req\w*|users?|connections?|replicas?|nodes?|instances?|x\b|usd|\$|eur)?", re.I)
CHOICE = re.compile(r"\b(?:use|using|adopt\w*|switch\w* to|mov\w* to|migrat\w* to|chose|choose|selected|going with|standardi[sz]e on|standardi[sz]ed on)\s+([A-Z][\w.+#-]*(?:\s[A-Z][\w.+#-]*)?)")
SUBJECT_TYPES = ("decision", "fact", "solution", "lesson", "event")


def _numbers(text: str) -> list[tuple[float, str, set]]:
    out = []
    for m in NUM.finditer(text):
        try:
            val = float(m.group(1))
        except ValueError:
            continue
        if 1900 <= val <= 2100 and not m.group(2):  # likely a year
            continue
        window = text[max(0, m.start() - 50): m.end() + 30]
        out.append((val, (m.group(2) or "").lower(), keywords(window)))
    return out


def compare(a: dict, b: dict) -> dict | None:
    ta, tb = a["statement"] + " " + a["evidence"], b["statement"] + " " + b["evidence"]
    # value conflict: same unit and overlapping context words, different value
    for va, ua, ka in _numbers(ta):
        for vb, ub, kb in _numbers(tb):
            if va == vb or not ua or ua.rstrip("s") != ub.rstrip("s"):
                continue
            ctx = (ka & kb) - {str(int(va)), str(int(vb))}
            if len(ctx) >= 2:
                return {"rule": "value", "reason": f"Different values for the same quantity: {_fmt(va)}{ua and ' ' + ua} vs {_fmt(vb)}{ub and ' ' + ub}",
                        "context": sorted(ctx)[:5]}
    # polarity conflict: only between assertions of the same nature (two decisions,
    # two facts/policies) — a problem and its fix naturally differ in polarity
    na, nb = bool(NEG.search(ta)), bool(NEG.search(tb))
    if na != nb and a["type"] == b["type"] and a["type"] in ("decision", "fact"):
        shared = keywords(ta) & keywords(tb)
        if len(shared) >= 5:
            return {"rule": "polarity", "reason": "One statement retracts or negates what the other asserts",
                    "context": sorted(shared)[:5]}
    # choice conflict between decisions
    if a["type"] == "decision" and b["type"] == "decision":
        ca = {m.group(1).lower() for m in CHOICE.finditer(ta)}
        cb = {m.group(1).lower() for m in CHOICE.finditer(tb)}
        if ca and cb and not (ca & cb):
            return {"rule": "choice", "reason": f"Decisions choose different options: {', '.join(sorted(ca))} vs {', '.join(sorted(cb))}",
                    "context": []}
    return None


def _fmt(v: float) -> str:
    return str(int(v)) if v == int(v) else str(v)


def detect_for_source(nova, source_id: int) -> list[int]:
    dim = nova.embedder.dim
    src = nova.db.one("SELECT series_key FROM sources WHERE id=?", (source_id,))
    if not src:
        return []
    new = nova.db.all("SELECT * FROM memories WHERE source_id=?", (source_id,))
    others = nova.db.all("""SELECT m.*, s.doc_date, s.series_key FROM memories m JOIN sources s ON s.id=m.source_id
                            WHERE m.source_id!=? AND m.status='current' AND s.superseded_by IS NULL""", (source_id,))
    neural = not nova.embedder.name.startswith("hashing")
    sem_min = 0.72 if neural else 0.3
    ents = {}
    for r in nova.db.all("SELECT memory_id, entity_id FROM mentions WHERE memory_id IS NOT NULL"):
        ents.setdefault(r["memory_id"], set()).add(r["entity_id"])
    found = []
    with nova.db.tx() as c:
        for n in new:
            if n["type"] not in SUBJECT_TYPES:
                continue
            nv = from_blob(n["embedding"], dim)
            for o in others:
                if o["type"] not in SUBJECT_TYPES or (src["series_key"] and o["series_key"] == src["series_key"]):
                    continue
                ov = from_blob(o["embedding"], dim)
                sem = float(np.dot(nv, ov)) if nv is not None and ov is not None else 0.0
                shared_kw = keywords(n["statement"]) & keywords(o["statement"])
                shared_ent = ents.get(n["id"], set()) & ents.get(o["id"], set())
                if sem < sem_min or not (shared_ent or len(shared_kw) >= 4):
                    continue
                res = compare(n, o)
                if not res:
                    continue
                newer = n["id"] if (n["mem_date"] or "9") >= (o["mem_date"] or o["doc_date"] or "") else o["id"]
                res.update({"similarity": round(sem, 3), "newer_memory": newer})
                lid = c.insert("""INSERT INTO links(from_memory, to_memory, relation, score, detail)
                                  VALUES (?,?,?,?,?) ON CONFLICT DO NOTHING""", (n["id"], o["id"], "contradicts", sem, json.dumps(res)))
                if lid:
                    found.append(lid)
    return found


def list_conflicts(nova, status: str = "", persona: str = "executive") -> list[dict]:
    visible = nova.visible_sources(persona)
    where = "AND l.status=?" if status else "AND l.status!='dismissed'"
    rows = nova.db.all(f"""SELECT l.id, l.score, l.detail, l.status, l.created_at,
                           a.id a_id, a.type a_type, a.title a_title, a.statement a_statement, a.evidence a_evidence, a.mem_date a_date,
                           a.source_id a_source_id, sa.title a_source_title, sa.project a_project,
                           b.id b_id, b.type b_type, b.title b_title, b.statement b_statement, b.evidence b_evidence, b.mem_date b_date,
                           b.source_id b_source_id, sb.title b_source_title, sb.project b_project
                           FROM links l JOIN memories a ON a.id=l.from_memory JOIN memories b ON b.id=l.to_memory
                           JOIN sources sa ON sa.id=a.source_id JOIN sources sb ON sb.id=b.source_id
                           WHERE l.relation='contradicts' {where} ORDER BY l.created_at DESC""", [status] if status else [])
    out = []
    for r in rows:
        if r["a_source_id"] not in visible or r["b_source_id"] not in visible:
            continue
        r["detail"] = json.loads(r["detail"] or "{}")
        out.append(r)
    return out


VERIFY_SYSTEM = """Two statements come from different organizational documents. Decide if they genuinely conflict.
Return JSON: {"verdict": "conflict|outdated|compatible", "explanation": "1-2 sentences", "which_is_current": "A|B|unknown"}"""


def verify(nova, link_id: int) -> dict:
    r = nova.db.one("""SELECT l.detail, a.statement sa, a.evidence ea, a.mem_date da, b.statement sb, b.evidence eb, b.mem_date db
                       FROM links l JOIN memories a ON a.id=l.from_memory JOIN memories b ON b.id=l.to_memory WHERE l.id=?""", (link_id,))
    if not r:
        raise KeyError("conflict not found")
    detail = json.loads(r["detail"] or "{}")
    if detail.get("ai"):
        return detail["ai"]
    res = nova.llm.complete([{"role": "system", "content": VERIFY_SYSTEM},
                             {"role": "user", "content": f"A ({r['da'] or 'undated'}): {r['sa']} — “{r['ea']}”\n"
                                                         f"B ({r['db'] or 'undated'}): {r['sb']} — “{r['eb']}”"}],
                            purpose="conflict_verify", max_tokens=200, json_mode=True)
    ai = {k: str((res.data or {}).get(k, ""))[:400] for k in ("verdict", "explanation", "which_is_current")}
    detail["ai"] = ai
    with nova.db.tx() as c:
        c.execute("UPDATE links SET detail=? WHERE id=?", (json.dumps(detail), link_id))
        if ai["verdict"] == "compatible":
            c.execute("UPDATE links SET status='dismissed' WHERE id=?", (link_id,))
    return ai


def resolve(nova, link_id: int, status: str) -> bool:
    if status not in ("open", "confirmed", "dismissed"):
        raise ValueError("invalid status")
    with nova.db.tx() as c:
        return c.execute("UPDATE links SET status=? WHERE id=? AND relation='contradicts'", (status, link_id)).rowcount > 0


__all__ = ["detect_for_source", "list_conflicts", "verify", "resolve", "compare", "LLMUnavailable"]
