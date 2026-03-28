-- Run this in Supabase SQL editor before executing recipe runs.

create table if not exists public.recipe_runs (
  id bigserial primary key,
  recipe_id bigint not null,
  run_id text not null unique,
  recipe_name text,
  recipe_type text,
  created_at timestamptz default now()
);

create table if not exists public.recipe_stage_logs (
  id bigserial primary key,
  run_id text not null,
  stage text not null,
  status text not null,
  details jsonb default '{}'::jsonb,
  created_at timestamptz default now()
);

create table if not exists public.recipe_document_logs (
  id bigserial primary key,
  run_id text not null,
  dataset_key text not null,
  document_id text not null,
  document_name text,
  stage text not null,
  status text not null,
  details jsonb default '{}'::jsonb,
  created_at timestamptz default now()
);

create table if not exists public.recipe_ocr_data (
  id bigserial primary key,
  run_id text not null,
  dataset_key text not null,
  document_id text not null,
  document_name text,
  text text,
  created_at timestamptz default now()
);

create table if not exists public.recipe_metadata_data (
  id bigserial primary key,
  run_id text not null,
  dataset_key text not null,
  document_id text not null,
  document_name text,
  metadata_json jsonb default '{}'::jsonb,
  created_at timestamptz default now()
);
