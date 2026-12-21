"""Forgotten Knowledge Discovery.

Runs automatically whenever a document is ingested (each new issue/decision is a
trigger) and on demand through the Radar (describe what you are working on).

A candidate historical memory is scored from independent, explainable signals:

  semantic   cosine similarity of the knowledge units (local embeddings)
  lexical    IDF-weighted share of distinctive terms in common
  entities   shared systems / technologies / people (weighted by type)
  fit        does the candidate *help*? issue -> solution/lesson > decision > issue
  forgotten  age of the record and how rarely it has been accessed
  cross      comes from a different project or team

    relevance = 0.5*semantic + 0.3*lexical + 0.2*entities
    score     = relevance * (0.55 + 0.45*fit) + 0.06*forgotten + 0.04*cross

When the best match is a *similar past issue*, NOVA follows it to the solution
or lesson recorded in that same historical document. Only candidates older
than the trigger and above a threshold are surfaced, each with its evidence.
"""
from __future__ import annotations

import json
import math
import re
from datetime import date

import numpy as np

from .embeddings import from_blob
from .extract import classify_sentence
from .llm import LLMUnavailable
from .retrieval import Scope, eligible_sources
from .text import keywords, split_sentences, stem, today, tokenize

FIT = {
    "issue": {"solution": 1.0, "lesson": 0.9, "issue": 0.75, "decision": 0.5, "fact": 0.4, "event": 0.2, "action": 0.3},
    "decision": {"decision": 1.0, "lesson": 0.85, "issue": 0.6, "solution": 0.6, "fact": 0.5, "event": 0.3, "action": 0.2},
    "lesson": {"lesson": 0.8, "solution": 0.8, "issue": 0.6, "decision": 0.6, "fact": 0.4, "event": 0.2, "action": 0.2},
}
DEFAULT_FIT = {"solution": 0.7, "lesson": 0.7, "decision": 0.6, "issue": 0.5, "fact": 0.4, "event": 0.2, "action": 0.2}
ENTITY_WEIGHT = {"technology": 1.0, "topic": 0.6, "person": 0.4, "team": 0.4, "org": 0.4, "project": 0.25}
KIND = {"solution": "past_solution", "lesson": "lesson", "decision": "past_decision", "issue": "recurring_issue"}
TRIGGER_TYPES = ("issue", "decision")
INGEST_THRESHOLD = 0.54
RADAR_THRESHOLD = 0.34
ANSWER_THRESHOLD = 0.5   # stricter: shown unprompted next to an answer


class _Corpus:
    """Snapshot of memories with the features discovery needs."""

    def __init__(self, nova):
        self.nova = nova
        dim = nova.embedder.dim
        rows = nova.db.all("""SELECT m.id, m.type, m.title, m.statement, m.rationale, m.evidence, m.status, m.mem_date,
                              m.project, m.source_id, m.access_count, m.embedding, m.chunk_id,
                              s.title source_title, s.kind source_kind, s.doc_date, s.created_at, s.superseded_by, s.team
                              FROM memories m JOIN sources s ON s.id=m.source_id""")
        self.rows: dict[int, dict] = {}
        for r in rows:
            r["vec"] = from_blob(r.pop("embedding"), dim)
            r["kw"] = keywords(f"{r['title']} {r['statement']} {r['evidence']}")
            r["date"] = r["mem_date"] or r["doc_date"] or r["created_at"][:10]
            self.rows[r["id"]] = r
        self.ents: dict[int, dict[int, str]] = {}
        self.entity_names: dict[int, str] = {}
        for e in nova.db.all("""SELECT mn.memory_id, e.id, e.name, e.type FROM mentions mn JOIN entities e ON e.id=mn.entity_id
                                WHERE mn.memory_id IS NOT NULL"""):
            self.ents.setdefault(e["memory_id"], {})[e["id"]] = e["type"]
            self.entity_names[e["id"]] = e["name"]
        n = max(1, len(self.rows))
        df: dict[str, int] = {}
        for r in self.rows.values():
            for w in r["kw"]:
                df[w] = df.get(w, 0) + 1
        self.idf = {w: math.log(1 + n / c) for w, c in df.items()}
        self.default_idf = math.log(1 + n)
        neural = not nova.embedder.name.startswith("hashing")
        self.sem_lo, self.sem_hi = (0.55, 0.86) if neural else (0.08, 0.6)

    def sem(self, a, b) -> float:
        if a is None or b is None:
            return 0.0
        c = float(np.dot(a, b))
        return min(1.0, max(0.0, (c - self.sem_lo) / (self.sem_hi - self.sem_lo)))

    def lexical(self, kw_a: set, kw_b: set) -> tuple[float, list[str]]:
        if not kw_a or not kw_b:
            return 0.0, []
        shared = kw_a & kw_b
        weight = lambda w: self.idf.get(w, self.default_idf)
        denom = min(sum(weight(w) for w in kw_a), sum(weight(w) for w in kw_b))
        score = sum(weight(w) for w in shared) / max(1e-6, denom)
        top = sorted(shared, key=lambda w: -weight(w))[:6]
        return min(1.0, score * 1.6), top

    def entity_overlap(self, a: dict[int, str], b: dict[int, str]) -> tuple[float, list[str]]:
        shared = set(a) & set(b)
        s = sum(ENTITY_WEIGHT.get(a[e], 0.5) for e in shared)
        return min(1.0, s / 1.5), [self.entity_names.get(e, "") for e in shared][:5]


