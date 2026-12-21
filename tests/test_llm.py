"""LLM integration with a fake provider: budget, caching, verification, secrecy."""
import pytest

from nova import answer, discovery
from nova.llm import BudgetExceeded, parse_json
from nova.retrieval import Scope
from nova.seed import seed


def test_parse_json_tolerates_think_and_fences():
    assert parse_json('<think>hmm</think>```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('Sure! {"b": 2} hope that helps') == {"b": 2}


def test_llm_extraction_rejects_unverifiable_quotes(llm_nova, fake_llm):
    r = llm_nova.ingest("# Note\nWe decided to adopt Kafka for events. It scales well.", "note.md", use_llm=True)
    assert r["extraction"] == "llm"
    units = llm_nova.db.all("SELECT statement, origin FROM memories")
    assert [u["statement"] for u in units] == ["A real statement."]  # invented unit dropped
    assert fake_llm.calls[0]["headers"]["Authorization"] == "Bearer pt_test_secret_key_123"
    assert fake_llm.calls[0]["url"].endswith("/chat/completions")


def test_answer_citations_are_verified_and_unknown_refs_removed(llm_nova):
    seed(llm_nova, use_llm=False)
    r = answer.ask(llm_nova, "How was the telemetry gateway connection pool exhaustion fixed?", Scope(), persist=False)
    assert r["method"] == "llm"
    by_ref = {c["ref"]: c for c in r["citations"]}
    assert by_ref["S1"]["verified"] is True
    assert by_ref["S2"]["verified"] is False
    assert "[S9]" not in r["answer"]
    assert 0 < r["grounding"] < 1


def test_cache_and_usage_tracking(llm_nova, fake_llm):
    seed(llm_nova, use_llm=False)
    q = "What is the current public API rate limit per customer key?"
    answer.ask(llm_nova, q, Scope(), persist=False)
    n = len(fake_llm.calls)
    r2 = answer.ask(llm_nova, q, Scope(), persist=False)
    assert len(fake_llm.calls) == n and r2["llm"]["cached"] is True
    st = llm_nova.llm.status()
    assert st["cache_hits"] >= 1 and st["spent"] > 0
    # 1000 in + 200 out at qwen4-35b-a3b prices
    assert abs(llm_nova.llm.spent() - (1000 * 0.06 + 200 * 0.36) / 1e6) < 1e-9


def test_budget_hard_stop(tmp_path, fake_llm, monkeypatch):
    from nova.core import Nova
    from tests.conftest import make_nova, make_settings
    monkeypatch.setenv("ADAPTION_API_KEY", "k")
    nova = make_nova(make_settings(tmp_path, provider="adaption", budget=0.0000001), llm_transport=fake_llm)
    with pytest.raises(BudgetExceeded):
        nova.llm.complete([{"role": "user", "content": "hi"}], purpose="t", max_tokens=500)
    assert fake_llm.calls == []
    # the app degrades to the extractive path instead of failing
    seed(nova, use_llm=False)
    r = answer.ask(nova, "How did the Beacon team fix offline edits being overwritten?", Scope(), persist=False)
    assert r["method"] == "extractive"


def test_discovery_ai_explanation_cached(llm_nova, fake_llm):
    seed(llm_nova, use_llm=False)
    did = llm_nova.db.scalar("SELECT id FROM discoveries LIMIT 1")
    a = discovery.ai_explain(llm_nova, did)
    n = len(fake_llm.calls)
    assert discovery.ai_explain(llm_nova, did) == a and len(fake_llm.calls) == n


def test_api_never_exposes_key(llm_nova, monkeypatch):
    from fastapi.testclient import TestClient
    from nova import app as app_module
    monkeypatch.setitem(app_module._state, "nova", llm_nova)
    client = TestClient(app_module.app)
    for path in ("/api/settings", "/api/usage", "/api/insights", "/api/health"):
        body = client.get(path).text
        assert "pt_test_secret_key_123" not in body
    assert client.get("/api/settings").json()["api_key_configured"] is True
