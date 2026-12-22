import httpx
import pytest
from fastapi.testclient import TestClient

from nova import app as app_module
from nova.config import Settings
from nova.db import SQLiteDatabase
from nova.storage import DocumentStore
from nova.transfer import copy_database
from tests.conftest import TEST_PG, make_nova, make_settings


def client_for(nova, monkeypatch):
    monkeypatch.setitem(app_module._state, "nova", nova)
    monkeypatch.setattr(app_module, "settings", nova.settings)
    return TestClient(app_module.app)


@pytest.fixture
def nova(tmp_path):
    return make_nova(make_settings(tmp_path))


def test_health_endpoints_and_security_headers(nova, monkeypatch):
    c = client_for(nova, monkeypatch)
    assert c.get("/healthz").json() == {"ok": True}
    h = c.get("/api/health")
    body = h.json()
    assert h.status_code == 200 and body["ok"] and body["schema"] >= "003"
    assert body["database"] == ("postgres" if TEST_PG else "sqlite")
    for header in ("Content-Security-Policy", "X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy"):
        assert header in h.headers
    assert h.headers["Cache-Control"] == "no-store"


def test_admin_token_protects_destructive_and_config_endpoints(nova, monkeypatch):
    monkeypatch.setenv("NOVA_ADMIN_TOKEN", "s3cret-token")
    c = client_for(nova, monkeypatch)
    assert c.post("/api/admin/reset?confirm=DELETE").status_code == 401
    assert c.post("/api/settings", json={"llm_extraction": False}).status_code == 401
    assert c.post("/api/demo/seed").status_code == 401
    assert c.post("/api/admin/reset?confirm=DELETE", headers={"X-Nova-Admin": "wrong"}).status_code == 401
    ok = c.post("/api/settings", json={"llm_extraction": False}, headers={"X-Nova-Admin": "s3cret-token"})
    assert ok.status_code == 200 and ok.json()["llm_extraction"] is False
    # never echoed back
    assert "s3cret-token" not in c.get("/api/settings").text


def test_production_without_token_disables_admin_and_hides_local_llm(nova, monkeypatch):
    monkeypatch.delenv("NOVA_ADMIN_TOKEN", raising=False)
    nova.settings.env = "production"
    nova.settings.allow_local_llm = False
    c = client_for(nova, monkeypatch)
    assert c.post("/api/admin/reindex").status_code == 403
    ids = [p["id"] for p in nova.settings.providers()]
    assert "ollama" not in ids and "adaption" in ids
    assert c.get("/api/llm/models?provider=ollama").status_code == 400
    assert not nova.settings.provider_allowed("ollama")


def test_production_requires_postgres(monkeypatch):
    s = Settings()
    s.env, s.database_url = "production", ""
    monkeypatch.setattr(app_module, "settings", s)
    monkeypatch.delenv("NOVA_ALLOW_EPHEMERAL", raising=False)
    with pytest.raises(app_module.ConfigError):
        app_module.check_production_config()


def test_provider_switch_and_local_thinking_model(nova, monkeypatch, fake_llm):
    c = client_for(nova, monkeypatch)
    r = c.post("/api/settings", json={"llm_provider": "ollama"})
    assert r.status_code == 200 and r.json()["llm_provider"] == "ollama"
    assert nova.settings.llm_model == "qwen3:4b" and nova.settings.llm_enabled()
    assert c.post("/api/settings", json={"llm_provider": "bogus"}).status_code == 400
    nova.llm.transport = fake_llm
    monkeypatch.setattr(nova.llm, "_local_thinks", lambda model: True)
    out = nova.llm.complete([{"role": "user", "content": "hi"}], purpose="t", max_tokens=100, use_cache=False)
    assert out.cost == 0  # local models are free
    body = fake_llm.calls[-1]["body"]
    assert body["reasoning_effort"] == "low" and body["max_tokens"] == 100 + nova.settings.ollama_reasoning_tokens
    assert "localhost:11434" in fake_llm.calls[-1]["url"]


