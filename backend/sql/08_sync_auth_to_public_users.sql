-- =============================================================================
-- Agentic AI Platform — Sync auth.users → public.users
-- File: 08_sync_auth_to_public_users.sql
--
-- Run this in Supabase SQL Editor when public.users is empty / out of sync.
-- It copies every existing auth.users row into public.users (safe to re-run).
--
-- After running this, run 06_bootstrap_platform_owner.sql to make yourself
-- platform owner.
-- =============================================================================

-- ── 1. Sync all existing auth users into public.users ─────────────────────────
INSERT INTO public.users (auth_user_id, email, display_name, avatar_url, created_at, updated_at)
SELECT
    au.id                                                           AS auth_user_id,
    au.email                                                        AS email,
    COALESCE(
        au.raw_user_meta_data->>'display_name',
        au.raw_user_meta_data->>'full_name',
        au.raw_user_meta_data->>'name',
        SPLIT_PART(au.email, '@', 1)
    )                                                               AS display_name,
    au.raw_user_meta_data->>'avatar_url'                            AS avatar_url,
    au.created_at,
    NOW()
FROM auth.users au
WHERE au.email IS NOT NULL           -- skip service accounts without an email
ON CONFLICT (auth_user_id) DO UPDATE
    SET
        email        = EXCLUDED.email,
        display_name = COALESCE(EXCLUDED.display_name, public.users.display_name),
        avatar_url   = COALESCE(EXCLUDED.avatar_url,   public.users.avatar_url),
        updated_at   = NOW();

-- ── 2. Add RLS policy so authenticated users can upsert their OWN profile ─────
--    This allows the frontend self-healing code in AuthContext to work.
DROP POLICY IF EXISTS allow_user_upsert_own_profile ON public.users;
CREATE POLICY allow_user_upsert_own_profile ON public.users
    AS PERMISSIVE
    FOR ALL                          -- INSERT + UPDATE + SELECT
    TO authenticated
    USING     (auth_user_id = auth.uid())
    WITH CHECK (auth_user_id = auth.uid());

-- ── 3. Show what was synced ────────────────────────────────────────────────────
SELECT
    u.id            AS hex_id,
    u.email,
    u.display_name,
    u.created_at,
    au.email_confirmed_at IS NOT NULL AS email_confirmed
FROM public.users u
JOIN auth.users   au ON au.id = u.auth_user_id
ORDER BY u.created_at DESC;
