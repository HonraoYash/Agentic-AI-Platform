-- =============================================================================
-- Agentic AI Platform — Migrations V2: Hex IDs + Org Wiring
-- File: 03_migrations_v2.sql
-- Run AFTER 02_org_auth_schema.sql.
-- Idempotent — safe to re-run.
--
-- What this file does:
--   1. Adds hex_id (24-char hex) to every existing table so EVERY entity in
--      the system is referenceable by a human-readable hex identifier.
--   2. Backfills hex_id for all existing rows.
--   3. Adds org_id (FK → organizations) to all tables for strict data isolation.
--   4. Adds created_by (FK → users.id) to key tables for full audit trail.
--   5. Adds user context to conversations and messages.
--   6. Adds updated_by to mutable entities.
-- =============================================================================


-- =============================================================================
-- Pre-flight guard: verify 02_org_auth_schema.sql was run first
-- =============================================================================
do $$
begin
    if not exists (
        select 1 from information_schema.tables
        where table_schema = 'public' and table_name = 'organizations'
    ) then
        raise exception
            'Pre-flight failed: run 02_org_auth_schema.sql first. '
            'The "organizations" table does not exist yet.';
    end if;
    if not exists (
        select 1 from information_schema.routines
        where routine_schema = 'public' and routine_name = 'generate_hex_id'
    ) then
        raise exception
            'Pre-flight failed: run 02_org_auth_schema.sql first. '
            'The generate_hex_id() function does not exist yet.';
    end if;
end;
$$;

-- =============================================================================
-- SECTION 1 — Hex IDs
-- Every entity must be identifiable by a 24-char hex string.
-- Tables already using hex text PKs: datasets, dataset_items — skip those.
-- Tables with UUID or bigserial PKs get a hex_id column + unique index.
-- The hex_id is the external-facing identifier (use it in URLs, logs, APIs).
-- =============================================================================

-- workspaces (UUID PK → add hex_id)
alter table public.workspaces
    add column if not exists hex_id text unique default public.generate_hex_id();

-- recipes (UUID PK → add hex_id)
alter table public.recipes
    add column if not exists hex_id text unique default public.generate_hex_id();

-- recipe_runs (UUID PK → add hex_id)
alter table public.recipe_runs
    add column if not exists hex_id text unique default public.generate_hex_id();

-- recipe_run_logs (UUID PK → add hex_id)
alter table public.recipe_run_logs
    add column if not exists hex_id text unique default public.generate_hex_id();

-- agents (bigserial int PK → add hex_id)
alter table public.agents
    add column if not exists hex_id text unique default public.generate_hex_id();

-- tools (bigserial int PK → add hex_id)
alter table public.tools
    add column if not exists hex_id text unique default public.generate_hex_id();

-- conversations (UUID PK → add hex_id)
alter table public.conversations
    add column if not exists hex_id text unique default public.generate_hex_id();

-- messages (UUID PK → add hex_id)
alter table public.messages
    add column if not exists hex_id text unique default public.generate_hex_id();

-- workspace_secrets (UUID PK → add hex_id)
alter table public.workspace_secrets
    add column if not exists hex_id text unique default public.generate_hex_id();

-- Backfill: ensure existing rows with NULL hex_id get one
-- (The DEFAULT only fires for new inserts; rows that existed before need this.)
update public.workspaces         set hex_id = public.generate_hex_id() where hex_id is null;
update public.recipes             set hex_id = public.generate_hex_id() where hex_id is null;
update public.recipe_runs         set hex_id = public.generate_hex_id() where hex_id is null;
update public.recipe_run_logs     set hex_id = public.generate_hex_id() where hex_id is null;
update public.agents              set hex_id = public.generate_hex_id() where hex_id is null;
update public.tools               set hex_id = public.generate_hex_id() where hex_id is null;
update public.conversations       set hex_id = public.generate_hex_id() where hex_id is null;
update public.messages            set hex_id = public.generate_hex_id() where hex_id is null;
update public.workspace_secrets   set hex_id = public.generate_hex_id() where hex_id is null;

