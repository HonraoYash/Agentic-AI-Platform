-- =============================================================================
-- Agentic AI Platform — storage_files table + RLS Policies (public.* tables)
-- File: 04_storage_and_rls.sql
-- Run AFTER 03_migrations_v2.sql  — paste in Supabase SQL Editor, click Run.
-- Idempotent — safe to re-run.
--
-- NOTE: Storage buckets and storage.objects RLS policies CANNOT be created
-- via the SQL Editor (Supabase restricts ownership of storage.* tables).
-- Those steps are in: 05_storage_dashboard_setup.md
-- This file handles everything that CAN run in the SQL Editor.
-- =============================================================================


-- =============================================================================
-- Pre-flight guard: verify 03_migrations_v2.sql was run first
-- =============================================================================
do $$
begin
    if not exists (
        select 1 from information_schema.columns
        where table_schema = 'public'
          and table_name   = 'agents'
          and column_name  = 'hex_id'
    ) then
        raise exception
            'Pre-flight failed: run 03_migrations_v2.sql first. '
            'The hex_id column on agents does not exist yet.';
    end if;

    if not exists (
        select 1 from information_schema.columns
        where table_schema = 'public'
          and table_name   = 'agents'
          and column_name  = 'org_id'
    ) then
        raise exception
            'Pre-flight failed: run 03_migrations_v2.sql first. '
            'The org_id column on agents does not exist yet.';
    end if;
end;
$$;


-- =============================================================================
-- PART 1: storage_files — metadata tracking table
-- One row per uploaded file. Lives in public schema (we own this table).
-- The FastAPI backend populates this whenever it writes a file to any bucket.
-- Gives us: WHO uploaded, IN WHICH context, org-scoped access, signed URL cache.
-- =============================================================================
create table if not exists public.storage_files (
    id                  text        primary key default public.generate_hex_id(),
    org_id              text        references public.organizations(id) on delete set null,
    uploaded_by         text        references public.users(id) on delete set null,

    -- Context: exactly one of these is set (others null)
    conversation_id     uuid        references public.conversations(id) on delete set null,
    message_id          uuid        references public.messages(id) on delete set null,
    dataset_id          text        references public.datasets(id) on delete set null,
    dataset_item_id     text        references public.dataset_items(id) on delete set null,

    -- Supabase Storage reference
    bucket_name         text        not null,       -- chat-attachments | recipe-documents | avatars
    storage_path        text        not null,       -- full object path inside the bucket
    signed_url          text,                       -- cached signed URL (1-hr TTL, refreshed by backend)
    signed_url_expires  timestamptz,

    -- File metadata
    original_name       text        not null,
    content_type        text,                       -- MIME type
    file_size_bytes     bigint,

    created_at          timestamptz not null default now(),
    constraint uq_storage_files_path unique (bucket_name, storage_path)
);

comment on table  public.storage_files                  is 'Metadata row for every file in Supabase Storage. One row per file.';
comment on column public.storage_files.id               is '24-char hex. Use this as the file identifier in all API responses.';
comment on column public.storage_files.storage_path     is 'Path inside the bucket. Always starts with {org_id}/ for RLS to work.';
comment on column public.storage_files.signed_url       is 'Cached signed URL. FastAPI regenerates this when signed_url_expires < now().';
comment on column public.storage_files.bucket_name      is 'chat-attachments | recipe-documents | avatars';

create index if not exists idx_storage_files_org_id          on public.storage_files(org_id);
create index if not exists idx_storage_files_uploaded_by     on public.storage_files(uploaded_by);
create index if not exists idx_storage_files_conversation_id on public.storage_files(conversation_id);
create index if not exists idx_storage_files_message_id      on public.storage_files(message_id);
create index if not exists idx_storage_files_dataset_item_id on public.storage_files(dataset_item_id);
create index if not exists idx_storage_files_bucket          on public.storage_files(bucket_name);
create index if not exists idx_storage_files_created_at      on public.storage_files(created_at desc);


