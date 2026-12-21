-- Original uploaded files (persistent document storage).
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    content_type TEXT NOT NULL DEFAULT 'application/octet-stream',
    size INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    backend TEXT NOT NULL DEFAULT 'db',          -- db | supabase
    path TEXT DEFAULT '',                        -- object path for external storage
    data BLOB,                                   -- bytes when backend = 'db'
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS ix_documents_source ON documents(source_id);
CREATE INDEX IF NOT EXISTS ix_llm_usage_created ON llm_usage(created_at);
CREATE INDEX IF NOT EXISTS ix_discoveries_status ON discoveries(status);
CREATE INDEX IF NOT EXISTS ix_links_relation ON links(relation);
