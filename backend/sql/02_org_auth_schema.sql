-- =============================================================================
-- Agentic AI Platform — Organizations & Auth Schema
-- File: 02_org_auth_schema.sql
-- Run AFTER 01_supabase_full_schema.sql (supabase_full_schema.sql).
-- Idempotent — safe to re-run.
-- =============================================================================

-- =============================================================================
-- Pre-flight guard: verify supabase_full_schema.sql was run first
-- =============================================================================
do $$
begin
    if not exists (
        select 1 from information_schema.tables
        where table_schema = 'public' and table_name = 'workspaces'
    ) then
        raise exception
            'Pre-flight failed: run supabase_full_schema.sql first. '
            'The "workspaces" table does not exist yet.';
    end if;
end;
$$;

-- =============================================================================
-- Required extensions
-- =============================================================================
create extension if not exists "pgcrypto";

-- =============================================================================
-- generate_hex_id()
-- Returns a 24-character lowercase hex string — MongoDB ObjectID style.
-- Used as the default PK generator for all new tables in this project.
-- Example output: "67a08e9ec289f1ca329f66d4"
-- =============================================================================
create or replace function public.generate_hex_id()
returns text
language sql
volatile
as $$
    select encode(gen_random_bytes(12), 'hex');
$$;

comment on function public.generate_hex_id() is
    'Generates a 24-char lowercase hex ID (MongoDB ObjectID style). '
    'Use as the default PK value for text-PK tables.';


-- =============================================================================
-- Table A: organizations
-- The top-level tenant entity. Each paying customer = one organization.
-- The platform owner (you) creates orgs via the platform_admins interface.
-- Each org gets exactly one workspace (1:1 via workspaces.org_id).
-- =============================================================================
create table if not exists public.organizations (
    id              text        primary key default public.generate_hex_id(),
    name            text        not null,
    slug            text        not null unique,         -- URL-safe identifier, e.g. "acme-corp"
    plan            text        not null default 'free', -- free | pro | enterprise
    is_active       boolean     not null default true,
    settings        jsonb       not null default '{}'::jsonb,  -- org-level feature flags, preferences
    created_by      text,                               -- platform_admins.id who provisioned this org
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now()
);

comment on table  public.organizations              is 'Top-level tenant. One row per customer organization.';
comment on column public.organizations.slug         is 'URL-safe unique identifier (e.g. "acme-corp"). Used for routing.';
comment on column public.organizations.plan         is 'free | pro | enterprise — controls feature gating.';
comment on column public.organizations.settings     is 'JSON config for org-level settings: allowed_models, max_agents, etc.';
comment on column public.organizations.created_by   is 'platform_admins.id (the platform owner who provisioned this org).';

create index if not exists idx_organizations_slug      on public.organizations(slug);
create index if not exists idx_organizations_plan      on public.organizations(plan);
create index if not exists idx_organizations_is_active on public.organizations(is_active);


-- =============================================================================
-- Table B: users
-- Public user profile table. Mirrors auth.users (managed by Supabase Auth).
-- Supabase Auth handles password hashing, OAuth tokens, and JWT issuance.
-- We only store presentational/business data here.
-- =============================================================================
create table if not exists public.users (
    id              text        primary key default public.generate_hex_id(),
    auth_user_id    uuid        unique references auth.users(id) on delete cascade,
    email           text        not null unique,
    display_name    text,
    avatar_url      text,
    last_active_at  timestamptz,
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now()
);

comment on table  public.users                  is 'Public user profile. Linked 1:1 to auth.users via auth_user_id.';
comment on column public.users.id               is '24-char hex ID used across all business tables (created_by, etc.).';
comment on column public.users.auth_user_id     is 'auth.users UUID — the Supabase Auth identity.';
comment on column public.users.email            is 'Kept in sync with auth.users.email via trigger.';
comment on column public.users.last_active_at   is 'Updated on each authenticated API call. Useful for billing/audit.';

create index if not exists idx_users_auth_user_id on public.users(auth_user_id);
create index if not exists idx_users_email        on public.users(email);


-- =============================================================================
-- Table C: platform_admins
-- Platform-level super admins — the company owners/engineers who manage
-- the entire SaaS product. Can view/edit ALL organizations.
-- Completely separate from org-level admin role.
-- =============================================================================
create table if not exists public.platform_admins (
    id              text        primary key default public.generate_hex_id(),
    user_id         text        not null unique references public.users(id) on delete cascade,
    access_level    text        not null default 'admin',   -- owner | admin
    granted_by      text        references public.platform_admins(id) on delete set null,
    created_at      timestamptz not null default now()
);

comment on table  public.platform_admins                is 'Platform-level super admins. Can access all orgs. Separate from org admins.';
comment on column public.platform_admins.access_level   is 'owner (you) | admin (your team). Owner can grant/revoke admin access.';
comment on column public.platform_admins.granted_by     is 'Who granted this platform admin access (null for the first owner).';

create index if not exists idx_platform_admins_user_id on public.platform_admins(user_id);


-- =============================================================================
-- Table D: organization_members
-- Maps users to organizations with a role.
-- Roles within an org:
--   admin  — can invite users, remove members, manage org resources
--   member — can use all platform features within the org
-- Platform owners are tracked in platform_admins, not here.
-- =============================================================================
create table if not exists public.organization_members (
    id              text        primary key default public.generate_hex_id(),
    org_id          text        not null references public.organizations(id) on delete cascade,
    user_id         text        not null references public.users(id) on delete cascade,
    role            text        not null default 'member',   -- admin | member
    invited_by      text        references public.users(id) on delete set null,
    status          text        not null default 'active',   -- active | suspended
    joined_at       timestamptz not null default now(),
    created_at      timestamptz not null default now(),
    constraint uq_org_members_user unique (org_id, user_id)
);

