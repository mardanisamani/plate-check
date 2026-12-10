-- Plate Check: "What's good here tonight?"
create table if not exists public.tonight_dishes (
  id uuid primary key default gen_random_uuid(),
  name text not null check (char_length(btrim(name)) between 2 and 60),
  photo_path text,
  added_by uuid not null default auth.uid() references auth.users(id) on delete cascade,
  hidden boolean not null default false,
  created_at timestamptz not null default now()
);
create unique index if not exists tonight_dishes_name on public.tonight_dishes (lower(btrim(name)));

create table if not exists public.tonight_votes (
  dish_id uuid not null references public.tonight_dishes(id) on delete cascade,
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  good boolean not null,
  created_at timestamptz not null default now(),
  primary key (dish_id, user_id)
);

alter table public.tonight_dishes enable row level security;
alter table public.tonight_votes enable row level security;

revoke all on public.tonight_dishes, public.tonight_votes from anon, authenticated;
grant select on public.tonight_dishes to anon, authenticated;
grant insert (name, photo_path) on public.tonight_dishes to authenticated;
grant select, insert, update on public.tonight_votes to authenticated;

drop policy if exists "Everyone sees visible dishes" on public.tonight_dishes;
create policy "Everyone sees visible dishes" on public.tonight_dishes
  for select to anon, authenticated using (not hidden);
drop policy if exists "Guests add dishes as themselves" on public.tonight_dishes;
create policy "Guests add dishes as themselves" on public.tonight_dishes
  for insert to authenticated with check (
    added_by = (select auth.uid()) and not hidden
    and (photo_path is null or split_part(photo_path, '/', 1) = (select auth.uid())::text)
  );

drop policy if exists "Guests see their own votes" on public.tonight_votes;
create policy "Guests see their own votes" on public.tonight_votes
  for select to authenticated using (user_id = (select auth.uid()));
drop policy if exists "Guests cast their own votes" on public.tonight_votes;
create policy "Guests cast their own votes" on public.tonight_votes
  for insert to authenticated with check (user_id = (select auth.uid()));
drop policy if exists "Guests change their own votes" on public.tonight_votes;
create policy "Guests change their own votes" on public.tonight_votes
  for update to authenticated using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

-- Totals only: nobody can see how another guest voted.
create or replace function public.tonight_board()
returns table (id uuid, name text, photo_path text, good bigint, skip bigint)
language sql stable security definer set search_path = '' as $$
  select d.id, d.name, d.photo_path,
         count(*) filter (where v.good), count(*) filter (where not v.good)
  from public.tonight_dishes d
  left join public.tonight_votes v on v.dish_id = d.id
  where not d.hidden
  group by d.id
  order by (count(*) filter (where v.good) + 1.0) / (count(v.good) + 2.0) desc,
           count(v.good) desc, d.created_at
$$;
revoke all on function public.tonight_board() from public;
grant execute on function public.tonight_board() to anon, authenticated;

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('tonight-photos', 'tonight-photos', true, 2097152, array['image/jpeg'])
on conflict (id) do update set public = excluded.public,
  file_size_limit = excluded.file_size_limit, allowed_mime_types = excluded.allowed_mime_types;

drop policy if exists "Guests upload dish photos to their folder" on storage.objects;
create policy "Guests upload dish photos to their folder" on storage.objects
  for insert to authenticated with check (
    bucket_id = 'tonight-photos'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  );

-- Scores from 1 to 5. Early Good / Skip votes count as 4 and 2.
alter table public.tonight_votes add column if not exists score smallint check (score between 1 and 5);
alter table public.tonight_votes alter column good drop not null;

-- Ranked by average, with a small pull toward 3 so one vote can't beat many.
create or replace function public.tonight_scores()
returns table (id uuid, name text, photo_path text, votes bigint, average numeric)
language sql stable security definer set search_path = '' as $$
  with s as (
    select v.dish_id, coalesce(v.score, case when v.good then 4 else 2 end) as score
    from public.tonight_votes v
  )
  select d.id, d.name, d.photo_path, count(s.score), round(avg(s.score), 1)
  from public.tonight_dishes d
  left join s on s.dish_id = d.id
  where not d.hidden
  group by d.id
  order by (coalesce(sum(s.score), 0) + 6.0) / (count(s.score) + 2) desc,
           count(s.score) desc, d.created_at
$$;
revoke all on function public.tonight_scores() from public;
grant execute on function public.tonight_scores() to anon, authenticated;

-- Owner-only menu, and comments that only the owner can read.
create table if not exists public.tonight_owners (
  user_id uuid primary key references auth.users(id) on delete cascade
);
alter table public.tonight_owners enable row level security;
revoke all on public.tonight_owners from anon, authenticated;