def _age_days(d1: str, d2: str) -> int:
    try:
        return (date.fromisoformat(d2[:10]) - date.fromisoformat(d1[:10])).days
    except (ValueError, TypeError):
        return 0


def _age_phrase(days: int) -> str:
    if days >= 365:
        y = round(days / 365, 1)
        return "1 year" if y == 1.0 else f"{y:g} years"
    if days >= 45:
        return f"{round(days / 30)} months"
    if days >= 14:
        return f"{days // 7} weeks"
    return f"{max(days, 0)} days"


REJECT_CUE = r"(?:instead of|rather than|over|reject(?:ed|ing)?|not|against|dropp(?:ed|ing)|ruled out)"


def _reversal(t: dict, c: dict, shared_names: list[str]) -> str:
    """A new decision proposing something an older decision explicitly rejected.
    Returns the rejected entity name, or ''."""
    if t["type"] != "decision" or c["type"] != "decision":
        return ""
    old = f"{c['statement']} {c.get('evidence', '')}"
    new = f"{t['statement']} {t.get('evidence', '')}".lower()
    for name in shared_names:
        if not name or name.lower() not in new:
            continue
        if re.search(REJECT_CUE + r"\W+(?:\w+\W+){0,3}?" + re.escape(name), old, re.I):
            return name
    return ""


def _score(corpus: _Corpus, t: dict, c: dict) -> dict:
    sem = corpus.sem(t["vec"], c["vec"])
    lex, shared_terms = corpus.lexical(t["kw"], c["kw"])
    ent, shared_ents = corpus.entity_overlap(t.get("ents", {}), corpus.ents.get(c["id"], {}))
    fit = FIT.get(t["type"], DEFAULT_FIT).get(c["type"], 0.3)
    age = _age_days(c["date"], t["date"])
    forgotten = 0.7 * min(1.0, max(0, age) / 180) + 0.3 / (1 + c["access_count"])
    cross = 1.0 if (t.get("project") and c["project"] and t["project"].lower() != c["project"].lower()) else 0.0
    relevance = 0.5 * sem + 0.3 * lex + 0.2 * ent
    score = relevance * (0.55 + 0.45 * fit) + 0.06 * forgotten + 0.04 * cross
    reversal = _reversal(t, c, [e for e in shared_ents if e])
    if reversal:
        score += 0.12  # strongest forgotten-knowledge signal: re-proposing a rejected option
    if c["status"] == "superseded" or c["superseded_by"]:
        score *= 0.85
    return {"score": round(score, 4), "reversal": reversal, "semantic": round(sem, 3), "lexical": round(lex, 3), "entities": round(ent, 3),
            "fit": fit, "forgotten": round(forgotten, 3), "cross_project": bool(cross), "age_days": age,
            "shared_terms": shared_terms, "shared_entities": [e for e in shared_ents if e]}


