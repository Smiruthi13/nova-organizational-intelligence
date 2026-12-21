import atexit
import json
import os
import re
import uuid

import pytest

from nova.config import Settings
from nova.core import Nova
from nova.seed import seed


class FakeLLM:
    """Stands in for the provider: records requests, returns canned JSON."""

    def __init__(self):
        self.calls = []

    def __call__(self, url, headers, body, timeout):
        self.calls.append({"url": url, "headers": headers, "body": body})
        system = body["messages"][0]["content"]
        user = body["messages"][-1]["content"]
        if "extract organizational memory" in system:
            m = re.search(r"DOCUMENT:\n(.+?)(?:\.|\n)", user, re.S)
            first = m.group(1).strip() if m else "x"
            data = {"summary": "Fake summary.", "units": [
                {"type": "decision", "title": "Real", "statement": "A real statement.", "rationale": "", "quote": first},
                {"type": "fact", "title": "Invented", "statement": "Invented.", "rationale": "", "quote": "this sentence does not exist anywhere at all"}],
                "entities": []}
        elif "organizational memory assistant" in system:
            s1 = re.search(r"\[S1\][^\n]*\n(.+?)(?:\.|\n)", user, re.S).group(1)
            data = {"answer": "The fix was found [S1]. Also something [S9].", "confidence": "high", "insufficient": False,
                    "citations": [{"id": "S1", "quote": s1}, {"id": "S2", "quote": "made up quote that is not in the passage"}],
                    "follow_ups": ["What else?"]}
        else:
            data = {"why_relevant": "r", "how_to_apply": "a", "caveats": "c", "verdict": "conflict", "explanation": "e",
                    "which_is_current": "A", "overview": "o"}
        return {"model": body["model"], "choices": [{"message": {"content": json.dumps(data)}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 200}}


# Set NOVA_TEST_DATABASE_URL=postgresql://... to run the whole suite against PostgreSQL.
# Each Nova instance then gets its own throwaway schema.
TEST_PG = os.environ.get("NOVA_TEST_DATABASE_URL", "")


def make_settings(tmp_path, **kw):
    s = Settings()
    s.env = "development"
    s.data_dir = tmp_path
    s.database_url = TEST_PG
    s.db_schema = f"t_{uuid.uuid4().hex[:10]}" if TEST_PG else ""
    s.llm_provider = kw.get("provider", "none")
    s.llm_model = "qwen4-35b-a3b"
    s.credit_budget = kw.get("budget", 125.0)
    s.daily_credit_cap = kw.get("daily_cap", 0.0)
    s.llm_extraction = kw.get("extraction", False)
    s.storage = "db"
    s.ai_rate_per_hour = 0
    s.upload_rate_per_hour = 0
    s.autoseed = False
    return s


def make_nova(settings, **kw):
    nova = Nova(settings, **kw)
    if TEST_PG:
        # atexit, not a pytest hook: tests import this module as tests.conftest while
        # pytest loads it as conftest, so a module-level registry would exist twice
        atexit.register(_drop, nova.db)
    return nova


def _drop(db):
    try:
        db.drop_schema()
        db.close()
    except Exception:  # noqa: BLE001 - best-effort cleanup of throwaway schemas
        pass


@pytest.fixture(scope="session")
def seeded(tmp_path_factory):
    """One seeded instance (no LLM) shared by read-only tests."""
    nova = make_nova(make_settings(tmp_path_factory.mktemp("seeded")))
    seed(nova, use_llm=False)
    return nova


@pytest.fixture
def fake_llm():
    return FakeLLM()


@pytest.fixture
def llm_nova(tmp_path, fake_llm, monkeypatch):
    monkeypatch.setenv("ADAPTION_API_KEY", "pt_test_secret_key_123")
    nova = make_nova(make_settings(tmp_path, provider="adaption"), llm_transport=fake_llm)
    return nova