comment on table  public.organization_members           is 'User ↔ org mapping with role. One user can belong to multiple orgs.';
comment on column public.organization_members.role      is 'admin (can invite/remove) | member (regular user).';
comment on column public.organization_members.invited_by is 'The org admin user.id who sent the invitation.';
comment on column public.organization_members.status    is 'active | suspended. Suspended users cannot access the org.';

create index if not exists idx_org_members_org_id    on public.organization_members(org_id);
create index if not exists idx_org_members_user_id   on public.organization_members(user_id);
create index if not exists idx_org_members_role      on public.organization_members(role);
create index if not exists idx_org_members_status    on public.organization_members(status);


-- =============================================================================
-- Table E: invitations
-- Pending email invitations to join an organization.
-- The token is a one-time-use random hex string sent via email link.
-- =============================================================================
create table if not exists public.invitations (
    id              text        primary key default public.generate_hex_id(),
    org_id          text        not null references public.organizations(id) on delete cascade,
    email           text        not null,                    -- invitee email (may not be a user yet)
    role            text        not null default 'member',   -- role they'll receive on acceptance
    invited_by      text        not null references public.users(id) on delete cascade,
    token           text        not null unique default public.generate_hex_id(),  -- email link token
    expires_at      timestamptz not null default (now() + interval '7 days'),
    accepted_at     timestamptz,                             -- null = pending
    created_at      timestamptz not null default now(),
    constraint uq_invitations_org_email unique (org_id, email)
);

comment on table  public.invitations                is 'Pending email invitations. Token is included in the invite link URL.';
comment on column public.invitations.token          is '24-char hex one-time token embedded in the invite email link.';
comment on column public.invitations.expires_at     is 'Invitations expire after 7 days by default.';
comment on column public.invitations.accepted_at    is 'Null if pending. Set when the invitee clicks the link and signs up.';

create index if not exists idx_invitations_org_id     on public.invitations(org_id);
create index if not exists idx_invitations_email      on public.invitations(email);
create index if not exists idx_invitations_token      on public.invitations(token);
create index if not exists idx_invitations_expires_at on public.invitations(expires_at);


-- =============================================================================
-- Link workspaces → organizations
-- Each organization gets exactly one workspace. This column connects them.
-- =============================================================================
alter table public.workspaces
    add column if not exists org_id text references public.organizations(id) on delete set null;

comment on column public.workspaces.org_id is 'FK to organizations. 1 org = 1 workspace.';

create index if not exists idx_workspaces_org_id on public.workspaces(org_id);


-- =============================================================================
-- updated_at auto-trigger for new tables
-- =============================================================================
do $$
declare
    t text;
begin
    foreach t in array array['organizations', 'users'] loop
        execute format(
            'drop trigger if exists trg_%s_updated_at on public.%s;
             create trigger trg_%s_updated_at
             before update on public.%s
             for each row execute function public.set_updated_at();',
            t, t, t, t
        );
    end loop;
end;
$$;


-- =============================================================================
-- Auth Trigger: auto-create public.users profile on Supabase Auth sign-up
-- Fires whenever a new row is inserted into auth.users (sign-up or OAuth).
-- Extracts display_name and avatar_url from Google OAuth metadata automatically.
-- =============================================================================
create or replace function public.handle_new_auth_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
    insert into public.users (
        auth_user_id,
        email,
        display_name,
        avatar_url
    )
    values (
        new.id,
        new.email,
        -- Google OAuth sends full_name; email/password sends nothing — fall back to email prefix
        coalesce(
            new.raw_user_meta_data->>'full_name',
            new.raw_user_meta_data->>'name',
            split_part(new.email, '@', 1)
        ),
        new.raw_user_meta_data->>'avatar_url'
    )
    on conflict (auth_user_id) do update
        set
            email        = excluded.email,
            display_name = coalesce(excluded.display_name, public.users.display_name),
            avatar_url   = coalesce(excluded.avatar_url, public.users.avatar_url),
            updated_at   = now();
    return new;
end;
$$;

comment on function public.handle_new_auth_user() is
    'Fired after every auth.users INSERT. Creates or updates the public.users '
    'profile row. Handles both email/password and Google OAuth sign-up.';

-- Drop and recreate to ensure the latest version is attached
drop trigger if exists trg_on_auth_user_created on auth.users;
create trigger trg_on_auth_user_created
    after insert on auth.users
    for each row execute function public.handle_new_auth_user();


-- =============================================================================
-- Seed: Default Organization
-- Matches the existing default workspace. Run once, safe to re-run.
-- After running this, link the default workspace:
--   UPDATE public.workspaces
--   SET org_id = '000000000000000000000001'
--   WHERE id = '00000000-0000-0000-0000-000000000001';
-- =============================================================================
insert into public.organizations (id, name, slug, plan, is_active, created_at, updated_at)
values (
    '000000000000000000000001',
    'Default Organization',
    'default-org',
    'pro',
    true,
    now(),
    now()
)
on conflict (id) do nothing;

-- Link default workspace to default org
update public.workspaces
    set org_id = '000000000000000000000001'
    where id   = '00000000-0000-0000-0000-000000000001'
      and org_id is null;