def _find(corpus: _Corpus, trigger: dict, allowed_sources: set[int] | None, exclude_sources: set[int],
          threshold: float, limit: int) -> list[dict]:
    scored = []
    for c in corpus.rows.values():
        if c["source_id"] in exclude_sources or (allowed_sources is not None and c["source_id"] not in allowed_sources):
            continue
        if c["source_id"] == trigger.get("source_id"):
            continue
        # must be historical: strictly older than the trigger
        if _age_days(c["date"], trigger["date"]) <= 0:
            continue
        if c["type"] in ("action", "event"):
            continue
        sig = _score(corpus, trigger, c)
        # require real evidence, not just a high fit prior
        if sig["semantic"] < 0.2 and sig["lexical"] < 0.25:
            continue
        if sig["score"] >= threshold * 0.85:
            scored.append((sig, c))
    scored.sort(key=lambda x: -x[0]["score"])

    results, seen_targets, seen_sources = [], set(), set()
    for sig, c in scored:
        target, via = c, None
        if c["type"] == "issue":
            # follow a similar past issue to the fix recorded alongside it
            fixes = [m for m in corpus.rows.values() if m["source_id"] == c["source_id"] and m["type"] in ("solution", "lesson")]
            if fixes:
                best = max(fixes, key=lambda m: corpus.sem(c["vec"], m["vec"]) + corpus.sem(trigger["vec"], m["vec"]))
                target, via = best, c
                sig = {**sig, "score": round(sig["score"] + 0.05, 4)}
        if sig["score"] < threshold or target["id"] in seen_targets or c["source_id"] in seen_sources:
            continue
        seen_targets.add(target["id"])
        seen_sources.add(c["source_id"])
        kind = KIND.get(target["type"], "related")
        results.append({"target": target, "via": via, "signals": sig, "kind": kind,
                        "explanation": _explain(trigger, target, via, sig)})
        if len(results) >= limit:
            break
    return results


def _explain(t: dict, target: dict, via: dict | None, sig: dict) -> str:
    what = {"issue": "This problem", "decision": "This decision"}.get(t["type"], "This topic")
    where = f"“{target['source_title']}”" + (f" ({target['project']})" if target["project"] else "")
    parts = []
    if via and t["type"] == "decision":
        parts.append(f"Careful — this decision resembles what caused a problem {_age_phrase(sig['age_days'])} ago in {where}: "
                     f"“{via['title']}”. That record documents a {target['type']}.")
    elif via:
        parts.append(f"{what} closely resembles an issue recorded {_age_phrase(sig['age_days'])} ago in {where}: "
                     f"“{via['title']}”. The same record documents a {target['type']}.")
    elif sig.get("reversal"):
        parts.append(f"Careful — this proposes {sig['reversal']}, which was explicitly rejected {_age_phrase(sig['age_days'])} ago "
                     f"in {where}. Check that reasoning before reversing the decision.")
    elif target["type"] == "decision" and t["type"] == "decision":
        parts.append(f"A similar decision was already taken {_age_phrase(sig['age_days'])} ago in {where} — check its reasoning before re-deciding.")
    elif target["type"] == "issue":
        parts.append(f"This looks like a recurring problem: it was seen {_age_phrase(sig['age_days'])} ago in {where}.")
    else:
        parts.append(f"A {target['type']} recorded {_age_phrase(sig['age_days'])} ago in {where} addresses the same situation.")
    shared = sig["shared_entities"] or []
    terms = [w for w in sig["shared_terms"] if w.lower() not in {s.lower() for s in shared}][:4]
    if shared:
        parts.append("Shared systems/people: " + ", ".join(shared) + ".")
    if terms:
        parts.append("Common distinctive terms: " + ", ".join(terms) + ".")
    if sig["cross_project"]:
        parts.append("It comes from a different project, so the team may not know about it.")
    if target["access_count"] == 0:
        parts.append("Nobody has looked at this record in NOVA yet.")
    return " ".join(parts)


