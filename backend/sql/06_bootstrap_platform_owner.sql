-- =============================================================================
-- Bootstrap: Designate the Platform Owner
-- File: 06_bootstrap_platform_owner.sql
--
-- Run this ONCE in Supabase SQL Editor after signing up with the SAME email you
-- set below (edit v_email before running — do not commit your real address to a public repo).
--
-- What this does:
--   1. Auto-syncs your auth.users row into public.users if missing
--   2. Inserts you into platform_admins as 'owner'
--   3. Links you to the default organization as admin
--
-- Safe to re-run (uses ON CONFLICT DO NOTHING / DO UPDATE).
-- =============================================================================

DO $$
DECLARE
    v_auth_id   uuid;
    v_user_id   text;
    v_org_id    text := '000000000000000000000001';
    v_email     text := 'platform-owner@example.com';
BEGIN
    -- ── Step 1: Ensure the auth user exists ────────────────────────────────
    SELECT id INTO v_auth_id
    FROM   auth.users
    WHERE  email = v_email
    LIMIT  1;

    IF v_auth_id IS NULL THEN
        RAISE EXCEPTION
            'No Supabase Auth account found for "%". '
            'Sign up at the app first, confirm the email, then re-run this script.',
            v_email;
    END IF;

    -- ── Step 2: Sync into public.users if the row is missing ───────────────
    INSERT INTO public.users (auth_user_id, email, display_name, avatar_url)
    SELECT
        au.id,
        au.email,
        COALESCE(
            au.raw_user_meta_data->>'display_name',
            au.raw_user_meta_data->>'full_name',
            au.raw_user_meta_data->>'name',
            SPLIT_PART(au.email, '@', 1)
        ),
        au.raw_user_meta_data->>'avatar_url'
    FROM auth.users au
    WHERE au.id = v_auth_id
    ON CONFLICT (auth_user_id) DO UPDATE
        SET
            email        = EXCLUDED.email,
            display_name = COALESCE(EXCLUDED.display_name, public.users.display_name),
            updated_at   = NOW();

    -- ── Step 3: Get the public.users hex id ────────────────────────────────
    SELECT id INTO v_user_id
    FROM   public.users
    WHERE  auth_user_id = v_auth_id;

    -- ── Step 4: Grant platform owner access ────────────────────────────────
    INSERT INTO public.platform_admins (user_id, access_level, granted_by)
    VALUES (v_user_id, 'owner', NULL)
    ON CONFLICT (user_id) DO UPDATE
        SET access_level = 'owner';

    -- ── Step 5: Add to default organization as admin ───────────────────────
    INSERT INTO public.organization_members (org_id, user_id, role, status)
    VALUES (v_org_id, v_user_id, 'admin', 'active')
    ON CONFLICT (org_id, user_id) DO UPDATE
        SET role = 'admin', status = 'active';

    RAISE NOTICE 'SUCCESS: % (hex id: %) is now the platform owner.', v_email, v_user_id;
END;
$$;

-- ── Verify ────────────────────────────────────────────────────────────────────
SELECT
    u.id            AS hex_id,
    u.email,
    u.display_name,
    pa.access_level AS platform_role,
    om.role         AS org_role,
    o.name          AS org_name
FROM   public.platform_admins  pa
JOIN   public.users             u  ON u.id    = pa.user_id
LEFT JOIN public.organization_members om ON om.user_id = pa.user_id
LEFT JOIN public.organizations       o  ON o.id       = om.org_id
-- Must match v_email in the block above
WHERE  u.email = 'platform-owner@example.com';
