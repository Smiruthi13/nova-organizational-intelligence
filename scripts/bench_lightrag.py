"""Benchmark NOVA's retrieval/discovery against HKUDS LightRAG on the golden set (sample_data/eval.json).

    .venv-lightrag\\Scripts\\python scripts\\bench_lightrag.py --data-dir <seeded NOVA data dir> --max-credits 0.5

Systems compared on identical cases and scopes:
  nova            NOVA's hybrid search and its six-signal Forgotten Knowledge Discovery (unchanged)
  lightrag:<mode> LightRAG graph/vector retrieval (naive, local, hybrid, mix), mapped back to NOVA sources
  fused           reciprocal-rank fusion of NOVA and LightRAG(mix) source rankings

LightRAG's model calls go through NOVA's LLMClient (credit budget, cache, usage log) with an extra cap
(--max-credits). Index build needs the AI provider configured in .env (ADAPTION_API_KEY). The data dir
is copied first, so the source database is never modified.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

GOLDEN = ROOT / "sample_data" / "eval.json"


def match(title: str, expected: str) -> bool:
    return any(e.lower() in title.lower() for e in expected.split("|"))


def rank_of(titles: list[str], expected: list[str]) -> int | None:
    return next((i + 1 for i, t in enumerate(titles) if any(match(t, e) for e in expected)), None)


def rrf(*rankings: list[int], k: int = 60) -> list[int]:
    score: dict[int, float] = {}
    for ranking in rankings:
        for i, sid in enumerate(ranking):
            score[sid] = score.get(sid, 0.0) + 1.0 / (k + i + 1)
    return sorted(score, key=lambda s: -score[s])


def dedupe(seq):
    seen, out = set(), []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def summarize(rows: list[dict], key: str = "rank") -> dict:
    n = max(1, len(rows))
    ranks = [r[key] for r in rows]
    lat = [r["ms"] for r in rows if r.get("ms") is not None]
    return {"hit@1": round(sum(r == 1 for r in ranks) / n, 3), "hit@3": round(sum(bool(r) and r <= 3 for r in ranks) / n, 3),
            "hit@5": round(sum(bool(r) and r <= 5 for r in ranks) / n, 3),
            "mrr": round(sum(1 / r for r in ranks if r) / n, 3),
            "latency_ms_median": int(statistics.median(lat)) if lat else None,
            "latency_ms_p95": int(sorted(lat)[max(0, int(len(lat) * 0.95) - 1)]) if lat else None}


def _stub_transport(url, headers, body, timeout):
    """No-network stand-in: valid-but-empty LightRAG outputs (keywords JSON / no extracted records)."""
    text = " ".join(m["content"] for m in body["messages"])
    content = '{"high_level_keywords": [], "low_level_keywords": []}' if "keywords" in text.lower() and "json" in text.lower() \
        else "<|COMPLETE|>"
    return {"model": body["model"], "choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": 0, "completion_tokens": 0}}


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", required=True, help="seeded NOVA data dir (copied, never modified)")
    ap.add_argument("--work-dir", default=str(ROOT / "data" / "bench_lightrag"))
    ap.add_argument("--max-credits", type=float, default=0.5, help="hard cap for LightRAG model calls in this run")
    ap.add_argument("--modes", default="naive,local,hybrid,mix")
    ap.add_argument("--gleaning", type=int, default=None, help="LightRAG extra extraction passes (default: LightRAG's)")
    ap.add_argument("--out", default=str(ROOT / "docs" / "benchmarks" / "lightrag.json"))
    ap.add_argument("--dry-run", action="store_true", help="stub AI (no network, no credits): validates the plumbing only")
    a = ap.parse_args()

    work = Path(a.work_dir)
    nova_dir = work / "nova"
    if nova_dir.exists():
        shutil.rmtree(nova_dir)
    nova_dir.mkdir(parents=True)
    for name in ("nova.db",):
        shutil.copy2(Path(a.data_dir) / name, nova_dir / name)
    os.environ["NOVA_DATA_DIR"] = str(nova_dir)
    os.environ.setdefault("DATABASE_URL", "")

    from nova import discovery
    from nova.config import Settings
    from nova.core import Nova
    from nova.lightrag_bridge import LightRAGBridge
    from nova.retrieval import Scope, eligible_sources, search_chunks

    settings = Settings()
    settings.database_url = ""
    if a.dry_run:
        settings.llm_provider, settings.llm_model = "adaption", "dry-run-stub"
        os.environ.setdefault("ADAPTION_API_KEY", "dry-run")
    nova = Nova(settings, llm_transport=_stub_transport if a.dry_run else None)
    if not nova.llm.available():
        print("AI provider not configured/available: LightRAG cannot build its graph.")
        return 2
    gold = json.loads(GOLDEN.read_text(encoding="utf-8"))
    scope = Scope()
    src = {r["id"]: r for r in nova.db.all("SELECT id, title, doc_date, series_key, visibility FROM sources")}
    title_of = {sid: r["title"] for sid, r in src.items()}
    report: dict = {"dataset": {"questions": len(gold["questions"]), "unanswerable": len(gold["unanswerable"]),
                                "discovery_cases": len(gold["discovery"]), "sources": len(src)},
                    "embedder": nova.embedder.name, "model": settings.llm_model, "systems": {}}

    # ------------------------------------------------------------------ NOVA baseline
    def nova_ranked(query: str, sc: Scope) -> tuple[list[int], int]:
        t0 = time.perf_counter()
        res = search_chunks(nova, query, sc, k=10)
        return dedupe([r["source_id"] for r in res]), int((time.perf_counter() - t0) * 1000)

    def trigger_info(trigger_title: str) -> tuple[list[int], str, str, str]:
        sids = [sid for sid, r in src.items() if trigger_title.lower() in r["title"].lower()]
        sid = max(sids, key=lambda s: src[s]["doc_date"] or "")
        units = nova.db.all("SELECT statement FROM memories WHERE source_id=? AND type IN ('issue','decision') ORDER BY id", (sid,))
        text = " ".join(u["statement"] for u in units) or nova.db.scalar("SELECT content FROM sources WHERE id=?", (sid,))[:1500]
        return sids, text, src[sid]["doc_date"] or "", src[sid]["series_key"] or ""

    nova_rows = {"retrieval": [], "discovery": []}
    for item in gold["questions"]:
        ranked, ms = nova_ranked(item["q"], scope)
        nova_rows["retrieval"].append({"q": item["q"], "rank": rank_of([title_of[s] for s in ranked], item["expected_sources"]),
                                       "ms": ms, "ranked": ranked})
    for d in gold["discovery"]:
        t0 = time.perf_counter()
        if "trigger_source" in d:
            found = nova.db.all("""SELECT t.source_id, MAX(x.score) s FROM discoveries x JOIN memories g ON g.id=x.trigger_memory
                                   JOIN sources gs ON gs.id=g.source_id JOIN memories t ON t.id=x.target_memory
                                   WHERE lower(gs.title) LIKE ? GROUP BY t.source_id ORDER BY s DESC""",
                                (f"%{d['trigger_source'].lower()}%",))
            ranked = [f["source_id"] for f in found]
            label = d["trigger_source"]
        else:
            res = discovery.radar(nova, d["radar"], scope, persist=False, limit=10)
            ranked = dedupe([r["target"]["source_id"] for r in res if r["target"].get("source_id")]) or \
                dedupe([sid for r in res for sid, t in title_of.items() if t == r["target"]["source_title"]])
            label = "radar: " + d["radar"][:50]
        nova_rows["discovery"].append({"case": label, "rank": rank_of([title_of[s] for s in ranked], [d["expected_target_source"]]),
                                       "ms": int((time.perf_counter() - t0) * 1000), "ranked": ranked})
    report["systems"]["nova"] = {"retrieval": summarize(nova_rows["retrieval"]), "discovery": summarize(nova_rows["discovery"]),
                                 "index": {"credits": 0.0, "note": "local embeddings + heuristic extraction at ingest"},
                                 "query_credits": 0.0}

    # ------------------------------------------------------------------ LightRAG
    bridge = LightRAGBridge(nova, work / "lightrag", max_credits=a.max_credits, gleaning=a.gleaning)
    await bridge.start()
    try:
        spent0 = nova.llm.spent()
        idx = await bridge.index_sources()
        idx.update(await bridge.graph_size())
        idx.update({"credits": round(nova.llm.spent() - spent0, 6), **{f"llm_{k}": v for k, v in bridge.stats.as_dict().items()
                                                                        if k in ("calls", "cached_calls", "prompt_tokens", "completion_tokens")}})
        idx["llm_calls"] = bridge.stats.llm_calls
        report["lightrag_index"] = idx
        print("LightRAG index:", json.dumps(idx))

        lr_mix: dict[str, list[int]] = {}
        for mode in [m.strip() for m in a.modes.split(",") if m.strip()]:
            before = nova.llm.spent()
            rows = {"retrieval": [], "discovery": [], "unanswerable": []}
            for item in gold["questions"]:
                r = await bridge.retrieve(item["q"], scope, mode=mode)
                ranked = [s["source_id"] for s in r["sources"]]
                rows["retrieval"].append({"q": item["q"], "rank": rank_of([title_of[s] for s in ranked], item["expected_sources"]),
                                          "ms": r["ms"], "ranked": ranked})
                if mode == "mix":
                    lr_mix["q:" + item["q"]] = ranked
            for q in gold["unanswerable"]:
                r = await bridge.retrieve(q, scope, mode=mode)
                rows["unanswerable"].append({"q": q, "returned_sources": len(r["sources"])})
            for d in gold["discovery"]:
                if "trigger_source" in d:
                    trig_ids, text, tdate, tseries = trigger_info(d["trigger_source"])
                    r = await bridge.retrieve(text, scope, mode=mode)
                    # same candidate rule as NOVA discovery: strictly older, other documents, not another version
                    ranked = [s["source_id"] for s in r["sources"] if s["source_id"] not in trig_ids
                              and (src[s["source_id"]]["doc_date"] or "") < tdate
                              and not (tseries and src[s["source_id"]]["series_key"] == tseries)]
                    label = d["trigger_source"]
                else:
                    r = await bridge.retrieve(d["radar"], scope, mode=mode)
                    ranked = [s["source_id"] for s in r["sources"]]
                    label = "radar: " + d["radar"][:50]
                rows["discovery"].append({"case": label, "rank": rank_of([title_of[s] for s in ranked], [d["expected_target_source"]]),
                                          "ms": r["ms"], "ranked": ranked})
                if mode == "mix":
                    lr_mix["d:" + label] = ranked
            report["systems"][f"lightrag:{mode}"] = {
                "retrieval": summarize(rows["retrieval"]), "discovery": summarize(rows["discovery"]),
                "unanswerable_returned_sources": [u["returned_sources"] for u in rows["unanswerable"]],
                "query_credits": round(nova.llm.spent() - before, 6),
                "misses": {"retrieval": [r["q"] for r in rows["retrieval"] if r["rank"] != 1],
                           "discovery": [r["case"] for r in rows["discovery"] if not r["rank"] or r["rank"] > 3]}}
            print(mode, json.dumps({k: v for k, v in report["systems"][f"lightrag:{mode}"].items() if k != "misses"}))

        # ------------------------------------------------------------------ fusion (NOVA + LightRAG mix)
        if lr_mix:
            f_rows = {"retrieval": [], "discovery": []}
            for row, item in zip(nova_rows["retrieval"], gold["questions"]):
                fused = rrf(row["ranked"], lr_mix.get("q:" + item["q"], []))
                f_rows["retrieval"].append({"rank": rank_of([title_of[s] for s in fused], item["expected_sources"]), "ms": None})
            for row, d in zip(nova_rows["discovery"], gold["discovery"]):
                fused = rrf(row["ranked"], lr_mix.get("d:" + row["case"], []))
                f_rows["discovery"].append({"rank": rank_of([title_of[s] for s in fused], [d["expected_target_source"]]), "ms": None})
            report["systems"]["fused(nova+lightrag:mix)"] = {"retrieval": summarize(f_rows["retrieval"]),
                                                             "discovery": summarize(f_rows["discovery"])}

        # ------------------------------------------------------------------ access control check
        member = Scope(persona="member")
        hidden = {sid for sid in src if sid not in eligible_sources(nova, member)}
        leaks = 0
        for item in gold["questions"][:8]:
            r = await bridge.retrieve(item["q"], member, mode="mix")
            leaks += sum(s["source_id"] in hidden for s in r["sources"])
        report["access_control"] = {"member_hidden_sources": len(hidden), "leaked_results": leaks}
        report["lightrag_llm_usage"] = bridge.stats.as_dict()
    finally:
        await bridge.close()

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("\n" + json.dumps({k: {kk: vv for kk, vv in v.items() if kk in ("retrieval", "discovery", "query_credits")}
                             for k, v in report["systems"].items()}, indent=1))
    print(f"\nWritten {out}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