-- =============================================================================
-- PART 2: Enable Row Level Security on ALL public.* tables
-- (storage.* tables are excluded — they are owned by Supabase internally.
--  Storage bucket policies are set in the Dashboard per 05_storage_dashboard_setup.md)
-- =============================================================================
alter table public.organizations         enable row level security;
alter table public.users                 enable row level security;
alter table public.platform_admins       enable row level security;
alter table public.organization_members  enable row level security;
alter table public.invitations           enable row level security;
alter table public.workspaces            enable row level security;
alter table public.workspace_secrets     enable row level security;
alter table public.agents                enable row level security;
alter table public.tools                 enable row level security;
alter table public.recipes               enable row level security;
alter table public.recipe_runs           enable row level security;
alter table public.datasets              enable row level security;
alter table public.dataset_items         enable row level security;
alter table public.recipe_run_logs       enable row level security;
alter table public.conversations         enable row level security;
alter table public.messages              enable row level security;
alter table public.storage_files         enable row level security;


-- =============================================================================
-- PART 3: Helper functions for RLS policies
-- These are security definer functions — they run with elevated privilege
-- so they can query auth.uid() and cross-table joins safely inside policies.
-- =============================================================================

-- current_user_id(): resolve JWT → public.users hex id
create or replace function public.current_user_id()
returns text
language sql
stable
security definer
set search_path = public
as $$
    select id
    from   public.users
    where  auth_user_id = auth.uid()
    limit  1;
$$;

comment on function public.current_user_id() is
    'Returns public.users.id (24-char hex) for the current JWT user. '
    'Used inside RLS policies to identify the caller without exposing auth internals.';


-- is_platform_admin(): check if caller is in platform_admins
create or replace function public.is_platform_admin()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
    select exists (
        select 1
        from   public.platform_admins pa
        join   public.users u on u.id = pa.user_id
        where  u.auth_user_id = auth.uid()
    );
$$;

comment on function public.is_platform_admin() is
    'Returns true if the JWT caller exists in platform_admins. '
    'Platform admins bypass all org-level RLS restrictions.';


-- current_user_org_ids(): return all org_ids the caller is an active member of
create or replace function public.current_user_org_ids()
returns setof text
language sql
stable
security definer
set search_path = public
as $$
    select om.org_id
    from   public.organization_members om
    join   public.users u on u.id = om.user_id
    where  u.auth_user_id = auth.uid()
      and  om.status = 'active';
$$;

comment on function public.current_user_org_ids() is
    'Returns the set of org_ids where the JWT caller is an active member. '
    'Used in RLS USING clauses for every org-scoped table.';


-- =============================================================================
-- PART 4: RLS Policies — organizations, users, platform_admins, org_members,
--         invitations (tables with custom access patterns)
-- =============================================================================

-- ── organizations ──────────────────────────────────────────────────────────────
drop policy if exists "orgs_service_role_all"   on public.organizations;
drop policy if exists "orgs_platform_admin_all" on public.organizations;
drop policy if exists "orgs_member_select"      on public.organizations;
drop policy if exists "orgs_admin_update"       on public.organizations;

-- Backend (service_role) has full unrestricted access
create policy "orgs_service_role_all"
    on public.organizations for all to service_role using (true);

-- Platform admins can see and edit all organizations
create policy "orgs_platform_admin_all"
    on public.organizations for all to authenticated
    using (public.is_platform_admin());

-- Regular org members can read their own org's row
create policy "orgs_member_select"
    on public.organizations for select to authenticated
    using (id in (select public.current_user_org_ids()));

-- Only org admins can update their org's settings
create policy "orgs_admin_update"
    on public.organizations for update to authenticated
    using (
        id in (
            select om.org_id
            from   public.organization_members om
            join   public.users u on u.id = om.user_id
            where  u.auth_user_id = auth.uid()
              and  om.role = 'admin'
              and  om.status = 'active'
        )
    );


-- ── users ──────────────────────────────────────────────────────────────────────
drop policy if exists "users_service_role_all"  on public.users;
drop policy if exists "users_platform_admin_all" on public.users;
drop policy if exists "users_own_select"        on public.users;
drop policy if exists "users_own_update"        on public.users;
drop policy if exists "users_same_org_select"   on public.users;

