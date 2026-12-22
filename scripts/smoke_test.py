"""End-to-end check of a running NOVA server (local or deployed).

    python scripts/smoke_test.py http://127.0.0.1:8000
    python scripts/smoke_test.py https://<your-app>.onrender.com --ai     # also 1 grounded AI answer (~0.0003 credits)

Admin checks run when NOVA_ADMIN_TOKEN is set in the environment (never printed).
The test uploads two small files and deletes them again at the end; with --read-only (or without
an admin token on a public server) it skips uploads so nothing is left behind.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((bool(ok), name, detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  - {detail}" if detail else ""))
    return bool(ok)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--ai", action="store_true", help="also request one AI answer (spends a tiny amount of credits)")
    ap.add_argument("--read-only", action="store_true", help="skip test uploads (for a public server without the admin token)")
    a = ap.parse_args()
    base = a.base.rstrip("/")
    client_id = "smoke-" + uuid.uuid4().hex[:12]
    H = {"X-Nova-Client": client_id, "X-Nova-Persona": "executive"}
    token = os.environ.get("NOVA_ADMIN_TOKEN", "")
    A = {**H, "X-Nova-Admin": token} if token else None
    c = httpx.Client(base_url=base, timeout=180, follow_redirects=True)

    print(f"NOVA smoke test against {base}")
    t = time.time()
    r = c.get("/healthz")
    check("liveness /healthz", r.status_code == 200 and r.json().get("ok"), f"{(time.time() - t) * 1000:.0f} ms")
    h = c.get("/api/health").json()
    check("readiness /api/health (database reachable)", h.get("ok") is True, f"db={h.get('database')} schema={h.get('schema')} sources={h.get('sources')}")
    for _ in range(100):  # first boot may still be seeding
        if not h.get("seeding"):
            break
        time.sleep(3)
        h = c.get("/api/health").json()
    prod = h.get("env") == "production"

    # ---- security posture
    root = c.get("/")
    check("UI served", root.status_code == 200 and "NOVA" in root.text)
    hdr = root.headers
    js = c.get("/static/app.js").text
    check("UI shows no AI usage, credits or model details",
          "credit-box" not in root.text and not any(s in js for s in ("Credits used", "AI usage", "llm_model", "ADAPTION_MODELS", "res.llm.")))
    check("security headers", all(k in hdr for k in ("content-security-policy", "x-content-type-options", "x-frame-options")))
    if prod:
        check("HSTS in production", "strict-transport-security" in hdr)
        check("API docs disabled in production", c.get("/api/docs").status_code == 404)
        pub = c.get("/api/settings").json()
        check("AI usage, credits and model hidden from regular users",
              not any(k in pub for k in ("spent", "credit_budget", "calls", "llm_model", "providers"))
              and "llm" not in c.get("/api/insights", headers=H).json() and c.get("/api/usage").status_code in (401, 403))
        if A:
            prov = [p["id"] for p in c.get("/api/settings", headers=A).json()["providers"]]
            check("local LLM (Ollama) not offered in production", "ollama" not in prov, str(prov))
    s = c.get("/api/settings").text
    check("no API key / token in settings payload", "pt_live_" not in s and (not token or token not in s))
    check("admin endpoint refuses anonymous wipe", c.post("/api/admin/reset?confirm=DELETE").status_code in (401, 403))

    # ---- memory & retrieval
    srcs = c.get("/api/sources", headers=H).json()
    check("sources listed", len(srcs) >= 18, f"{len(srcs)} sources")
    member = c.get("/api/sources", headers={**H, "X-Nova-Persona": "member"}).json()
    check("persona filtering (member sees fewer)", len(member) < len(srcs), f"{len(member)} < {len(srcs)}")
    qa = [("How did we stop the billing webhook retry storm?", "Webhook Retry Storm"),
          ("Why did we choose Postgres instead of MongoDB for Atlas telemetry metadata?", "ADR-007"),
          ("What is the current public API rate limit per customer key?", "Gateway Capacity Review")]
    conv = None
    for q, expect in qa:
        ans = c.post("/api/ask", headers=H, json={"question": q, "mode": "extractive", "conversation_id": conv}).json()
        conv = ans.get("conversation_id")
        cited = [x["title"] for x in ans.get("sources", []) if x.get("cited")]
        check(f"cited answer: {q[:48]}...", any(expect.lower() in t.lower() for t in cited), f"top={cited[:1]}")
    ab = c.post("/api/ask", headers=H, json={"question": "Who won the company football tournament in 2024?", "mode": "extractive"}).json()
    check("abstains when memory has no answer", ab.get("insufficient") is True, ab.get("method", ""))
    check("conversation persisted for this browser", any(x["id"] == conv for x in c.get("/api/conversations", headers=H).json()))
    check("conversation hidden from other browsers", all(x["id"] != conv for x in c.get("/api/conversations", headers={**H, "X-Nova-Client": "someone-else"}).json()))
    sr = c.get("/api/search", headers=H, params={"q": "PgBouncer transaction pooling"}).json()
    check("hybrid search", bool(sr["chunks"]) and "Atlas" in sr["chunks"][0]["title"])

    # ---- forgotten knowledge discovery
    ds = c.get("/api/discoveries", headers=H).json()
    titles = " | ".join(f"{d.get('t_source_title', '')} {d.get('explanation', '')}" for d in ds)
    check("ingest-time discoveries present", len(ds) >= 10, f"{len(ds)} discoveries")
    check("cross-format discovery (VTT retro -> 2024 PDF postmortem)", "Webhook Retry Storm" in titles)
    check("decision-reversal warning (email -> Word decision)", "explicitly rejected" in titles)
    rd = c.post("/api/radar", headers=H, json={"text": "Our warehouse tablet app loses edits made offline when workers reconnect; the newer record overwrites the older one."}).json()
    rd_list = rd if isinstance(rd, list) else rd.get("results", [])
    check("radar finds forgotten lesson", any("Offline Sync" in str((x.get("target") or {}).get("source_title", "")) for x in rd_list))
    check("conflicts detected", len(c.get("/api/conflicts", headers=H).json()) >= 1)
    for path in ("/api/decisions", "/api/timeline", "/api/graph", "/api/projects", "/api/insights", "/api/projects/Orion/brief"):
        r = c.get(path, headers=H)
        check(f"GET {path}", r.status_code == 200)
    ev = c.post("/api/eval/run").json()
    check("golden evaluation", ev["retrieval"]["hit@1"] >= 0.9 and ev["discovery"]["hit@3"] >= 0.8 and ev["abstention"]["rate"] == 1.0,
          f"hit@1={ev['retrieval']['hit@1']} disc@3={ev['discovery']['hit@3']} abst={ev['abstention']['rate']}")

    # ---- uploads (text + real PDF), citations to the upload, original download
    if a.read_only:
        print("  SKIP  uploads (--read-only)")
    new_ids, ok_up = [], []
    tag = uuid.uuid4().hex[:6]
    note = (f"# Smoke test {tag}\nDate: 2026-12-20\n\nThe smoke-{tag} dashboard timed out because the cache was cold. "
            f"We fixed it by warming the smoke-{tag} cache before traffic.").encode()
    pdf = (ROOT / "sample_data" / "altair" / "15_ledger_webhook_retry_storm_pir.pdf").read_bytes()
    if not a.read_only:
        up = c.post("/api/sources/upload", headers=H, files=[("files", (f"smoke_{tag}.md", note, "text/markdown")),
                                                             ("files", (f"smoke_{tag}.pdf", pdf, "application/pdf"))]).json()["results"]
        ok_up = [u for u in up if "error" not in u]
        check("upload markdown + PDF", len(ok_up) == 2, "; ".join(u.get("error", "ok") for u in up))
        new_ids = [u["source_id"] for u in ok_up if not u.get("duplicate")]
    if ok_up:
        ans = c.post("/api/ask", headers=H, json={"question": f"How did we fix the smoke-{tag} dashboard timeout?", "mode": "extractive"}).json()
        check("answer cites the uploaded document", any(f"Smoke test {tag}" in x["title"] for x in ans.get("sources", []) if x.get("cited")))
        md_id = ok_up[0]["source_id"]
        dl = c.get(f"/api/sources/{md_id}/file", headers=H)
        check("original file stored & downloadable", dl.status_code == 200 and dl.content == note and dl.headers["content-type"] == "application/octet-stream")
    if not a.read_only:
        big = c.post("/api/sources/upload", headers=H, files=[("files", ("big.txt", b"x" * (6 * 1024 * 1024), "text/plain"))]).json()["results"][0]
        check("oversized upload rejected", "error" in big, big.get("error", ""))

    # ---- AI (optional, spends credits)
    if a.ai:
        ans = c.post("/api/ask", headers=H, json={"question": "How did we stop the billing webhook retry storm?", "mode": "auto"}).json()
        check("AI grounded answer", ans.get("method") == "llm", f"method={ans.get('method')} grounding={ans.get('grounding')}")

    # ---- admin + cleanup
    if A:
        check("admin token accepted", c.get("/api/admin/check", headers=A).status_code == 200)
        for sid in new_ids:
            check(f"admin delete of test upload {sid}", c.delete(f"/api/sources/{sid}", headers=A).status_code == 200)
        check("test uploads removed", all(c.get(f"/api/sources/{sid}", headers=H).status_code == 404 for sid in new_ids))
    elif new_ids:
        print(f"  NOTE  set NOVA_ADMIN_TOKEN to delete the test uploads {new_ids}")
    if conv:
        c.delete(f"/api/conversations/{conv}", headers=H)

    failed = [n for ok, n, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed" + (f"; FAILED: {failed}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
