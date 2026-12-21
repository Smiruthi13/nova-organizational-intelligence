from fastapi.testclient import TestClient

from nova import app as app_module


def client_for(nova, monkeypatch):
    monkeypatch.setitem(app_module._state, "nova", nova)
    return TestClient(app_module.app)


def test_upload_text_ask_and_feedback(tmp_path, monkeypatch):
    from nova.core import Nova
    from tests.conftest import make_nova, make_settings
    c = client_for(make_nova(make_settings(tmp_path)), monkeypatch)
    r = c.post("/api/sources/upload", files=[("files", ("notes.md", b"# Retro\nThe deploy failed because the cache was cold. We fixed it by warming the cache before traffic.", "text/markdown")),
                                             ("files", ("bad.exe", b"MZ", "application/octet-stream"))], data={"project": "Demo"})
    res = r.json()["results"]
    assert res[0]["memories"] >= 1 and "error" in res[1]
    r = c.post("/api/sources/text", json={"content": "Decision: we will use Redis for session caching because it is fast.", "title": "Cache decision", "project": "Demo"})
    assert r.status_code == 200
    a = c.post("/api/ask", json={"question": "How did we fix the failed deploy?", "mode": "extractive"}).json()
    assert a["method"] == "extractive" and a["conversation_id"]
    assert c.get(f"/api/conversations/{a['conversation_id']}").json()["messages"]
    assert c.post("/api/admin/reset").status_code == 400
    assert c.post("/api/discoveries/999/feedback", json={"status": "bogus"}).status_code == 400
    assert c.post("/api/discoveries/999/explain").status_code in (404, 503)


def test_persona_header_filters_sources(seeded, monkeypatch):
    c = client_for(seeded, monkeypatch)
    all_ = c.get("/api/sources", headers={"X-Nova-Persona": "executive"}).json()
    member = c.get("/api/sources", headers={"X-Nova-Persona": "member"}).json()
    assert len(member) == len(all_) - 1
    leadership_id = next(s["id"] for s in all_ if s["visibility"] == "leadership")
    assert c.get(f"/api/sources/{leadership_id}", headers={"X-Nova-Persona": "member"}).status_code == 404
