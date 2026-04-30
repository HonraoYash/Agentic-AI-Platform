-- Optional JSON capabilities for agent tools (param inference, image tools, etc.)
ALTER TABLE tools
  ADD COLUMN IF NOT EXISTS capabilities JSONB DEFAULT '{}'::jsonb;
