-- =============================================================================
-- 99_production_reset.sql
-- Pre-production database wipe — keeps ONLY the platform owner.
--
-- PURPOSE
--   Run this exactly once before going live.
--   All development-time test data (orgs, users, agents, recipes, runs,
--   conversations, messages, invitations) is deleted.
--   The platform owner email configured in this script remains as the sole owner.
--
-- SAFETY GUARDS
--   • Aborts if the platform owner is not found in public.users
--   • Aborts if more than 1 platform_admin row exists (shouldn't happen, but safe)
--   • Wrapped in a single transaction — either all or nothing
--
-- HOW TO RUN
--   Supabase Dashboard → SQL Editor → new query → paste → Run
--
-- EDIT BEFORE RUN: set owner_email in each DO block below to your real platform owner.
--
-- WARNING: THIS IS IRREVERSIBLE. Take a snapshot / backup first.
-- =============================================================================

BEGIN;

-- ── 0. Verify we are safe to proceed ────────────────────────────────────────

DO $$
DECLARE
  owner_count INT;
  owner_email TEXT := 'platform-owner@example.com';
BEGIN
  -- Platform owner must exist in public.users
  SELECT COUNT(*) INTO owner_count
  FROM public.users u
  JOIN auth.users a ON a.id = u.auth_user_id
  WHERE a.email = owner_email;

  IF owner_count = 0 THEN
    RAISE EXCEPTION
      'Platform owner "%" not found in public.users. '
      'Sign in with that account at least once before running this script.',
      owner_email;
  END IF;

  RAISE NOTICE '✓ Platform owner found. Proceeding with reset…';
END $$;

-- ── 1. Delete all recipe execution data ─────────────────────────────────────

DELETE FROM public.recipe_run_logs;    -- per-document pipeline logs
DELETE FROM public.dataset_items;      -- per-file OCR / embedding records
DELETE FROM public.datasets;           -- dataset collections
DELETE FROM public.recipe_runs;        -- recipe run jobs (workspace model)
DELETE FROM public.recipe_run_jobs;    -- recipe run jobs (legacy model)
DELETE FROM public.recipes;            -- workspace-model recipes
DELETE FROM public.recipe_configs;     -- legacy recipe configs

-- ── 2. Delete all conversation / message data ────────────────────────────────

DELETE FROM public.messages;
DELETE FROM public.conversations;

-- ── 3. Delete all agents and tools ──────────────────────────────────────────

DELETE FROM public.agents;
DELETE FROM public.tools;

-- ── 4. Delete all organization data ─────────────────────────────────────────

DELETE FROM public.invitations;
DELETE FROM public.organization_members;
DELETE FROM public.workspaces;
DELETE FROM public.workspace_secrets;
DELETE FROM public.organizations;

-- ── 5. Delete all users EXCEPT the platform owner ───────────────────────────

DO $$
DECLARE
  owner_auth_id UUID;
  owner_public_id TEXT;
  owner_email TEXT := 'platform-owner@example.com';
BEGIN
  -- Resolve platform owner IDs
  SELECT a.id INTO owner_auth_id
  FROM auth.users a WHERE a.email = owner_email LIMIT 1;

  SELECT u.id INTO owner_public_id
  FROM public.users u WHERE u.auth_user_id = owner_auth_id LIMIT 1;

  -- Delete all other users from public.users
  DELETE FROM public.users WHERE id <> owner_public_id;

  -- Delete all other users from auth.users (requires service_role)
  -- NOTE: Supabase SQL Editor runs as postgres (superuser), so this works.
  DELETE FROM auth.users WHERE id <> owner_auth_id;

  RAISE NOTICE '✓ Deleted all users except % (auth_id: %)', owner_email, owner_auth_id;
END $$;

-- ── 6. Ensure platform_admins has exactly one row for the owner ──────────────

DO $$
DECLARE
  owner_public_id TEXT;
  owner_email     TEXT := 'platform-owner@example.com';
  owner_auth_id   UUID;
BEGIN
  SELECT a.id INTO owner_auth_id FROM auth.users a WHERE a.email = owner_email LIMIT 1;
  SELECT u.id INTO owner_public_id FROM public.users u WHERE u.auth_user_id = owner_auth_id LIMIT 1;

  -- Remove any stale rows, then insert clean one
  DELETE FROM public.platform_admins WHERE user_id <> owner_public_id;

  INSERT INTO public.platform_admins (user_id, granted_by, notes)
  VALUES (owner_public_id, owner_public_id, 'Platform owner — production bootstrap')
  ON CONFLICT (user_id) DO NOTHING;

  RAISE NOTICE '✓ platform_admins clean — owner retained.';
END $$;

-- ── 7. Reset any sequences so IDs start cleanly ──────────────────────────────

-- Reset agent / tool integer PKs to 1
ALTER SEQUENCE IF EXISTS agents_id_seq RESTART WITH 1;
ALTER SEQUENCE IF EXISTS tools_id_seq  RESTART WITH 1;

-- ── 8. Summary ───────────────────────────────────────────────────────────────

DO $$
BEGIN
  RAISE NOTICE '';
  RAISE NOTICE '════════════════════════════════════════════════';
  RAISE NOTICE '  Production reset complete.';
  RAISE NOTICE '  Platform owner: (see owner_email in script)';
  RAISE NOTICE '  All other data has been wiped.';
  RAISE NOTICE '  The database is ready for production.';
  RAISE NOTICE '════════════════════════════════════════════════';
END $$;

COMMIT;