def test_empty_answer_is_an_error_and_not_cached(nova, monkeypatch):
    monkeypatch.setenv("ADAPTION_API_KEY", "pt_test_secret_key_123")
    nova.settings.llm_provider = "adaption"
    nova.llm.transport = lambda *a: {"choices": [{"message": {"content": "", "reasoning": "thinking..."}, "finish_reason": "length"}],
                                     "usage": {"prompt_tokens": 10, "completion_tokens": 50}}
    from nova.llm import LLMUnavailable
    with pytest.raises(LLMUnavailable, match="ran out of tokens"):
        nova.llm.complete([{"role": "user", "content": "x"}], purpose="t")
    assert nova.db.scalar("SELECT COUNT(*) FROM llm_cache") == 0


def test_rate_limit_and_daily_cap(nova, monkeypatch, fake_llm):
    nova.settings.ai_rate_per_hour = 2
    app_module.limiter.hits.clear()
    c = client_for(nova, monkeypatch)
    nova.ingest("Decision: we use Redis for caching because it is fast.", filename="a.md")
    monkeypatch.setenv("ADAPTION_API_KEY", "pt_test_secret_key_123")
    nova.settings.llm_provider = "adaption"
    nova.llm.transport = fake_llm
    codes = [c.post("/api/discoveries/999/explain").status_code for _ in range(3)]
    assert codes[-1] == 429 and 429 not in codes[:2]
    # asking degrades to extractive instead of failing when the AI quota is used up
    a = c.post("/api/ask", json={"question": "What do we use for caching?"})
    assert a.status_code == 200 and a.json()["method"] == "extractive"
    app_module.limiter.hits.clear()
    # daily cap blocks further paid calls
    nova.settings.daily_credit_cap = 0.0000001
    from nova.llm import BudgetExceeded
    with pytest.raises(BudgetExceeded):
        nova.llm.complete([{"role": "user", "content": "x"}], purpose="t", use_cache=False)
    assert not nova.llm.available() or nova.llm.spent_today() < nova.settings.daily_credit_cap


def test_upload_keeps_original_file_and_download_is_safe(nova, monkeypatch):
    c = client_for(nova, monkeypatch)
    html = b"<html><body><h1>Runbook</h1><p>We fixed the outage by restarting the queue.</p><script>alert(1)</script></body></html>"
    r = c.post("/api/sources/upload", files=[("files", ("runbook.html", html, "text/html"))]).json()["results"][0]
    sid = r["source_id"]
    detail = c.get(f"/api/sources/{sid}").json()
    assert detail["document"]["size"] == len(html) and detail["document"]["backend"] == "db"
    f = c.get(f"/api/sources/{sid}/file")
    assert f.status_code == 200 and f.content == html
    assert f.headers["content-type"] == "application/octet-stream"
    assert f.headers["content-disposition"].startswith("attachment;")
    assert c.get("/api/sources").json()[0]["has_file"] == 1
    # text-only sources have no file
    t = c.post("/api/sources/text", json={"content": "Lesson: always warm the cache.", "title": "Note"}).json()
    assert c.get(f"/api/sources/{t['source_id']}/file").status_code == 404
    # deleting the source removes the stored file too
    assert c.delete(f"/api/sources/{sid}").status_code == 200
    assert nova.db.scalar("SELECT COUNT(*) FROM documents WHERE source_id=?", (sid,)) == 0


def test_upload_size_limit(nova, monkeypatch):
    nova.settings.max_upload_mb = 0.001
    c = client_for(nova, monkeypatch)
    r = c.post("/api/sources/upload", files=[("files", ("big.txt", b"x" * 5000, "text/plain"))]).json()["results"][0]
    assert "larger than" in r["error"]


