import { createContext, useContext, useEffect, useState, useCallback, useRef } from 'react';
import type { ReactNode } from 'react';
import type { User, Session } from '@supabase/supabase-js';
import { supabase } from '../lib/supabase';

// ─── Types ────────────────────────────────────────────────────────────────────

export interface UserProfile {
  id: string;           // 24-char hex (public.users PK)
  authUserId: string;   // UUID from auth.users
  email: string;
  displayName: string | null;
  avatarUrl: string | null;
}

export interface OrgMembership {
  orgId: string;
  orgName: string;
  role: 'admin' | 'member';
}

interface AuthState {
  user: User | null;
  session: Session | null;
  profile: UserProfile | null;
  memberships: OrgMembership[];
  isPlatformAdmin: boolean;
  loading: boolean;
}

interface AuthContextValue extends AuthState {
  signInWithEmail: (email: string, password: string) => Promise<{ error: string | null }>;
  signInWithGoogle: () => Promise<{ error: string | null }>;
  signUpWithInvite: (email: string, password: string, displayName: string, inviteToken: string) => Promise<{ error: string | null }>;
  signOut: () => Promise<void>;
  refreshProfile: () => Promise<void>;
}

// ─── Context ──────────────────────────────────────────────────────────────────

const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>');
  return ctx;
}

