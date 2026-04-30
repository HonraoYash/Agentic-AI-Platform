ALTER TABLE messages
  ADD COLUMN IF NOT EXISTS langsmith_run_id VARCHAR(64);
