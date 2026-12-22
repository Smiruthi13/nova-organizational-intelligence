"""Decision intelligence, timeline, knowledge graph and analytics."""
from __future__ import annotations

import json
import logging
from collections import Counter

from . import discovery

log = logging.getLogger("nova.insights")


def decisions(nova, persona: str = "executive", project: str = "", include_superseded: bool = True) -> list[dict]:
    visible = nova.visible_sources(persona)
    rows = nova.db.all("""SELECT m.id, m.title, m.statement, m.rationale, m.evidence, m.status, m.mem_date, m.project, m.source_id,
                          m.superseded_by, m.confidence, s.title source_title, s.kind source_kind, s.doc_date, s.authors
                          FROM memories m JOIN sources s ON s.id=m.source_id WHERE m.type='decision'
                          ORDER BY COALESCE(NULLIF(m.mem_date,''), s.doc_date) DESC""")
    links = nova.db.all("""SELECT from_memory, to_memory, relation, status, detail FROM links WHERE status!='dismissed'""")
    by_mem: dict[int, list] = {}
    for l in links:
        by_mem.setdefault(l["from_memory"], []).append({"other": l["to_memory"], "relation": l["relation"], "direction": "out"})
        by_mem.setdefault(l["to_memory"], []).append({"other": l["from_memory"], "relation": l["relation"], "direction": "in"})
    out = []
    for r in rows:
        if r["source_id"] not in visible or (project and r["project"].lower() != project.lower()):
            continue
        if not include_superseded and r["status"] != "current":
            continue
        r["date"] = r["mem_date"] or r["doc_date"]
        r["links"] = by_mem.get(r["id"], [])
        out.append(r)
    return out


def timeline(nova, persona: str = "executive", project: str = "") -> list[dict]:
    visible = nova.visible_sources(persona)
    rows = nova.db.all("""SELECT m.id, m.type, m.title, m.status, m.project, m.source_id, s.title source_title,
                          COALESCE(NULLIF(m.mem_date,''), s.doc_date, substr(s.created_at,1,10)) d
                          FROM memories m JOIN sources s ON s.id=m.source_id
                          WHERE m.type IN ('decision','issue','solution','lesson','event') ORDER BY d""")
    return [r for r in rows if r["source_id"] in visible and (not project or r["project"].lower() == project.lower())]


def graph(nova, persona: str = "executive", max_nodes: int = 70) -> dict:
    visible = nova.visible_sources(persona)
    ments = nova.db.all("""SELECT m.entity_id, m.source_id, e.name, e.type FROM mentions m JOIN entities e ON e.id=m.entity_id
                           WHERE m.memory_id IS NULL""")
    ments = [m for m in ments if m["source_id"] in visible]
    freq = Counter(m["entity_id"] for m in ments)
    keep = {eid for eid, _ in freq.most_common(max_nodes)}
    info = {m["entity_id"]: (m["name"], m["type"]) for m in ments}
    by_source: dict[int, set] = {}
    for m in ments:
        if m["entity_id"] in keep:
            by_source.setdefault(m["source_id"], set()).add(m["entity_id"])
    edges: Counter = Counter()
    for ents in by_source.values():
        ents = sorted(ents)
        for i, a in enumerate(ents):
            for b in ents[i + 1:]:
                edges[(a, b)] += 1
    nodes = [{"id": eid, "name": info[eid][0], "type": info[eid][1], "weight": freq[eid]} for eid in keep]
    e_out = [{"source": a, "target": b, "weight": w} for (a, b), w in edges.items() if w >= 1]
    # keep the graph readable: strongest edges first
    e_out.sort(key=lambda e: -e["weight"])
    return {"nodes": nodes, "edges": e_out[:400]}


