"""Reproducible evaluation on a golden set (sample_data/eval.json).

Offline metrics (free): retrieval hit@1 / hit@5 / MRR, abstention on
unanswerable questions, discovery hit@3, conflict and evolution detection.
Optional AI metrics (spends credits, cached): keyword coverage, citation
verification rate, grounding score, expected-source citation rate.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from . import answer, discovery
from .retrieval import Scope, search_chunks


def _match(title: str, expected: str) -> bool:
    return any(e.lower() in title.lower() for e in expected.split("|"))


def run(nova, golden_path: Path, with_llm: bool = False) -> dict:
    t0 = time.perf_counter()
    gold = json.loads(Path(golden_path).read_text(encoding="utf-8"))
    scope = Scope()
    rows, hit1, hit5, rr = [], 0, 0, 0.0
    for item in gold["questions"]:
        res = search_chunks(nova, item["q"], scope, k=5)
        titles = [r["title"] for r in res]
        rank = next((i + 1 for i, t in enumerate(titles) if any(_match(t, e) for e in item["expected_sources"])), None)
        hit1 += rank == 1
        hit5 += rank is not None
        rr += 1 / rank if rank else 0
        rows.append({"q": item["q"], "rank": rank, "top": titles[:3]})
    n = max(1, len(gold["questions"]))

    abst = []
    for q in gold.get("unanswerable", []):
        relevant, top = answer.gate(nova, search_chunks(nova, q, scope, k=6))
        abst.append({"q": q, "abstained": not relevant, "top_cos": round(top, 3)})

    disc_rows = []
    for d in gold.get("discovery", []):
        if "trigger_source" in d:
            found = nova.db.all("""SELECT ts.title FROM discoveries x JOIN memories g ON g.id=x.trigger_memory
                                   JOIN sources gs ON gs.id=g.source_id JOIN memories t ON t.id=x.target_memory
                                   JOIN sources ts ON ts.id=t.source_id WHERE lower(gs.title) LIKE ? ORDER BY x.score DESC""",
                                (f"%{d['trigger_source'].lower()}%",))
            titles = [f["title"] for f in found][:3]
            label = d["trigger_source"]
        else:
            res = discovery.radar(nova, d["radar"], scope, persist=False, limit=3)
            titles = [r["target"]["source_title"] for r in res]
            label = "radar: " + d["radar"][:60]
        disc_rows.append({"trigger": label, "hit": any(_match(t, d["expected_target_source"]) for t in titles), "found": titles})

    conf_rows = []
    for c in gold.get("conflicts", []):
        a, b = c["between"]
        found = nova.db.scalar("""SELECT COUNT(*) FROM links l JOIN memories x ON x.id=l.from_memory JOIN memories y ON y.id=l.to_memory
                                  JOIN sources sx ON sx.id=x.source_id JOIN sources sy ON sy.id=y.source_id
                                  WHERE l.relation='contradicts' AND ((lower(sx.title) LIKE ? AND lower(sy.title) LIKE ?)
                                  OR (lower(sx.title) LIKE ? AND lower(sy.title) LIKE ?))""",
                               (f"%{a.lower()}%", f"%{b.lower()}%", f"%{b.lower()}%", f"%{a.lower()}%"))
        conf_rows.append({"between": c["between"], "detected": bool(found)})
    evo_rows = []
    for e in gold.get("evolution", []):
        v = nova.db.scalar("SELECT MAX(version) FROM sources WHERE lower(title) LIKE ?", (f"%{e['series'].lower()}%",)) or 0
        evo_rows.append({"series": e["series"], "versions": v, "ok": v >= e["versions"]})

    report = {
        "retrieval": {"questions": len(gold["questions"]), "hit@1": round(hit1 / n, 3), "hit@5": round(hit5 / n, 3),
                      "mrr": round(rr / n, 3), "rows": rows},
        "abstention": {"rate": round(sum(a["abstained"] for a in abst) / max(1, len(abst)), 3), "rows": abst},
        "discovery": {"hit@3": round(sum(d["hit"] for d in disc_rows) / max(1, len(disc_rows)), 3), "rows": disc_rows},
        "conflicts": {"recall": round(sum(c["detected"] for c in conf_rows) / max(1, len(conf_rows)), 3), "rows": conf_rows},
        "evolution": {"ok": all(e["ok"] for e in evo_rows), "rows": evo_rows},
        "embedder": nova.embedder.name,
    }
    if with_llm and nova.llm.available():
        ai_rows = []
        spent_before = nova.llm.spent()
        for item in gold["questions"]:
            r = answer.ask(nova, item["q"], scope, mode="auto", persist=False)
            text = r["answer"].lower()
            kw = sum(1 for k in item["expect_keywords"] if k.lower() in text) / max(1, len(item["expect_keywords"]))
            cited = [s["title"] for s in r.get("sources", []) if s.get("cited")]
            cites = r.get("citations", [])
            ai_rows.append({"q": item["q"], "method": r.get("method"), "keyword_coverage": round(kw, 2),
                            "grounding": r.get("grounding", 0),
                            "citations_verified": sum(1 for c in cites if c.get("verified")), "citations": len(cites),
                            "expected_source_cited": any(_match(t, e) for t in cited for e in item["expected_sources"])})
        m = max(1, len(ai_rows))
        report["answers"] = {
            "keyword_coverage": round(sum(r["keyword_coverage"] for r in ai_rows) / m, 3),
            "avg_grounding": round(sum(r["grounding"] for r in ai_rows) / m, 3),
            "citation_verification_rate": round(sum(r["citations_verified"] for r in ai_rows) / max(1, sum(r["citations"] for r in ai_rows)), 3),
            "expected_source_cited": round(sum(r["expected_source_cited"] for r in ai_rows) / m, 3),
            "credits_spent": round(nova.llm.spent() - spent_before, 6), "rows": ai_rows}
    report["elapsed_ms"] = int((time.perf_counter() - t0) * 1000)
    report["ran_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    nova.db.kv_set("last_eval", report)
    return report
