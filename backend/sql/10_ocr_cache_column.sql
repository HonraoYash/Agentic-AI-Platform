-- ============================================================
-- 10_ocr_cache_column.sql
-- Creates all recipe logging tables (if they don't exist yet)
-- and adds the OCR cache column to recipe_ocr_data.
--
-- Run once in the Supabase SQL editor.
-- ============================================================

-- Core recipe run registry (Supabase-side mirror of the SQLite run_id)
CREATE TABLE IF NOT EXISTS public.recipe_runs (
  id         BIGSERIAL PRIMARY KEY,
  recipe_id  BIGINT NOT NULL,
  run_id     TEXT NOT NULL UNIQUE,
  recipe_name TEXT,
  recipe_type TEXT,
  created_at  TIMESTAMPTZ DEFAULT NOW()
);

-- Per-stage log entries
CREATE TABLE IF NOT EXISTS public.recipe_stage_logs (
  id         BIGSERIAL PRIMARY KEY,
  run_id     TEXT NOT NULL,
  stage      TEXT NOT NULL,
  status     TEXT NOT NULL,
  details    JSONB DEFAULT '{}'::JSONB,
  created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Per-document log entries
CREATE TABLE IF NOT EXISTS public.recipe_document_logs (
  id            BIGSERIAL PRIMARY KEY,
  run_id        TEXT NOT NULL,
  dataset_key   TEXT NOT NULL,
  document_id   TEXT NOT NULL,
  document_name TEXT,
  stage         TEXT NOT NULL,
  status        TEXT NOT NULL,
  details       JSONB DEFAULT '{}'::JSONB,
  created_at    TIMESTAMPTZ DEFAULT NOW()
);

-- OCR text store  ← main table this migration targets
CREATE TABLE IF NOT EXISTS public.recipe_ocr_data (
  id            BIGSERIAL PRIMARY KEY,
  run_id        TEXT NOT NULL,
  dataset_key   TEXT NOT NULL,
  document_id   TEXT NOT NULL,
  document_name TEXT,
  file_id       TEXT,          -- stable Google Drive file ID (OCR cache key)
  text          TEXT,
  created_at    TIMESTAMPTZ DEFAULT NOW()
);

-- Unique index on file_id for upsert-based OCR caching
CREATE UNIQUE INDEX IF NOT EXISTS recipe_ocr_data_file_id_idx
    ON public.recipe_ocr_data (file_id)
    WHERE file_id IS NOT NULL;

-- Metadata extraction store
CREATE TABLE IF NOT EXISTS public.recipe_metadata_data (
  id            BIGSERIAL PRIMARY KEY,
  run_id        TEXT NOT NULL,
  dataset_key   TEXT NOT NULL,
  document_id   TEXT NOT NULL,
  document_name TEXT,
  metadata_json JSONB DEFAULT '{}'::JSONB,
  created_at    TIMESTAMPTZ DEFAULT NOW()
);

-- Dataset registry (for cross-run deduplication)
CREATE TABLE IF NOT EXISTS public.recipe_datasets (
  dataset_key     TEXT PRIMARY KEY,
  dataset_name    TEXT NOT NULL,
  run_id          TEXT NOT NULL,
  recipe_id       INTEGER NOT NULL,
  source_type     TEXT NOT NULL DEFAULT 'google_drive',
  source_link     TEXT NOT NULL DEFAULT '',
  file_count      INTEGER NOT NULL DEFAULT 0,
  collection_name TEXT NOT NULL DEFAULT '',
  vector_name     TEXT NOT NULL DEFAULT '',
  created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS recipe_datasets_name_idx
    ON public.recipe_datasets (dataset_name);

-- If the file_id column already exists from a previous partial run, this is a no-op
ALTER TABLE public.recipe_ocr_data
    ADD COLUMN IF NOT EXISTS file_id TEXT;
