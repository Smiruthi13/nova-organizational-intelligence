-- Conversations belong to an anonymous browser id so public-demo visitors do not see each other's questions.
ALTER TABLE conversations ADD COLUMN client_id TEXT NOT NULL DEFAULT '';
CREATE INDEX IF NOT EXISTS ix_conversations_client ON conversations(client_id);