-- Indexes for hex_id lookups
create index if not exists idx_workspaces_hex_id       on public.workspaces(hex_id);
create index if not exists idx_recipes_hex_id          on public.recipes(hex_id);
create index if not exists idx_recipe_runs_hex_id      on public.recipe_runs(hex_id);
create index if not exists idx_recipe_run_logs_hex_id  on public.recipe_run_logs(hex_id);
create index if not exists idx_agents_hex_id           on public.agents(hex_id);
create index if not exists idx_tools_hex_id            on public.tools(hex_id);
create index if not exists idx_conversations_hex_id    on public.conversations(hex_id);
create index if not exists idx_messages_hex_id         on public.messages(hex_id);
create index if not exists idx_workspace_secrets_hex_id on public.workspace_secrets(hex_id);


-- =============================================================================
-- SECTION 2 — org_id wiring
-- Every table gets an org_id column pointing to organizations.id.
-- This is the primary data isolation boundary.
-- Initially nullable to avoid breaking existing data; tighten via NOT NULL
-- constraint after backfilling in production.
-- =============================================================================

-- workspace_secrets
alter table public.workspace_secrets
    add column if not exists org_id text references public.organizations(id) on delete set null;

-- recipes
alter table public.recipes
    add column if not exists org_id text references public.organizations(id) on delete set null;

-- recipe_runs
alter table public.recipe_runs
    add column if not exists org_id text references public.organizations(id) on delete set null;

-- datasets
alter table public.datasets
    add column if not exists org_id text references public.organizations(id) on delete set null;

-- dataset_items
alter table public.dataset_items
    add column if not exists org_id text references public.organizations(id) on delete set null;

-- recipe_run_logs
alter table public.recipe_run_logs
    add column if not exists org_id text references public.organizations(id) on delete set null;

-- agents
alter table public.agents
    add column if not exists org_id text references public.organizations(id) on delete set null;

-- tools
alter table public.tools
    add column if not exists org_id text references public.organizations(id) on delete set null;

-- conversations
alter table public.conversations
    add column if not exists org_id text references public.organizations(id) on delete set null;

-- messages
alter table public.messages
    add column if not exists org_id text references public.organizations(id) on delete set null;

-- Backfill org_id for existing rows using the default org
-- Remove this UPDATE if you intend to keep rows unassigned until proper auth is wired.
update public.workspace_secrets  set org_id = '000000000000000000000001' where org_id is null;
update public.recipes             set org_id = '000000000000000000000001' where org_id is null;
update public.recipe_runs         set org_id = '000000000000000000000001' where org_id is null;
update public.datasets            set org_id = '000000000000000000000001' where org_id is null;
update public.dataset_items       set org_id = '000000000000000000000001' where org_id is null;
update public.recipe_run_logs     set org_id = '000000000000000000000001' where org_id is null;
update public.agents              set org_id = '000000000000000000000001' where org_id is null;
update public.tools               set org_id = '000000000000000000000001' where org_id is null;
update public.conversations       set org_id = '000000000000000000000001' where org_id is null;
update public.messages            set org_id = '000000000000000000000001' where org_id is null;

-- Indexes for org_id on tables that don't already have them
create index if not exists idx_ws_secrets_org_id     on public.workspace_secrets(org_id);
create index if not exists idx_recipes_org_id        on public.recipes(org_id);
create index if not exists idx_recipe_runs_org_id    on public.recipe_runs(org_id);
create index if not exists idx_datasets_org_id       on public.datasets(org_id);
create index if not exists idx_dataset_items_org_id  on public.dataset_items(org_id);
create index if not exists idx_run_logs_org_id       on public.recipe_run_logs(org_id);
create index if not exists idx_agents_org_id         on public.agents(org_id);
create index if not exists idx_tools_org_id          on public.tools(org_id);
create index if not exists idx_conversations_org_id  on public.conversations(org_id);
create index if not exists idx_messages_org_id       on public.messages(org_id);


-- =============================================================================
-- SECTION 3 — created_by: who created each entity
-- References public.users.id (24-char hex).
-- Nullable while auth is not yet enforced on all routes.
-- =============================================================================