// ─── Provider ─────────────────────────────────────────────────────────────────

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({
    user: null,
    session: null,
    profile: null,
    memberships: [],
    isPlatformAdmin: false,
    loading: true,
  });

  // Prevent concurrent fetchProfile calls (e.g. onAuthStateChange + getSession race)
  const fetchingRef = useRef(false);

  const fetchProfile = useCallback(async (user: User): Promise<void> => {
    if (fetchingRef.current) return;
    fetchingRef.current = true;

    try {
      // 1. Get public.users profile row
      const { data: profileData, error: profileErr } = await supabase
        .from('users')
        .select('id, auth_user_id, email, display_name, avatar_url')
        .eq('auth_user_id', user.id)
        .maybeSingle();             // maybeSingle() returns null instead of throwing when no row

      if (profileErr) {
        console.error('fetchProfile: users query error', profileErr.message);
      }

      // Profile row might not exist yet if the trigger ran before the SQL schema was set up.
      // Gracefully degrade — the user is still authenticated.
      const profile: UserProfile | null = profileData
        ? {
            id: profileData.id,
            authUserId: profileData.auth_user_id,
            email: profileData.email,
            displayName: profileData.display_name,
            avatarUrl: profileData.avatar_url,
          }
        : null;

      // If profile row is missing, create it now (trigger may have failed on sign-up)
      if (!profileData && !profileErr) {
        const { data: inserted } = await supabase
          .from('users')
          .upsert({
            auth_user_id: user.id,
            email: user.email ?? '',
            display_name:
              (user.user_metadata?.display_name as string | undefined) ??
              (user.user_metadata?.full_name as string | undefined) ??
              user.email?.split('@')[0] ??
              'User',
            avatar_url: (user.user_metadata?.avatar_url as string | undefined) ?? null,
          }, { onConflict: 'auth_user_id' })
          .select('id, auth_user_id, email, display_name, avatar_url')
          .maybeSingle();

        if (inserted) {
          setState((prev) => ({
            ...prev,
            user,
            profile: {
              id: inserted.id,
              authUserId: inserted.auth_user_id,
              email: inserted.email,
              displayName: inserted.display_name,
              avatarUrl: inserted.avatar_url,
            },
            memberships: [],
            isPlatformAdmin: false,
            loading: false,
          }));
          return;
        }
      }

      // 2. Get org memberships (only if we have a profile id)
      let memberships: OrgMembership[] = [];
      if (profileData?.id) {
        const { data: memberData } = await supabase
          .from('organization_members')
          .select('org_id, role, organizations(name)')
          .eq('user_id', profileData.id)
          .eq('status', 'active');

        memberships = (memberData ?? []).map((m: {
          org_id: string;
          role: string;
          organizations: { name: string } | { name: string }[] | null;
        }) => {
          const orgEntry = Array.isArray(m.organizations) ? m.organizations[0] : m.organizations;
          return {
            orgId: m.org_id,
            orgName: orgEntry?.name ?? '',
            role: m.role as 'admin' | 'member',
          };
        });
      }

      // 3. Check platform admin status
      let isPlatformAdmin = false;
      if (profileData?.id) {
        const { data: adminData } = await supabase
          .from('platform_admins')
          .select('id')
          .eq('user_id', profileData.id)
          .maybeSingle();
        isPlatformAdmin = !!adminData;
      }

      setState((prev) => ({
        ...prev,
        user,
        profile,
        memberships,
        isPlatformAdmin,
        loading: false,   // ← Always reached, no more infinite spinner
      }));
    } catch (err) {
      console.error('fetchProfile: unexpected error', err);
      // Always unblock loading even on unexpected errors
      setState((prev) => ({ ...prev, loading: false }));
    } finally {
      fetchingRef.current = false;
    }
  }, []);

  useEffect(() => {
    let initialized = false;

    // Supabase fires onAuthStateChange immediately with the current session,
    // so we use it as the single source of truth and skip a separate getSession call.
    const { data: { subscription } } = supabase.auth.onAuthStateChange(
      async (_event, session) => {
        if (session?.user) {
          // Only update user/session here; let fetchProfile set loading: false
          if (!initialized) {
            initialized = true;
            setState((prev) => ({ ...prev, user: session.user, session, loading: true }));
          } else {
            setState((prev) => ({ ...prev, user: session.user, session }));
          }
          await fetchProfile(session.user);
        } else {
          // Signed out
          initialized = true;
          setState({
            user: null,
            session: null,
            profile: null,
            memberships: [],
            isPlatformAdmin: false,
            loading: false,
          });
        }
      }
    );

    return () => subscription.unsubscribe();
  }, [fetchProfile]);

  // ── Auth actions ─────────────────────────────────────────────────────────────

  const signInWithEmail = async (email: string, password: string) => {
    const { error } = await supabase.auth.signInWithPassword({ email, password });
    return { error: error?.message ?? null };
  };

  const signInWithGoogle = async () => {
    const { error } = await supabase.auth.signInWithOAuth({
      provider: 'google',
      options: {
        redirectTo: `${window.location.origin}/auth/callback`,
        queryParams: { prompt: 'select_account' },
      },
    });
    return { error: error?.message ?? null };
  };

  const signUpWithInvite = async (
    email: string,
    password: string,
    displayName: string,
    inviteToken: string
  ) => {
    const { error: signUpError } = await supabase.auth.signUp({
      email,
      password,
      options: {
        data: { display_name: displayName, full_name: displayName },
        emailRedirectTo: `${window.location.origin}/auth/callback`,
      },
    });
    if (signUpError) return { error: signUpError.message };

    // Accept invite via backend (creates org_member row) — only for invited users
    if (inviteToken) {
      try {
        const apiBase = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000/api/v1';
        const res = await fetch(`${apiBase}/invitations/accept`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ token: inviteToken, email }),
        });
        if (!res.ok) {
          const body = await res.json() as { detail?: string };
          return { error: body.detail ?? 'Failed to accept invitation' };
        }
      } catch {
        return { error: 'Could not reach the server to accept the invitation.' };
      }
    }

    return { error: null };
  };

  const signOut = async () => {
    await supabase.auth.signOut();
  };

  const refreshProfile = async () => {
    if (state.user) await fetchProfile(state.user);
  };

  return (
    <AuthContext.Provider
      value={{
        ...state,
        signInWithEmail,
        signInWithGoogle,
        signUpWithInvite,
        signOut,
        refreshProfile,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}
