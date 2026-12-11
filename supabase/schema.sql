-- ============================================================================
-- Backyard Sports — Supabase Auth, Profiles & Daily Play Tracking Schema
-- Paste this entire file into Supabase -> SQL Editor -> New Query -> Run
-- ============================================================================

-- 1. User Profiles (remembers Unit Size, Display Name, Theme & Saved Sport Filters across devices)
create table if not exists public.profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  username text,
  unit_size numeric,
  theme text not null default 'light',
  saved_filters jsonb,
  updated_at timestamptz not null default now()
);

alter table public.profiles add column if not exists saved_filters jsonb;

alter table public.profiles enable row level security;

drop policy if exists "Users can view own profile" on public.profiles;
create policy "Users can view own profile"
  on public.profiles for select
  using (auth.uid() = id);

drop policy if exists "Users can insert own profile" on public.profiles;
create policy "Users can insert own profile"
  on public.profiles for insert
  with check (auth.uid() = id);

drop policy if exists "Users can update own profile" on public.profiles;
create policy "Users can update own profile"
  on public.profiles for update
  using (auth.uid() = id);

-- Automatically create a profile row when a new user signs up
create or replace function public.handle_new_backyard_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  insert into public.profiles (id, username)
  values (
    new.id,
    coalesce(
      new.raw_user_meta_data ->> 'username',
      new.raw_user_meta_data ->> 'full_name',
      split_part(new.email, '@', 1)
    )
  )
  on conflict (id) do nothing;
  return new;
end;
$$;

drop trigger if exists on_auth_user_created_backyard on auth.users;
create trigger on_auth_user_created_backyard
  after insert on auth.users
  for each row execute procedure public.handle_new_backyard_user();

-- 2. Tracked Plays & Cross-Sport Parlays (auto-synced & auto-graded daily)
create table if not exists public.tracked_plays (
  id text not null,
  user_id uuid not null references auth.users(id) on delete cascade,
  sport text not null default 'NHL',
  game_id text not null,
  date text not null,
  matchup text not null,
  market text not null,
  side_label text not null,
  odds integer,
  model_prob numeric,
  units numeric not null default 1,
  status text not null default 'PENDING',
  legs jsonb,
  actual_summary text,
  auto_graded boolean not null default false,
  manual_override boolean not null default false,
  added_at timestamptz not null default now(),
  primary key (user_id, id)
);

create index if not exists idx_tracked_plays_user_date
  on public.tracked_plays (user_id, date desc, added_at desc);

alter table public.tracked_plays enable row level security;

drop policy if exists "Users can view own plays" on public.tracked_plays;
create policy "Users can view own plays"
  on public.tracked_plays for select
  using (auth.uid() = user_id);

drop policy if exists "Users can insert own plays" on public.tracked_plays;
create policy "Users can insert own plays"
  on public.tracked_plays for insert
  with check (auth.uid() = user_id);

drop policy if exists "Users can update own plays" on public.tracked_plays;
create policy "Users can update own plays"
  on public.tracked_plays for update
  using (auth.uid() = user_id);

drop policy if exists "Users can delete own plays" on public.tracked_plays;
create policy "Users can delete own plays"
  on public.tracked_plays for delete
  using (auth.uid() = user_id);
