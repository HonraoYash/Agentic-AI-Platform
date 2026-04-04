-- Optional per-message agent trace for chat (assistant messages only).
ALTER TABLE messages ADD COLUMN IF NOT EXISTS trace_json JSONB;