def entity_detail(nova, eid: int, persona: str = "executive") -> dict | None:
    e = nova.db.one("SELECT * FROM entities WHERE id=?", (eid,))
    if not e:
        return None
    visible = nova.visible_sources(persona)
    e["sources"] = [s for s in nova.db.all("""SELECT s.id, s.title, s.kind, s.project, s.doc_date, SUM(m.count) n FROM mentions m
                                              JOIN sources s ON s.id=m.source_id WHERE m.entity_id=? AND m.memory_id IS NULL
                                              GROUP BY s.id ORDER BY s.doc_date DESC""", (eid,)) if s["id"] in visible]
    e["memories"] = [m for m in nova.db.all("""SELECT DISTINCT me.id, me.type, me.title, me.statement, me.source_id, me.mem_date
                                               FROM mentions m JOIN memories me ON me.id=m.memory_id WHERE m.entity_id=?
                                               ORDER BY me.mem_date DESC LIMIT 30""", (eid,)) if m["source_id"] in visible]
    related = Counter()
    sids = [s["id"] for s in e["sources"]]
    if sids:
        for r in nova.db.all(f"""SELECT e.id, e.name, e.type FROM mentions m JOIN entities e ON e.id=m.entity_id
                                 WHERE m.memory_id IS NULL AND m.source_id IN ({','.join('?' * len(sids))}) AND e.id!=?""", sids + [eid]):
            related[(r["id"], r["name"], r["type"])] += 1
    e["related"] = [{"id": k[0], "name": k[1], "type": k[2], "shared_sources": v} for k, v in related.most_common(12)]
    return e


def analytics(nova, persona: str = "executive") -> dict:
    db = nova.db
    visible = nova.visible_sources(persona)
    sources = [s for s in db.all("SELECT id, kind, project, doc_date, superseded_by, extraction FROM sources") if s["id"] in visible]
    mems = [m for m in db.all("""SELECT m.type, m.status, m.source_id, m.access_count,
                                 COALESCE(NULLIF(m.mem_date,''), s.doc_date, substr(s.created_at,1,10)) d
                                 FROM memories m JOIN sources s ON s.id=m.source_id""") if m["source_id"] in visible]
    by_month: dict[str, Counter] = {}
    for m in mems:
        if m["d"]:
            by_month.setdefault(m["d"][:7], Counter())[m["type"]] += 1
    q = db.one("""SELECT COUNT(*) n, COALESCE(AVG(answered),0) answered, COALESCE(AVG(NULLIF(grounding,0)),0) grounding,
                  COALESCE(AVG(latency_ms),0) latency FROM query_log""") or {}
    gaps = db.all("""SELECT query, created_at FROM query_log WHERE answered=0 ORDER BY id DESC LIMIT 10""")
    disc = db.one("""SELECT COUNT(*) AS n, SUM(CASE WHEN status='useful' THEN 1 ELSE 0 END) AS useful,
                  SUM(CASE WHEN status='dismissed' THEN 1 ELSE 0 END) AS dismissed FROM discoveries""") or {}
    usage = db.all("""SELECT purpose, COUNT(*) AS calls, SUM(prompt_tokens) AS pt, SUM(completion_tokens) AS ct,
                      SUM(cost) AS cost, SUM(cached) AS cached FROM llm_usage GROUP BY purpose ORDER BY SUM(cost) DESC""")
    usage_daily = db.all("""SELECT substr(created_at,1,10) AS day, SUM(cost) AS cost, COUNT(*) AS calls FROM llm_usage
                            GROUP BY substr(created_at,1,10) ORDER BY 1""")
    conflicts = db.scalar("SELECT COUNT(*) FROM links WHERE relation='contradicts' AND status!='dismissed'")
    top_ents = db.all("""SELECT e.id, e.name, e.type, COUNT(DISTINCT m.source_id) n FROM mentions m JOIN entities e ON e.id=m.entity_id
                         WHERE m.memory_id IS NULL GROUP BY e.id ORDER BY n DESC LIMIT 12""")
    accessed = sum(1 for m in mems if m["access_count"] > 0)
    reviewed = (disc.get("useful") or 0) + (disc.get("dismissed") or 0)
    return {
        "totals": {"sources": len(sources), "memories": len(mems),
                   "versions_superseded": sum(1 for s in sources if s["superseded_by"]),
                   "entities": db.scalar("SELECT COUNT(*) FROM entities"), "conflicts_open": conflicts,
                   "discoveries": disc.get("n") or 0, "questions": q.get("n") or 0},
        "by_kind": Counter(s["kind"] for s in sources),
        "by_project": Counter(s["project"] or "(none)" for s in sources),
        "by_type": Counter(m["type"] for m in mems),
        "by_month": {k: dict(v) for k, v in sorted(by_month.items())},
        "coverage": {"memories_ever_used": accessed, "share_used": round(accessed / max(1, len(mems)), 3),
                     "llm_extracted_sources": sum(1 for s in sources if s["extraction"] == "llm")},
        "questions": {"answer_rate": round(q.get("answered") or 0, 3), "avg_grounding": round(q.get("grounding") or 0, 3),
                      "avg_latency_ms": int(q.get("latency") or 0), "knowledge_gaps": gaps},
        "discovery": {"total": disc.get("n") or 0, "useful": disc.get("useful") or 0, "dismissed": disc.get("dismissed") or 0,
                      "precision_feedback": round((disc.get("useful") or 0) / reviewed, 3) if reviewed else None},
        "llm": {"status": nova.llm.status(), "by_purpose": usage, "daily": usage_daily},
        "top_entities": top_ents,
        "recurring_issues": discovery.recurring_issues(nova)[:6],
        "dormant": discovery.dormant_knowledge(nova),
    }


