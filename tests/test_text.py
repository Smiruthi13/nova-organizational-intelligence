from nova.text import chunk_text, extract_metadata, fts_query, fuzzy_contains, series_key, split_sentences


def test_front_matter_metadata():
    meta, body = extract_metadata("---\ntitle: Plan\nproject: Orion\ndate: 2026-01-02\n---\n# Plan\nHello world.")
    assert (meta.title, meta.project, meta.doc_date) == ("Plan", "Orion", "2026-01-02")
    assert body.startswith("# Plan")


def test_email_headers_metadata():
    meta, body = extract_metadata("From: Ann\nSubject: Vendor choice\nDate: 2025-09-03\n\nWe decided to use SNS.")
    assert meta.title == "Vendor choice" and meta.authors == "Ann" and meta.kind == "email"
    assert body == "We decided to use SNS."


def test_series_key_ignores_version_words():
    assert series_key("Security Policy v2 (draft)") == series_key("Security Policy")


def test_chunking_respects_headings_and_size():
    body = "# A\n" + ("Sentence one is here. " * 60) + "\n\n# B\nShort section."
    chunks = chunk_text(body, target=400)
    assert len(chunks) >= 3 and chunks[-1].heading == "B"
    assert all(len(c.text) < 700 for c in chunks)


def test_sentence_split_and_fts_query():
    assert len(split_sentences("We fixed it. Then we shipped, e.g. today. Done!")) == 3
    q = fts_query('what "is" the API limit?')
    assert '"api"' in q and '"is"' not in q


def test_fuzzy_contains():
    assert fuzzy_contains("The root cause was pool exhaustion in PgBouncer.", "root cause was pool exhaustion") == 1.0
    assert fuzzy_contains("The root cause was pool exhaustion.", "completely unrelated invented sentence here") < 0.2
