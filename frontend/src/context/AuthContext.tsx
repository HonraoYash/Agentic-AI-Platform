import { createContext, useContext, useEffect, useState, useCallback, useRef } from 'react';
import type { ReactNode } from 'react';
import type { User, Session } from '@supabase/supabase-js';
import { supabase } from '../lib/supabase';

// Hard upper bound so the spinner never shows more than this many ms
const MAX_LOAD_MS = 8000;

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

  // Track the latest user ID we started a fetch for — discard stale results
  const fetchForRef = useRef<string | null>(null);
  // Once we've done a full profile load, never flash the loading spinner again
  // (covers TOKEN_REFRESHED, USER_UPDATED, tab-refocus SIGNED_IN broadcast events, etc.)
  const hasLoadedOnce = useRef(false);

  const fetchProfile = useCallback(async (user: User): Promise<void> => {
    const thisUserId = user.id;
    fetchForRef.current = thisUserId;

    // Safety net: always unblock loading after MAX_LOAD_MS even if queries hang
    const safetyTimer = setTimeout(() => {
      setState((prev) => prev.loading ? { ...prev, loading: false } : prev);
    }, MAX_LOAD_MS);

    try {
      // ── Step 1: resolve or create public.users row ──────────────────────────
      let { data: profileData } = await supabase
        .from('users')
        .select('id, auth_user_id, email, display_name, avatar_url')
        .eq('auth_user_id', user.id)
        .maybeSingle();

      // Self-heal: create the row if the DB trigger missed it on sign-up
      if (!profileData) {
        const { data: inserted } = await supabase
          .from('users')
          .upsert({
            auth_user_id: user.id,
            email: user.email ?? '',
            display_name:
              (user.user_metadata?.display_name as string | undefined) ??
              (user.user_metadata?.full_name  as string | undefined) ??
              user.email?.split('@')[0] ?? 'User',
            avatar_url: (user.user_metadata?.avatar_url as string | undefined) ?? null,
          }, { onConflict: 'auth_user_id' })
          .select('id, auth_user_id, email, display_name, avatar_url')
          .maybeSingle();
        profileData = inserted;
      }

      // If still null (RLS blocking everything), degrade gracefully — user is still authenticated
      if (fetchForRef.current !== thisUserId) return; // stale, a newer call is in flight

      const profile: UserProfile | null = profileData
        ? {
            id:          profileData.id,
            authUserId:  profileData.auth_user_id,
            email:       profileData.email,
            displayName: profileData.display_name,
            avatarUrl:   profileData.avatar_url,
          }
        : null;

      // ── Steps 2 & 3: memberships + platform-admin check (parallel) ──────────
      const userId = profileData?.id ?? null;
      const [memberResult, adminResult] = await Promise.all([
        userId
          ? supabase
              .from('organization_members')
              .select('org_id, role, organizations(name)')
              .eq('user_id', userId)
              .eq('status', 'active')
          : Promise.resolve({ data: [] }),
        userId
          ? supabase
              .from('platform_admins')
              .select('id')
              .eq('user_id', userId)
              .maybeSingle()
          : Promise.resolve({ data: null }),
      ]);

      if (fetchForRef.current !== thisUserId) return; // stale

      const memberships: OrgMembership[] = ((memberResult.data ?? []) as {
        org_id: string;
        role: string;
        organizations: { name: string } | { name: string }[] | null;
      }[]).map((m) => {
        const org = Array.isArray(m.organizations) ? m.organizations[0] : m.organizations;
        return { orgId: m.org_id, orgName: org?.name ?? '', role: m.role as 'admin' | 'member' };
      });

      setState((prev) => ({
        ...prev,
        user,
        profile,
        memberships,
        isPlatformAdmin: !!adminResult.data,
        loading: false,
      }));
    } catch (err) {
      console.error('fetchProfile error:', err);
      if (fetchForRef.current === thisUserId) {
        setState((prev) => ({ ...prev, loading: false }));
      }
    } finally {
      clearTimeout(safetyTimer);
      // Mark loaded so future auth events (tab-refocus token refreshes, etc.)
      // never trigger the loading spinner again
      hasLoadedOnce.current = true;
    }
  }, []);

  useEffect(() => {
    // onAuthStateChange fires immediately with the stored session (INITIAL_SESSION event),
    // so this is the single source of truth — no separate getSession() needed.
    const { data: { subscription } } = supabase.auth.onAuthStateChange(
      (_event, session) => {
        if (session?.user) {
          if (!hasLoadedOnce.current) {
            // Very first load (or after sign-out) — show spinner and fetch full profile.
            setState((prev) => ({ ...prev, user: session.user, session, loading: true }));
            void fetchProfile(session.user);
          } else {
            // Already loaded once — silently update session/user without any loading flash.
            // This covers TOKEN_REFRESHED, USER_UPDATED, cross-tab SIGNED_IN broadcasts,
            // and any other Supabase event that fires when switching back to this tab.
            setState((prev) => ({ ...prev, user: session.user, session }));
          }
        } else {
          // Signed out — reset everything and allow the next sign-in to show the spinner.
          hasLoadedOnce.current = false;
          fetchForRef.current = null;
          setState({
            user: null, session: null, profile: null,
            memberships: [], isPlatformAdmin: false, loading: false,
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