def _trigger_from_memory(corpus: _Corpus, m: dict, src: dict) -> dict:
    return {**m, "ents": corpus.ents.get(m["id"], {}), "project": src.get("project", m["project"]),
            "date": m["date"] or today()}


def _store(nova, trigger_kind: str, trigger_mem: int | None, trigger_text: str, found: list[dict]) -> list[int]:
    ids = []
    with nova.db.tx() as c:
        for f in found:
            exists = c.execute("""SELECT id FROM discoveries WHERE target_memory=? AND
                                  ((trigger_memory IS NOT NULL AND trigger_memory=?) OR (trigger_memory IS NULL AND trigger_text=?))""",
                               (f["target"]["id"], trigger_mem, trigger_text)).fetchone()
            if exists:
                ids.append(exists[0])
                continue
            sig = dict(f["signals"])
            if f["via"]:
                sig["via_issue"] = {"id": f["via"]["id"], "title": f["via"]["title"], "evidence": f["via"]["evidence"]}
            ids.append(c.insert("""INSERT INTO discoveries(trigger_kind, trigger_memory, trigger_text, target_memory, kind, score,
                                    signals, explanation) VALUES (?,?,?,?,?,?,?,?)""",
                                 (trigger_kind, trigger_mem, trigger_text, f["target"]["id"], f["kind"], f["signals"]["score"],
                                  json.dumps(sig), f["explanation"])))
    return ids


def discover_for_source(nova, source_id: int, per_trigger: int = 2, max_total: int = 6) -> list[int]:
    corpus = _Corpus(nova)
    src = nova.db.one("SELECT * FROM sources WHERE id=?", (source_id,))
    if not src:
        return []
    # versions of the same document are evolution, not forgotten knowledge
    same_series = {r["id"] for r in nova.db.all("SELECT id FROM sources WHERE series_key=? AND series_key!=''", (src["series_key"],))}
    triggers = [m for m in corpus.rows.values() if m["source_id"] == source_id and m["type"] in TRIGGER_TYPES]
    # pairs already explained by a conflict / supersedes link are not "forgotten" knowledge
    linked = {(r["from_memory"], r["to_memory"]) for r in nova.db.all("SELECT from_memory, to_memory FROM links")}
    found_all: list[tuple[dict, dict]] = []
    for m in triggers:
        t = _trigger_from_memory(corpus, m, src)
        for f in _find(corpus, t, None, same_series, INGEST_THRESHOLD, per_trigger):
            if (m["id"], f["target"]["id"]) in linked or (f["target"]["id"], m["id"]) in linked:
                continue
            found_all.append((m, f))
    found_all.sort(key=lambda x: -x[1]["signals"]["score"])
    best_per_target: dict[int, tuple] = {}
    for m, f in found_all:
        best_per_target.setdefault(f["target"]["id"], (m, f))
    ids = []
    for m, f in list(best_per_target.values())[:max_total]:
        ids += _store(nova, "ingest", m["id"], "", [f])
    return ids


def radar(nova, text: str, scope: Scope, persist: bool = True, exclude_sources: set[int] | None = None,
          limit: int = 5, project: str = "", threshold: float = RADAR_THRESHOLD) -> list[dict]:
    """Proactive lookup for a free-text description of current work."""
    text = text.strip()
    if not text:
        return []
    corpus = _Corpus(nova)
    types = [classify_sentence(s) for s in split_sentences(text)]
    ttype = "decision" if types.count("decision") > types.count("issue") else "issue"
    lower = text.lower()
    ents = {e["id"]: e["type"] for e in nova.db.all("SELECT id, norm, type FROM entities")
            if len(e["norm"]) > 2 and re.search(r"(?<![a-z0-9])" + re.escape(e["norm"]) + r"(?![a-z0-9])", lower)}
    trigger = {"id": None, "type": ttype, "vec": nova.embed([text])[0], "kw": keywords(text), "ents": ents,
               "project": project, "date": scope.as_of or today(), "source_id": None}
    allowed = set(eligible_sources(nova, Scope(persona=scope.persona, include_history=True)))
    excl = set(exclude_sources or set())
    if project:
        excl |= {r["id"] for r in nova.db.all("SELECT id FROM sources WHERE lower(project)=lower(?)", (project,))}
    found = _find(corpus, trigger, allowed, excl, threshold, limit)
    ids = _store(nova, "radar", None, text[:500], found) if persist else [None] * len(found)
    return [_public(f, i) for f, i in zip(found, ids)]


