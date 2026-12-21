-- NOVA initial schema (SQLite). Idempotent so pre-migration databases upgrade cleanly.
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'document',      -- document | meeting | email | report | note | incident
    project TEXT DEFAULT '',
    team TEXT DEFAULT '',
    authors TEXT DEFAULT '',
    doc_date TEXT DEFAULT '',                    -- ISO date the content refers to
    visibility TEXT NOT NULL DEFAULT 'all',      -- all | team | leadership
    filename TEXT DEFAULT '',
    content TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    summary TEXT DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    series_key TEXT DEFAULT '',                  -- groups versions of the same document
    superseded_by INTEGER REFERENCES sources(id) ON DELETE SET NULL,
    extraction TEXT DEFAULT 'heuristic',         -- heuristic | llm
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS ix_sources_series ON sources(series_key);

CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL,
    heading TEXT DEFAULT '',
    text TEXT NOT NULL,
    embedding BLOB
);
CREATE INDEX IF NOT EXISTS ix_chunks_source ON chunks(source_id);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    text, heading, content='chunks', content_rowid='id', tokenize='porter unicode61'
);
CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
  INSERT INTO chunks_fts(rowid, text, heading) VALUES (new.id, new.text, new.heading);
END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
  INSERT INTO chunks_fts(chunks_fts, rowid, text, heading) VALUES ('delete', old.id, old.text, old.heading);
END;

-- Knowledge units: decisions, issues, solutions, lessons, events, facts, actions
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    chunk_id INTEGER REFERENCES chunks(id) ON DELETE SET NULL,
    type TEXT NOT NULL,
    title TEXT NOT NULL,
    statement TEXT NOT NULL,
    rationale TEXT DEFAULT '',
    evidence TEXT NOT NULL,                      -- verbatim quote from the source
    mem_date TEXT DEFAULT '',
    project TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'current',      -- current | superseded
    superseded_by INTEGER REFERENCES memories(id) ON DELETE SET NULL,
    confidence REAL DEFAULT 0.6,
    origin TEXT DEFAULT 'heuristic',
    access_count INTEGER NOT NULL DEFAULT 0,
    last_accessed TEXT,
    embedding BLOB,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS ix_memories_source ON memories(source_id);
CREATE INDEX IF NOT EXISTS ix_memories_type ON memories(type);

CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
    title, statement, rationale, content='memories', content_rowid='id', tokenize='porter unicode61'
);
CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
  INSERT INTO memories_fts(rowid, title, statement, rationale) VALUES (new.id, new.title, new.statement, new.rationale);
END;
CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
  INSERT INTO memories_fts(memories_fts, rowid, title, statement, rationale) VALUES ('delete', old.id, old.title, old.statement, old.rationale);
END;

CREATE TABLE IF NOT EXISTS entities (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    norm TEXT NOT NULL UNIQUE,
    type TEXT NOT NULL DEFAULT 'topic'           -- person | project | team | technology | org | topic
);
CREATE TABLE IF NOT EXISTS mentions (
    entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    memory_id INTEGER REFERENCES memories(id) ON DELETE CASCADE,
    count INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS ix_mentions_entity ON mentions(entity_id);
CREATE INDEX IF NOT EXISTS ix_mentions_source ON mentions(source_id);
CREATE INDEX IF NOT EXISTS ix_mentions_memory ON mentions(memory_id);

-- Typed relations between memories (supersedes, contradicts, resolves, related)
CREATE TABLE IF NOT EXISTS links (
    id INTEGER PRIMARY KEY,
    from_memory INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    to_memory INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    relation TEXT NOT NULL,
    score REAL DEFAULT 0,
    detail TEXT DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'open',         -- open | confirmed | dismissed
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(from_memory, to_memory, relation)
);

-- Forgotten Knowledge Discovery results
CREATE TABLE IF NOT EXISTS discoveries (
    id INTEGER PRIMARY KEY,
    trigger_kind TEXT NOT NULL,                  -- ingest | radar
    trigger_memory INTEGER REFERENCES memories(id) ON DELETE CASCADE,
    trigger_text TEXT DEFAULT '',
    target_memory INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,                          -- past_solution | past_decision | recurring_issue | lesson
    score REAL NOT NULL,
    signals TEXT NOT NULL,                       -- JSON breakdown of the evidence
    explanation TEXT NOT NULL,
    ai_explanation TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'new',          -- new | useful | dismissed
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    payload TEXT DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS query_log (
    id INTEGER PRIMARY KEY,
    query TEXT NOT NULL,
    mode TEXT NOT NULL,
    top_score REAL DEFAULT 0,
    answered INTEGER DEFAULT 1,
    grounding REAL DEFAULT 0,
    latency_ms INTEGER DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS llm_usage (
    id INTEGER PRIMARY KEY,
    purpose TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_tokens INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0,
    cost REAL DEFAULT 0,
    cost_source TEXT DEFAULT 'estimate',
    cached INTEGER DEFAULT 0,
    ok INTEGER DEFAULT 1,
    error TEXT DEFAULT '',
    latency_ms INTEGER DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS llm_cache (
    key TEXT PRIMARY KEY,
    response TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