create or replace function public.tonight_is_owner()
returns boolean language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.tonight_owners where user_id = auth.uid())
$$;
revoke all on function public.tonight_is_owner() from public, anon;
grant execute on function public.tonight_is_owner() to authenticated;

-- Make yourself the owner (run once in the SQL editor with your own email):
-- insert into public.tonight_owners (user_id) select id from auth.users where email = 'you@example.com';

alter table public.tonight_votes add column if not exists comment text
  check (char_length(comment) <= 300);
drop policy if exists "Owner reads every score and comment" on public.tonight_votes;
create policy "Owner reads every score and comment" on public.tonight_votes
  for select to authenticated using ((select public.tonight_is_owner()));

drop policy if exists "Guests add dishes as themselves" on public.tonight_dishes;
drop policy if exists "Owner adds dishes" on public.tonight_dishes;
create policy "Owner adds dishes" on public.tonight_dishes
  for insert to authenticated with check ((select public.tonight_is_owner()));
drop policy if exists "Owner sees hidden dishes" on public.tonight_dishes;
create policy "Owner sees hidden dishes" on public.tonight_dishes
  for select to authenticated using ((select public.tonight_is_owner()));
drop policy if exists "Owner hides dishes" on public.tonight_dishes;
create policy "Owner hides dishes" on public.tonight_dishes
  for update to authenticated using ((select public.tonight_is_owner()))
  with check ((select public.tonight_is_owner()));
grant update (hidden) on public.tonight_dishes to authenticated;

drop policy if exists "Guests upload dish photos to their folder" on storage.objects;
drop policy if exists "Owner uploads dish photos" on storage.objects;
create policy "Owner uploads dish photos" on storage.objects
  for insert to authenticated with check (
    bucket_id = 'tonight-photos'
    and (storage.foldername(name))[1] = (select auth.uid())::text
    and (select public.tonight_is_owner())
  );

-- Happy comments (score 4 or 5) can show on the big screen, without saying who wrote them.
-- "shared" is only set when the guest was told so. Low scores always stay private.
alter table public.tonight_votes add column if not exists shared boolean not null default false;

create or replace function public.tonight_praise()
returns table (name text, score smallint, comment text)
language sql stable security definer set search_path = '' as $$
  select d.name, v.score, v.comment
  from public.tonight_votes v join public.tonight_dishes d on d.id = v.dish_id
  where v.shared and v.score >= 4 and btrim(v.comment) <> '' and not d.hidden
  order by v.created_at desc limit 5
$$;
revoke all on function public.tonight_praise() from public;
grant execute on function public.tonight_praise() to anon, authenticated;

-- Lets the owner take a comment off the big screen.
create or replace function public.tonight_unshare(p_dish uuid, p_user uuid)
returns void language plpgsql security definer set search_path = '' as $$
begin
  if not public.tonight_is_owner() then raise exception 'Owner only' using errcode = '42501'; end if;
  update public.tonight_votes set shared = false where dish_id = p_dish and user_id = p_user;
end $$;
revoke all on function public.tonight_unshare(uuid, uuid) from public, anon;
grant execute on function public.tonight_unshare(uuid, uuid) to authenticated;

-- The dish with the most new scores in the last 5 minutes ("On Fire").
create or replace function public.tonight_hot()
returns uuid language sql stable security definer set search_path = '' as $$
  select v.dish_id from public.tonight_votes v
  join public.tonight_dishes d on d.id = v.dish_id and not d.hidden
  where v.created_at > now() - interval '5 minutes'
  group by v.dish_id order by count(*) desc, max(v.created_at) desc limit 1
$$;
revoke all on function public.tonight_hot() from public;
grant execute on function public.tonight_hot() to anon, authenticated;

-- Big-screen comments: happy ones (4 or 5) and the funny "roast corner" (1).
-- Scores of 2 and 3, and anything written as private, never appear here.
create or replace function public.tonight_wall()
returns table (name text, score smallint, comment text)
language sql stable security definer set search_path = '' as $$
  select r.name, r.score, r.comment from (
    select d.name, v.score, v.comment, v.created_at,
           row_number() over (partition by v.score = 1 order by v.created_at desc) as n
    from public.tonight_votes v join public.tonight_dishes d on d.id = v.dish_id
    where v.shared and v.score in (1, 4, 5) and btrim(v.comment) <> '' and not d.hidden
  ) r where r.n <= 20 order by r.created_at desc
$$;
revoke all on function public.tonight_wall() from public;
grant execute on function public.tonight_wall() to anon, authenticated;