-- agents — who created this agent config
alter table public.agents
    add column if not exists created_by text references public.users(id) on delete set null;

-- agents — who last modified this agent config
alter table public.agents
    add column if not exists updated_by text references public.users(id) on delete set null;

-- tools — who created this tool
alter table public.tools
    add column if not exists created_by text references public.users(id) on delete set null;

-- tools — who last modified this tool
alter table public.tools
    add column if not exists updated_by text references public.users(id) on delete set null;

-- recipes — who created this pipeline blueprint
alter table public.recipes
    add column if not exists created_by text references public.users(id) on delete set null;

-- recipes — who last modified
alter table public.recipes
    add column if not exists updated_by text references public.users(id) on delete set null;

-- recipe_runs — who triggered this run (null = api/schedule)
alter table public.recipe_runs
    add column if not exists triggered_by_user text references public.users(id) on delete set null;

-- datasets — who initiated dataset creation
alter table public.datasets
    add column if not exists created_by text references public.users(id) on delete set null;

-- workspace_secrets — who stored this secret
alter table public.workspace_secrets
    add column if not exists created_by text references public.users(id) on delete set null;

-- Indexes for created_by lookups (useful for "show me what user X created")
create index if not exists idx_agents_created_by        on public.agents(created_by);
create index if not exists idx_tools_created_by         on public.tools(created_by);
create index if not exists idx_recipes_created_by       on public.recipes(created_by);
create index if not exists idx_datasets_created_by      on public.datasets(created_by);


-- =============================================================================
-- SECTION 4 — User context in conversations and messages
-- Tracks which user started a conversation and who sent each message.
-- =============================================================================

-- conversations — which user started this thread
alter table public.conversations
    add column if not exists started_by text references public.users(id) on delete set null;

-- messages — which user sent this message
-- (role = 'user' or 'assistant', but we also want the actual authenticated user id)
alter table public.messages
    add column if not exists sent_by text references public.users(id) on delete set null;

-- messages — attachments: list of storage_files.id hex values pushed in this message
alter table public.messages
    add column if not exists attachment_ids jsonb not null default '[]'::jsonb;

comment on column public.conversations.started_by is 'users.id of the person who initiated this chat thread.';
comment on column public.messages.sent_by         is 'users.id of the authenticated user (null for assistant messages).';
comment on column public.messages.attachment_ids  is 'JSON array of storage_files.id hex values attached to this message.';

create index if not exists idx_conversations_started_by on public.conversations(started_by);
create index if not exists idx_messages_sent_by         on public.messages(sent_by);


-- =============================================================================
-- SECTION 5 — Comments describing the new columns on existing tables
-- =============================================================================
comment on column public.workspaces.hex_id         is '24-char hex ID for external references. Do NOT use the UUID in URLs.';
comment on column public.agents.hex_id             is '24-char hex ID. Use this in frontend URLs instead of the integer PK.';
comment on column public.agents.org_id             is 'Owning organization. Agents are strictly isolated between orgs.';
comment on column public.agents.created_by         is 'users.id of the person who created this agent.';
comment on column public.tools.hex_id              is '24-char hex ID. Use this in frontend URLs instead of the integer PK.';
comment on column public.tools.org_id              is 'Owning organization. Tools are strictly isolated between orgs.';
comment on column public.tools.created_by          is 'users.id of the person who created this tool.';
comment on column public.recipes.hex_id            is '24-char hex ID for recipe references.';
comment on column public.recipes.org_id            is 'Owning organization. Recipes are strictly isolated between orgs.';
comment on column public.recipes.created_by        is 'users.id of the recipe designer.';
comment on column public.conversations.hex_id      is '24-char hex ID for conversation references.';
comment on column public.conversations.org_id      is 'Owning organization. Conversations are strictly isolated between orgs.';
comment on column public.messages.hex_id           is '24-char hex ID for individual message references.';
comment on column public.messages.org_id           is 'Owning organization. Denormalized from conversations for fast RLS checks.';