def _public(f: dict, did: int | None) -> dict:
    t = f["target"]
    out = {"id": did, "kind": f["kind"], "score": f["signals"]["score"], "signals": f["signals"],
           "explanation": f["explanation"],
           "target": {k: t[k] for k in ("id", "type", "title", "statement", "rationale", "evidence", "project", "source_id",
                                        "source_title", "date", "access_count")}}
    if f["via"]:
        out["via_issue"] = {"id": f["via"]["id"], "title": f["via"]["title"], "evidence": f["via"]["evidence"]}
    return out


def list_discoveries(nova, status: str = "", persona: str = "executive", limit: int = 50) -> list[dict]:
    visible = nova.visible_sources(persona)
    where = "WHERE d.status=?" if status else "WHERE d.status!='dismissed'"
    rows = nova.db.all(f"""SELECT d.*, t.type t_type, t.title t_title, t.statement t_statement, t.evidence t_evidence,
                           t.rationale t_rationale, t.project t_project, t.source_id t_source_id, t.mem_date t_date,
                           ts.title t_source_title, ts.doc_date t_doc_date,
                           g.type g_type, g.title g_title, g.statement g_statement, g.evidence g_evidence, g.source_id g_source_id,
                           g.project g_project, gs.title g_source_title, gs.created_at g_created
                           FROM discoveries d JOIN memories t ON t.id=d.target_memory JOIN sources ts ON ts.id=t.source_id
                           LEFT JOIN memories g ON g.id=d.trigger_memory LEFT JOIN sources gs ON gs.id=g.source_id
                           {where} ORDER BY d.created_at DESC, d.score DESC LIMIT ?""", ([status] if status else []) + [limit])
    out = []
    for r in rows:
        if r["t_source_id"] not in visible or (r["g_source_id"] and r["g_source_id"] not in visible):
            continue
        r["signals"] = json.loads(r["signals"])
        r["ai_explanation"] = json.loads(r["ai_explanation"]) if r["ai_explanation"] else None
        out.append(r)
    return out


EXPLAIN_SYSTEM = """You connect current work to a historical organizational record. Use ONLY the two texts given.
Return JSON: {"why_relevant": "1-2 sentences", "how_to_apply": "1-2 concrete sentences", "caveats": "1 sentence on what may differ or be outdated"}"""


def ai_explain(nova, discovery_id: int) -> dict:
    d = nova.db.one("SELECT * FROM discoveries WHERE id=?", (discovery_id,))
    if not d:
        raise KeyError("discovery not found")
    if d["ai_explanation"]:
        return json.loads(d["ai_explanation"])
    target = nova.db.one("""SELECT m.*, s.title source_title, s.doc_date FROM memories m JOIN sources s ON s.id=m.source_id
                            WHERE m.id=?""", (d["target_memory"],))
    if d["trigger_memory"]:
        trig = nova.db.one("SELECT statement, evidence, project FROM memories WHERE id=?", (d["trigger_memory"],))
        current = f"{trig['statement']} (evidence: “{trig['evidence']}”; project {trig['project'] or '-'})"
    else:
        current = d["trigger_text"]
    sig = json.loads(d["signals"])
    hist = f"{target['type'].upper()} from “{target['source_title']}” ({target['doc_date'] or 'undated'}): {target['statement']} " \
           f"Rationale: {target['rationale'] or '-'} Evidence: “{target['evidence']}”"
    if sig.get("via_issue"):
        hist += f" | Same record describes issue: “{sig['via_issue']['evidence']}”"
    res = nova.llm.complete([{"role": "system", "content": EXPLAIN_SYSTEM},
                             {"role": "user", "content": f"CURRENT WORK:\n{current}\n\nHISTORICAL RECORD:\n{hist}"}],
                            purpose="discovery_explain", max_tokens=260, json_mode=True)
    data = {k: str((res.data or {}).get(k, ""))[:500] for k in ("why_relevant", "how_to_apply", "caveats")}
    with nova.db.tx() as c:
        c.execute("UPDATE discoveries SET ai_explanation=? WHERE id=?", (json.dumps(data), discovery_id))
    return data


