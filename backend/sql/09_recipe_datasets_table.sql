-- ============================================================
-- 09_recipe_datasets_table.sql
-- Creates the recipe_datasets table used to persist dataset
-- records from recipe runs. Run once in the Supabase SQL editor.
-- ============================================================

CREATE TABLE IF NOT EXISTS public.recipe_datasets (
    dataset_key   TEXT PRIMARY KEY,          -- 24-char hex (token_hex(12))
    dataset_name  TEXT NOT NULL,             -- human-readable name given by user
    run_id        TEXT NOT NULL,             -- last recipe_run that wrote this dataset
    recipe_id     INTEGER NOT NULL,          -- references recipe_configs.id
    source_type   TEXT NOT NULL DEFAULT 'google_drive',
    source_link   TEXT NOT NULL DEFAULT '',  -- e.g. Google Drive folder link
    file_count    INTEGER NOT NULL DEFAULT 0,
    collection_name TEXT NOT NULL DEFAULT '',-- Qdrant collection
    vector_name   TEXT NOT NULL DEFAULT '',  -- named vector inside the collection
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Unique index on dataset_name so upsert-on-conflict works
CREATE UNIQUE INDEX IF NOT EXISTS recipe_datasets_name_idx
    ON public.recipe_datasets (dataset_name);

-- Basic RLS: service_role has full access; no public reads (datasets are internal)
ALTER TABLE public.recipe_datasets ENABLE ROW LEVEL SECURITY;

-- Allow the service_role (backend) to do anything
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename  = 'recipe_datasets'
          AND policyname = 'service_role_full_access'
    ) THEN
        CREATE POLICY service_role_full_access ON public.recipe_datasets
            FOR ALL
            TO service_role
            USING (true)
            WITH CHECK (true);
    END IF;
END $$;