create policy "users_service_role_all"
    on public.users for all to service_role using (true);

create policy "users_platform_admin_all"
    on public.users for all to authenticated
    using (public.is_platform_admin());

-- Every authenticated user can always read and update their own profile
create policy "users_own_select"
    on public.users for select to authenticated
    using (auth_user_id = auth.uid());

create policy "users_own_update"
    on public.users for update to authenticated
    using (auth_user_id = auth.uid());

-- Users can see other members of their org (needed for invite UI, user picker, etc.)
create policy "users_same_org_select"
    on public.users for select to authenticated
    using (
        id in (
            select om2.user_id
            from   public.organization_members om2
            where  om2.org_id in (select public.current_user_org_ids())
              and  om2.status = 'active'
        )
    );


-- ── platform_admins ────────────────────────────────────────────────────────────
drop policy if exists "platform_admins_service_role_all"   on public.platform_admins;
drop policy if exists "platform_admins_self_select"        on public.platform_admins;
drop policy if exists "platform_admins_platform_admin_all" on public.platform_admins;

create policy "platform_admins_service_role_all"
    on public.platform_admins for all to service_role using (true);

-- Platform admins can see all other platform admin records (for management UI)
create policy "platform_admins_platform_admin_all"
    on public.platform_admins for all to authenticated
    using (public.is_platform_admin());

-- Any user can check if they themselves are a platform admin
create policy "platform_admins_self_select"
    on public.platform_admins for select to authenticated
    using (user_id = public.current_user_id());


-- ── organization_members ───────────────────────────────────────────────────────
drop policy if exists "org_members_service_role_all"   on public.organization_members;
drop policy if exists "org_members_platform_admin_all" on public.organization_members;
drop policy if exists "org_members_select"             on public.organization_members;
drop policy if exists "org_members_admin_insert"       on public.organization_members;
drop policy if exists "org_members_admin_delete"       on public.organization_members;

create policy "org_members_service_role_all"
    on public.organization_members for all to service_role using (true);

create policy "org_members_platform_admin_all"
    on public.organization_members for all to authenticated
    using (public.is_platform_admin());

-- Members of an org can see the membership list of that org
create policy "org_members_select"
    on public.organization_members for select to authenticated
    using (org_id in (select public.current_user_org_ids()));

-- Only org admins can add new members
create policy "org_members_admin_insert"
    on public.organization_members for insert to authenticated
    with check (
        org_id in (
            select om.org_id from public.organization_members om
            join   public.users u on u.id = om.user_id
            where  u.auth_user_id = auth.uid()
              and  om.role = 'admin' and om.status = 'active'
        )
    );

-- Only org admins can remove members
create policy "org_members_admin_delete"
    on public.organization_members for delete to authenticated
    using (
        org_id in (
            select om.org_id from public.organization_members om
            join   public.users u on u.id = om.user_id
            where  u.auth_user_id = auth.uid()
              and  om.role = 'admin' and om.status = 'active'
        )
    );


-- ── invitations ────────────────────────────────────────────────────────────────
drop policy if exists "invitations_service_role_all"   on public.invitations;
drop policy if exists "invitations_platform_admin_all" on public.invitations;
drop policy if exists "invitations_admin_all"          on public.invitations;
drop policy if exists "invitations_token_select"       on public.invitations;

create policy "invitations_service_role_all"
    on public.invitations for all to service_role using (true);

create policy "invitations_platform_admin_all"
    on public.invitations for all to authenticated
    using (public.is_platform_admin());

-- Org admins can create/view/delete invitations for their org
create policy "invitations_admin_all"
    on public.invitations for all to authenticated
    using (
        org_id in (
            select om.org_id from public.organization_members om
            join   public.users u on u.id = om.user_id
            where  u.auth_user_id = auth.uid()
              and  om.role = 'admin' and om.status = 'active'
        )
    );

