"""LightRAG bridge: source mapping, access control and credit cap (no LightRAG install needed)."""
import asyncio

import pytest

from nova.lightrag_bridge import SOURCE_PREFIX, BridgeStats, LightRAGBridge
from nova.llm import BudgetExceeded
from nova.retrieval import Scope


class FakeRag:
    """Stands in for LightRAG.aquery_data: returns chunks/entities pointing at every NOVA source."""

    def __init__(self, source_ids):
        self.ids = source_ids

    async def aquery_data(self, query, param=None):
        chunks = [{"content": f"chunk of {sid}", "file_path": f"{SOURCE_PREFIX}{sid}", "chunk_id": f"c{sid}"} for sid in self.ids[:3]]
        ents = [{"entity_name": "X", "file_path": "<SEP>".join(f"{SOURCE_PREFIX}{sid}" for sid in self.ids[3:]), "description": "llm text"}]
        return {"status": "success", "data": {"chunks": chunks, "entities": ents, "relationships": []}}


def bridge_for(nova):
    b = LightRAGBridge.__new__(LightRAGBridge)  # skip the install check: only the mapping logic is exercised
    b.nova, b.stats, b.max_credits = nova, BridgeStats(), 0.5
    b.rag = FakeRag([r["id"] for r in nova.db.all("SELECT id FROM sources ORDER BY id")])
    return b


def test_retrieve_maps_to_nova_sources_and_respects_persona(seeded):
    b = bridge_for(seeded)
    full = asyncio.run(b.retrieve("anything", Scope(persona="executive")))
    member = asyncio.run(b.retrieve("anything", Scope(persona="member")))
    visible_member = seeded.visible_sources("member")
    assert full["sources"] and all(isinstance(s["source_id"], int) for s in full["sources"])
    assert all(s["source_id"] in visible_member for s in member["sources"])
    assert len(member["sources"]) < len(full["sources"])
    # chunk hits rank before graph-only hits, and only verbatim chunks are carried (no LLM descriptions)
    assert full["sources"][0]["chunks"] and "llm text" not in str(full["sources"])


def test_retrieve_hides_superseded_versions_by_default(seeded):
    b = bridge_for(seeded)
    old = {r["id"] for r in seeded.db.all("SELECT id FROM sources WHERE superseded_by IS NOT NULL")}
    assert old, "sample data has a superseded version"
    current = {s["source_id"] for s in asyncio.run(b.retrieve("q"))["sources"]}
    with_history = {s["source_id"] for s in asyncio.run(b.retrieve("q", Scope(include_history=True)))["sources"]}
    assert not (current & old) and (with_history & old)


def test_source_id_parsing():
    assert LightRAGBridge._source_id(f"{SOURCE_PREFIX}42") == 42
    assert LightRAGBridge._source_id("unknown.txt") is None


def test_credit_cap_stops_lightrag_calls(seeded):
    b = bridge_for(seeded)
    b.stats.credits = 0.5
    with pytest.raises(BudgetExceeded):
        asyncio.run(b._llm("prompt"))