def test_conversations_are_private_per_browser(nova, monkeypatch):
    c = client_for(nova, monkeypatch)
    nova.ingest("Decision: we use Redis for caching because it is fast.", filename="a.md")
    a = c.post("/api/ask", json={"question": "What do we use for caching?"}, headers={"X-Nova-Client": "alice-1"}).json()
    cid = a["conversation_id"]
    assert [x["id"] for x in c.get("/api/conversations", headers={"X-Nova-Client": "alice-1"}).json()] == [cid]
    assert c.get("/api/conversations", headers={"X-Nova-Client": "bob-2"}).json() == []
    assert c.get(f"/api/conversations/{cid}", headers={"X-Nova-Client": "bob-2"}).status_code == 404
    # bob cannot append to alice's conversation: he gets a new one
    b = c.post("/api/ask", json={"question": "Why Redis?", "conversation_id": cid}, headers={"X-Nova-Client": "bob-2"}).json()
    assert b["conversation_id"] != cid


def test_supabase_storage_backend(tmp_path, monkeypatch):
    calls = []

    def fake_http(method, url, **kw):
        calls.append((method, url, kw.get("headers", {})))
        return httpx.Response(200, content=b"PDFDATA" if method == "GET" else b"{}")

    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "service-role-secret")
    s = make_settings(tmp_path)
    s.storage, s.supabase_url = "supabase", "https://example.supabase.co"
    nova = make_nova(s, storage_http=fake_http)
    assert nova.store.backend == "supabase"
    r = nova.ingest("A note about queues.", filename="q.pdf", original=b"PDFDATA", content_type="application/pdf")
    meta, data = nova.store.load(r["source_id"])
    assert data == b"PDFDATA" and meta["backend"] == "supabase"
    assert calls[0][0] == "POST" and "/storage/v1/object/nova-documents/" in calls[0][1]
    assert calls[0][2]["Authorization"] == "Bearer service-role-secret"
    assert nova.db.scalar("SELECT data FROM documents") is None  # bytes not duplicated in the DB
    nova.delete_source(r["source_id"])
    assert calls[-1][0] == "DELETE"


def test_copy_sqlite_to_other_database(seeded, tmp_path):
    if seeded.db.dialect != "sqlite":
        pytest.skip("source must be SQLite")
    target = make_nova(make_settings(tmp_path / "target"))
    counts = copy_database(seeded.db, target.db, log=lambda *_: None)
    assert counts["sources"] == seeded.db.scalar("SELECT COUNT(*) FROM sources")
    assert target.db.scalar("SELECT COUNT(*) FROM memories") == seeded.db.scalar("SELECT COUNT(*) FROM memories")
    target.invalidate()
    from nova.retrieval import Scope, search_chunks
    hits = search_chunks(target, "PgBouncer connection pool exhaustion", Scope(), k=3)
    assert hits and hits[0]["lexical"]
    # ids continue after the copied ones
    new = target.ingest("Brand new note about cache warming.", filename="new.md")
    assert new["source_id"] > counts["sources"]
    with pytest.raises(RuntimeError):
        copy_database(seeded.db, target.db, log=lambda *_: None)


def test_migrations_upgrade_a_pre_migration_sqlite_db(tmp_path):
    import sqlite3
    from nova.db import MIGRATIONS
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.executescript((MIGRATIONS / "sqlite" / "001_initial.sql").read_text(encoding="utf-8"))
    con.execute("INSERT INTO sources(title, content, content_hash) VALUES ('Old', 'body', 'h')")
    con.commit()
    con.close()
    db = SQLiteDatabase(path)
    assert db.schema_version() == max(p.stem for p in (MIGRATIONS / "sqlite").glob("*.sql"))
    assert db.scalar("SELECT title FROM sources") == "Old"
    assert db.migrate() == []  # idempotent


def test_text_without_original_has_no_document(nova):
    assert isinstance(nova.store, DocumentStore)
    r = nova.ingest("Plain text without a file.", filename="")
    assert nova.store.info(r["source_id"]) is None


