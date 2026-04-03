-- OCR + embedding payloads for each recipe run (cloud-friendly; no app-server disk).
-- Run in Supabase SQL editor once.

CREATE TABLE IF NOT EXISTS public.recipe_run_artifacts (
  id             BIGSERIAL PRIMARY KEY,
  run_id         TEXT NOT NULL,
  recipe_id      BIGINT NOT NULL,
  document_id    TEXT NOT NULL,
  artifact_type  TEXT NOT NULL CHECK (artifact_type IN ('ocr', 'embeddings')),
  payload        JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT recipe_run_artifacts_run_doc_type_key UNIQUE (run_id, document_id, artifact_type)
);

CREATE INDEX IF NOT EXISTS recipe_run_artifacts_run_type_idx
  ON public.recipe_run_artifacts (run_id, artifact_type);

COMMENT ON TABLE public.recipe_run_artifacts IS
  'Per-run OCR chunk JSON (artifact_type=ocr) and embedding JSON (artifact_type=embeddings), keyed by document_id.';