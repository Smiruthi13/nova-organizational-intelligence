"""End-to-end behaviour on the sample organisation (no LLM)."""
from pathlib import Path

from nova import answer, conflicts, discovery, evaluation, insights
from nova.config import ROOT
from nova.seed import sample_files
from nova.retrieval import Scope, search_chunks

SAMPLE_COUNT = len(sample_files())  # md, pdf, docx, vtt and eml documents


def titles(rows):
    return [r["title"] for r in rows]


def test_seed_counts(seeded):
    assert seeded.db.scalar("SELECT COUNT(*) FROM sources") == SAMPLE_COUNT
    assert seeded.db.scalar("SELECT COUNT(*) FROM memories") > 60


def test_retrieval_finds_decision_rationale(seeded):
    res = search_chunks(seeded, "Why did we choose Postgres for Atlas telemetry?", Scope(), k=3)
    assert "ADR-007" in res[0]["title"]


def test_memory_evolution_versions_and_superseded_units(seeded):
    versions = seeded.db.all("SELECT id, version, superseded_by FROM sources WHERE title='Access Security Policy' ORDER BY version")
    assert [v["version"] for v in versions] == [1, 2]
    assert versions[0]["superseded_by"] == versions[1]["id"]
    old_status = {r["status"] for r in seeded.db.all("SELECT status FROM memories WHERE source_id=?", (versions[0]["id"],))}
    assert old_status == {"superseded"}
    # default scope sees only the current version; as_of before v2 sees v1
    now = search_chunks(seeded, "contractors MFA", Scope(), k=5)
    assert all(r["source_id"] != versions[0]["id"] for r in now)
    past = search_chunks(seeded, "contractors MFA", Scope(as_of="2026-03-01"), k=5)
    assert any(r["source_id"] == versions[0]["id"] for r in past)
    d = seeded.diff(versions[0]["id"], versions[1]["id"])
    assert any("MFA" in l for l in d["diff"])


def test_conflict_detected_for_rate_limits(seeded):
    found = conflicts.list_conflicts(seeded)
    rate = [c for c in found if c["detail"]["rule"] == "value" and "Rate Limits" in (c["a_source_title"] + c["b_source_title"])]
    assert rate and "100" in rate[0]["detail"]["reason"] and "250" in rate[0]["detail"]["reason"]
    # the newer statement (250, Oct 2026) is marked as the current one
    newer = rate[0]["detail"]["newer_memory"]
    assert "250" in seeded.db.scalar("SELECT statement FROM memories WHERE id=?", (newer,))


def test_forgotten_knowledge_links_orion_issue_to_atlas_fix(seeded):
    items = discovery.list_discoveries(seeded)
    hits = [d for d in items if d["g_source_title"] and "Orion Daily Standup" in d["g_source_title"]]
    assert hits, "standup should trigger a discovery"
    assert "Atlas Telemetry Gateway" in hits[0]["t_source_title"]
    assert hits[0]["kind"] in ("past_solution", "lesson")
    assert hits[0]["explanation"]


def test_radar_cross_project(seeded):
    res = discovery.radar(seeded, "Edits made offline on the tablet app are overwritten when workers reconnect.", Scope(), persist=False)
    assert res and "Offline Sync" in res[0]["target"]["source_title"]


def test_radar_stays_silent_on_unrelated_text(seeded):
    assert discovery.radar(seeded, "Planning the summer team picnic menu and music playlist.", Scope(), persist=False) == []


def test_persona_visibility(seeded):
    member = Scope(persona="member")
    res = search_chunks(seeded, "reduce cloud spend reserved instances board", member, k=10)
    assert all("Leadership" not in r["title"] for r in res)
    exec_res = search_chunks(seeded, "reduce cloud spend reserved instances board", Scope(persona="executive"), k=3)
    assert "Leadership" in exec_res[0]["title"]


def test_extractive_answer_and_abstention(seeded):
    r = answer.ask(seeded, "How was the telemetry gateway connection pool exhaustion fixed?", Scope(), mode="extractive", persist=False)
    assert r["method"] == "extractive" and "transaction pooling" in r["answer"]
    r2 = answer.ask(seeded, "Who won the company football tournament in 2024?", Scope(), mode="extractive", persist=False)
    assert r2["method"] == "abstain" and r2["insufficient"]


def test_followup_resolution():
    q, extra = answer.resolve_followup("and why?", [{"role": "user", "content": "Which SMS provider did Beacon choose?"}])
    assert "sms" in extra and "beacon" in extra


def test_insights_and_graph(seeded):
    a = insights.analytics(seeded)
    assert a["totals"]["sources"] == SAMPLE_COUNT and a["recurring_issues"]
    g = insights.graph(seeded)
    assert g["nodes"] and g["edges"]
    assert insights.decisions(seeded)


def test_golden_evaluation_thresholds(seeded):
    rep = evaluation.run(seeded, ROOT / "sample_data" / "eval.json")
    assert rep["retrieval"]["hit@5"] >= 0.9
    assert rep["discovery"]["hit@3"] >= 0.75
    assert rep["conflicts"]["recall"] == 1.0 and rep["evolution"]["ok"]


def test_duplicate_ingest_is_ignored(seeded):
    text = (ROOT / "sample_data" / "altair" / "05_email_sms_vendor.md").read_text(encoding="utf-8")
    assert seeded.ingest(text, "dup.md")["duplicate"] is True


def test_extractive_answer_flags_outdated_value(seeded):
    r = answer.ask(seeded, "What is the current public API rate limit per customer key?", Scope(), mode="extractive", persist=False)
    lines = [l for l in r["answer"].splitlines() if "100 requests" in l]
    assert lines and "contradicted by a newer statement" in lines[0]


def test_new_decision_repeating_past_mistake_is_flagged(tmp_path):
    from nova.core import Nova
    from nova.seed import seed as seed_fn
    from tests.conftest import make_nova, make_settings
    nova = make_nova(make_settings(tmp_path))
    seed_fn(nova, use_llm=False)
    r = nova.ingest("Orion sync. We decided to drop websocket reconnect retries to a fixed 1 second interval to make the map "
                    "feel snappier. The tracking gateway is timing out again under load.",
                    overrides={"title": "Orion Sync - Map", "project": "Orion", "doc_date": "2026-12-18"})
    assert r["discoveries"] >= 2
    found = {d["t_source_title"] for d in discovery.list_discoveries(nova) if d["g_source_id"] == r["source_id"]}
    assert any("Beacon Push Gateway" in t for t in found) and any("Atlas Telemetry" in t for t in found)


def test_binary_formats_and_reversal_discovery(seeded):
    kinds = {r["filename"].rsplit(".", 1)[-1]: r for r in seeded.db.all("SELECT filename, kind, project, doc_date FROM sources")}
    assert {"pdf", "docx", "vtt", "eml"} <= set(kinds)
    assert kinds["eml"]["kind"] == "email" and kinds["eml"]["project"] == "Orion"
    assert kinds["pdf"]["doc_date"] == "2024-09-12" and kinds["docx"]["project"] == "Beacon"
    assert seeded.db.scalar("SELECT COUNT(*) FROM documents") == 3  # originals of pdf, docx, eml kept
    rows = seeded.db.all("""SELECT d.explanation, s.title FROM discoveries d JOIN memories t ON t.id=d.target_memory
                            JOIN sources s ON s.id=t.source_id WHERE d.explanation LIKE ?""", ("%explicitly rejected%",))
    assert [r["title"] for r in rows] == ["Map Provider Selection for the Beacon Driver App"]