-- Anyone (anon or authenticated) can look up a pending non-expired invitation by token.
-- This is required for the "accept invitation" link in the email to work.
create policy "invitations_token_select"
    on public.invitations for select to anon, authenticated
    using (accepted_at is null and expires_at > now());


-- =============================================================================
-- PART 5: Org-scoped RLS — applied uniformly to all remaining business tables
-- Pattern: service_role bypass → platform admin bypass → org member access
-- Tables: workspaces, workspace_secrets, agents, tools, recipes, recipe_runs,
--         datasets, dataset_items, recipe_run_logs, conversations, messages,
--         storage_files
-- =============================================================================
do $$
declare
    tbl text;
begin
    foreach tbl in array array[
        'workspaces',
        'workspace_secrets',
        'agents',
        'tools',
        'recipes',
        'recipe_runs',
        'datasets',
        'dataset_items',
        'recipe_run_logs',
        'conversations',
        'messages',
        'storage_files'
    ] loop

        execute format(
            'drop policy if exists "%1$s_service_role_all" on public.%1$s;
             create policy "%1$s_service_role_all"
                 on public.%1$s for all to service_role using (true);',
            tbl
        );

        execute format(
            'drop policy if exists "%1$s_platform_admin_all" on public.%1$s;
             create policy "%1$s_platform_admin_all"
                 on public.%1$s for all to authenticated
                 using (public.is_platform_admin());',
            tbl
        );

        execute format(
            'drop policy if exists "%1$s_org_select" on public.%1$s;
             create policy "%1$s_org_select"
                 on public.%1$s for select to authenticated
                 using (org_id in (select public.current_user_org_ids()));',
            tbl
        );

        execute format(
            'drop policy if exists "%1$s_org_insert" on public.%1$s;
             create policy "%1$s_org_insert"
                 on public.%1$s for insert to authenticated
                 with check (org_id in (select public.current_user_org_ids()));',
            tbl
        );

        execute format(
            'drop policy if exists "%1$s_org_update" on public.%1$s;
             create policy "%1$s_org_update"
                 on public.%1$s for update to authenticated
                 using (org_id in (select public.current_user_org_ids()));',
            tbl
        );

        execute format(
            'drop policy if exists "%1$s_org_delete" on public.%1$s;
             create policy "%1$s_org_delete"
                 on public.%1$s for delete to authenticated
                 using (org_id in (select public.current_user_org_ids()));',
            tbl
        );
    end loop;
end;
$$;


-- =============================================================================
-- Summary: Entity → Hex ID reference
-- ─────────────────────────────────────────────────────────────────────────────
-- Entity          | PK type    | Hex ID               | Notes
-- ─────────────────────────────────────────────────────────────────────────────
-- organizations   | text       | IS the PK            | 24-char hex
-- users           | text       | IS the PK            | 24-char hex
-- platform_admins | text       | IS the PK            | 24-char hex
-- org_members     | text       | IS the PK            | 24-char hex
-- invitations     | text       | IS the PK            | 24-char hex
-- storage_files   | text       | IS the PK            | 24-char hex
-- datasets        | text       | IS the PK            | 24-char hex (pre-existing)
-- dataset_items   | text       | IS the PK            | 24-char hex (pre-existing)
-- ─────────────────────────────────────────────────────────────────────────────
-- workspaces      | uuid       | hex_id column        | Added by 03_migrations_v2
-- recipes         | uuid       | hex_id column        | Added by 03_migrations_v2
-- recipe_runs     | uuid       | hex_id column        | Added by 03_migrations_v2
-- recipe_run_logs | uuid       | hex_id column        | Added by 03_migrations_v2
-- conversations   | uuid       | hex_id column        | Added by 03_migrations_v2
-- messages        | uuid       | hex_id column        | Added by 03_migrations_v2
-- workspace_secs  | uuid       | hex_id column        | Added by 03_migrations_v2
-- ─────────────────────────────────────────────────────────────────────────────
-- agents          | bigserial  | hex_id column        | Int PK kept for API compat
-- tools           | bigserial  | hex_id column        | Int PK kept for API compat
-- =============================================================================