def feedback(nova, discovery_id: int, status: str) -> bool:
    if status not in ("new", "useful", "dismissed"):
        raise ValueError("invalid status")
    with nova.db.tx() as c:
        n = c.execute("UPDATE discoveries SET status=? WHERE id=?", (status, discovery_id)).rowcount
        if status == "useful":
            c.execute("UPDATE memories SET access_count=access_count+1, last_accessed=? WHERE id=(SELECT target_memory FROM discoveries WHERE id=?)",
                      (nova.db.now(), discovery_id))
    return n > 0


def recurring_issues(nova, min_sources: int = 2) -> list[dict]:
    corpus = _Corpus(nova)
    issues = [m for m in corpus.rows.values() if m["type"] == "issue" and m["vec"] is not None]
    parent = {m["id"]: m["id"] for m in issues}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for i, a in enumerate(issues):
        for b in issues[i + 1:]:
            if a["source_id"] == b["source_id"]:
                continue
            sem = corpus.sem(a["vec"], b["vec"])
            lex, _ = corpus.lexical(a["kw"], b["kw"])
            if 0.6 * sem + 0.4 * lex >= 0.55:
                parent[find(a["id"])] = find(b["id"])
    groups: dict[int, list] = {}
    for m in issues:
        groups.setdefault(find(m["id"]), []).append(m)
    out = []
    for g in groups.values():
        srcs = {m["source_id"] for m in g}
        if len(srcs) < min_sources:
            continue
        g.sort(key=lambda m: m["date"])
        common = set.intersection(*[m["kw"] for m in g]) if g else set()
        out.append({"occurrences": len(srcs), "first_seen": g[0]["date"], "last_seen": g[-1]["date"],
                    "projects": sorted({m["project"] for m in g if m["project"]}),
                    "theme": ", ".join(_surface(sorted(common, key=lambda w: -corpus.idf.get(w, 0))[:5], g)),
                    "items": [{"id": m["id"], "title": m["title"], "statement": m["statement"], "source_id": m["source_id"],
                               "source_title": m["source_title"], "date": m["date"], "project": m["project"]} for m in g]})
    out.sort(key=lambda x: -x["occurrences"])
    return out


def _surface(stems: list[str], mems: list[dict]) -> list[str]:
    """Stems ('notific') back to the word people actually wrote ('notifications')."""
    words: dict[str, str] = {}
    for m in mems:
        for w in tokenize(m["statement"]):
            words.setdefault(stem(w), w)
    return [words.get(x, x) for x in stems]


def dormant_knowledge(nova, min_age_days: int = 90, limit: int = 12) -> list[dict]:
    from datetime import date, timedelta
    cutoff = (date.today() - timedelta(days=min_age_days)).isoformat()
    rows = nova.db.all("""SELECT m.id, m.type, m.title, m.statement, m.project, m.mem_date, m.source_id, s.title source_title,
                          s.doc_date FROM memories m JOIN sources s ON s.id=m.source_id
                          WHERE m.access_count=0 AND m.status='current' AND m.type IN ('decision','solution','lesson')
                          AND COALESCE(NULLIF(m.mem_date,''), s.doc_date, '') != ''
                          AND COALESCE(NULLIF(m.mem_date,''), s.doc_date) <= ?
                          ORDER BY COALESCE(NULLIF(m.mem_date,''), s.doc_date) ASC LIMIT ?""", (cutoff, limit))
    return rows