def test_ai_usage_hidden_from_regular_users(nova, monkeypatch, fake_llm):
    """Credits, tokens, calls, provider and model are internal: only an admin sees them."""
    monkeypatch.setenv("NOVA_ADMIN_TOKEN", "s3cret-token")
    nova.settings.env = "production"
    nova.settings.llm_provider, nova.settings.llm_model = "adaption", "qwen4-35b-a3b"
    monkeypatch.setenv("ADAPTION_API_KEY", "pt_test_secret_key_123")
    nova.llm.transport = fake_llm
    c = client_for(nova, monkeypatch)
    admin = {"X-Nova-Admin": "s3cret-token"}
    hidden = ("spent", "remaining", "credit_budget", "daily_credit_cap", "calls", "prompt_tokens",
              "llm_model", "llm_provider", "providers", "price_per_million")
    pub = c.get("/api/settings").json()
    assert pub["is_admin"] is False and not any(k in pub for k in hidden)
    assert "qwen4" not in c.get("/api/settings").text
    full = c.get("/api/settings", headers=admin).json()
    assert full["is_admin"] is True and all(k in full for k in hidden)
    assert "llm" not in c.get("/api/insights").json() and "llm" in c.get("/api/insights", headers=admin).json()
    assert c.get("/api/usage").status_code == 401 and c.get("/api/usage", headers=admin).status_code == 200
    nova.llm.complete([{"role": "user", "content": "hi"}], purpose="t", use_cache=False)  # usage is still tracked
    assert nova.llm.spent() > 0


def test_frontend_has_no_ai_usage_or_credit_display():
    """The UI never renders AI usage, credits, tokens, prices or model details (controls stay server-side)."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "frontend"
    text = "\n".join((root / f).read_text(encoding="utf-8") for f in ("index.html", "app.js"))
    for pattern in (r"AI usage", r"[Cc]redits? used", r"[Cc]redits? remaining", r"price_per_million", r"prompt_tokens",
                    r"cache_hits", r"\bs\.spent\b", r"res\.llm\.", r"credit-box", r"\$\{[^}]*\.tokens\}",
                    # model details
                    r"llm_model", r"ADAPTION_MODELS", r"List models", r"embedder_active", r"llm_base_url",
                    r"(?i)qwen|gemma|deepseek|bge-small"):
        assert not re.search(pattern, text), pattern


def test_settings_save_keeps_server_model_and_allows_ai_off(nova, monkeypatch):
    """The UI no longer sends a model: saving keeps the configured one; switching AI off works."""
    monkeypatch.setenv("ADAPTION_API_KEY", "pt_test_secret_key_123")
    nova.settings.llm_provider, nova.settings.llm_model = "adaption", "custom-model-x"
    c = client_for(nova, monkeypatch)
    r = c.post("/api/settings", json={"llm_provider": "adaption", "credit_budget": 100, "daily_credit_cap": 1})
    assert r.status_code == 200 and nova.settings.llm_model == "custom-model-x" and nova.settings.credit_budget == 100
    r = c.post("/api/settings", json={"llm_provider": "none", "credit_budget": 100})
    assert r.status_code == 200 and nova.settings.llm_provider == "none" and not nova.llm.available()
    r = c.post("/api/settings", json={"llm_provider": "adaption"})
    assert r.status_code == 200 and nova.settings.llm_model == "qwen4-35b-a3b"  # provider changed: its default


def test_frontend_assets_are_versioned_and_api_reports_build(nova, monkeypatch):
    """A redeploy must never pair an old cached script with the new API (root cause of stale-tab errors)."""
    import re
    c = client_for(nova, monkeypatch)
    page = c.get("/")
    build = re.search(r'<meta name="nova-build" content="([0-9a-f]{12})">', page.text).group(1)
    assert page.headers["Cache-Control"] == "no-cache"
    assert f'/static/app.js?v={build}"' in page.text and f'/static/styles.css?v={build}"' in page.text
    assert c.get(f"/static/app.js?v={build}").headers["Cache-Control"] == "public, max-age=31536000, immutable"
    assert c.get("/static/app.js").headers["Cache-Control"] == "no-cache"           # unversioned: always revalidate
    assert c.get("/static/app.js?v=stale").headers["Cache-Control"] == "no-cache"   # old build id: never pinned
    assert c.get("/api/settings").headers["X-Nova-Build"] == build
    assert build == app_module.FRONTEND_BUILD
