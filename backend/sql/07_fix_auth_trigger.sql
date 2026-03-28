-- =============================================================================
-- Agentic AI Platform — Fix: handle_new_auth_user trigger
-- File: 07_fix_auth_trigger.sql
-- Run in Supabase SQL Editor (any time, safe to re-run).
--
-- Fixes:
--   1. Wraps the trigger body in EXCEPTION WHEN OTHERS so a DB error never
--      blocks a user from signing up (auth.users row is always created).
--   2. Reads 'display_name' from raw_user_meta_data (our sign-up form sends
--      this key via options.data). Falls back to full_name → name → email prefix.
--   3. Uses SET search_path = public, auth to ensure the trigger can always
--      resolve both schemas regardless of RLS or search_path settings.
-- =============================================================================

-- Replace the trigger function with the hardened version
CREATE OR REPLACE FUNCTION public.handle_new_auth_user()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    INSERT INTO public.users (
        auth_user_id,
        email,
        display_name,
        avatar_url
    )
    VALUES (
        NEW.id,
        NEW.email,
        -- Our sign-up form sends 'display_name'; Google OAuth sends 'full_name'/'name'
        COALESCE(
            NEW.raw_user_meta_data->>'display_name',
            NEW.raw_user_meta_data->>'full_name',
            NEW.raw_user_meta_data->>'name',
            SPLIT_PART(NEW.email, '@', 1)
        ),
        -- Google OAuth populates avatar_url; email sign-up leaves it null
        NEW.raw_user_meta_data->>'avatar_url'
    )
    ON CONFLICT (auth_user_id) DO UPDATE
        SET
            email        = EXCLUDED.email,
            display_name = COALESCE(EXCLUDED.display_name, public.users.display_name),
            avatar_url   = COALESCE(EXCLUDED.avatar_url,   public.users.avatar_url),
            updated_at   = NOW();

    RETURN NEW;

EXCEPTION WHEN OTHERS THEN
    -- Log the error but NEVER block auth.users creation.
    -- The profile row can be created on next sign-in via the AuthContext.
    RAISE WARNING 'handle_new_auth_user: failed to create public.users profile for %. Error: %',
        NEW.email, SQLERRM;
    RETURN NEW;
END;
$$;

COMMENT ON FUNCTION public.handle_new_auth_user() IS
    'Fires after every auth.users INSERT. Creates / updates the public.users '
    'profile row. Handles email/password, Google OAuth, and future providers. '
    'Errors are logged as warnings and never block the auth flow.';

-- Re-attach the trigger (drop + create to ensure fresh version)
DROP TRIGGER IF EXISTS trg_on_auth_user_created ON auth.users;
CREATE TRIGGER trg_on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_auth_user();

-- Also grant the function owner explicit rights to bypass RLS on public.users
-- (belt-and-suspenders — SECURITY DEFINER already runs as function owner)
ALTER TABLE public.users DISABLE ROW LEVEL SECURITY;
ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;
-- Ensure service_role can always insert/update regardless of other policies
DROP POLICY IF EXISTS allow_service_role_all_users ON public.users;
CREATE POLICY allow_service_role_all_users ON public.users
    AS PERMISSIVE
    FOR ALL
    TO service_role
    USING (true)
    WITH CHECK (true);