BRIEF_SYSTEM = """Write a concise project memory brief from the numbered knowledge units only.
Return JSON: {"overview": "2-3 sentences", "key_decisions": ["... [M#]"], "open_risks": ["... [M#]"], "lessons": ["... [M#]"]}
Each bullet must cite unit ids like [M3]. Max 4 bullets per list. No facts beyond the units."""


def project_brief(nova, project: str, persona: str = "executive", use_llm: bool = True) -> dict:
    visible = nova.visible_sources(persona)
    rows = [r for r in nova.db.all("""SELECT m.id, m.type, m.title, m.statement, m.rationale, m.status, m.source_id, s.title source_title,
                                     COALESCE(NULLIF(m.mem_date,''), s.doc_date) d FROM memories m JOIN sources s ON s.id=m.source_id
                                     WHERE lower(m.project)=lower(?) AND m.status='current' ORDER BY d""", (project,))
            if r["source_id"] in visible]
    structured = {t: [r for r in rows if r["type"] == t] for t in ("decision", "issue", "solution", "lesson")}
    out = {"project": project, "units": len(rows), "structured": structured, "ai": None}
    if use_llm and rows and nova.llm.available():
        lines = [f"[M{r['id']}] {r['type']} ({r['d'] or '?'}): {r['statement']}" + (f" Because: {r['rationale']}" if r["rationale"] else "")
                 for r in rows if r["type"] in ("decision", "issue", "solution", "lesson")][:40]
        try:
            res = nova.llm.complete([{"role": "system", "content": BRIEF_SYSTEM}, {"role": "user", "content": "\n".join(lines)}],
                                    purpose="project_brief", max_tokens=600, json_mode=True)
            out["ai"] = res.data
        except Exception as e:  # noqa: BLE001 - brief is optional
            log.warning("AI brief unavailable: %s", str(e)[:200])
            out["ai_error"] = "AI summary is temporarily unavailable."
    return out


def projects(nova, persona: str = "executive") -> list[dict]:
    visible = nova.visible_sources(persona)
    groups: dict[str, dict] = {}
    for r in nova.db.all("SELECT id, project, doc_date FROM sources WHERE project!='' AND project IS NOT NULL"):
        if r["id"] not in visible:
            continue
        g = groups.setdefault(r["project"], {"project": r["project"], "n": 0, "first": r["doc_date"], "last": r["doc_date"]})
        g["n"] += 1
        if r["doc_date"]:
            g["first"] = min(filter(None, [g["first"], r["doc_date"]]))
            g["last"] = max(filter(None, [g["last"], r["doc_date"]]))
    return sorted(groups.values(), key=lambda g: g["last"] or "", reverse=True)


def dumps(o) -> str:
    return json.dumps(o, default=str)
