-- TruthSeeker — Admin roles & management RPCs
-- Adds a role flag to profiles and a set of SECURITY DEFINER functions that let
-- an admin read across all users and manage roles / records. All functions are
-- gated by is_admin(), so the public anon key can never use them without an
-- admin session — no service-role key is ever exposed to the frontend.

begin;

-- 1. Role flag on profiles (idempotent)
alter table public.profiles
  add column if not exists role text not null default 'user';

-- 2. Helper: is the given user (default: current caller) an admin?
create or replace function public.is_admin(uid uuid default auth.uid())
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1 from public.profiles
    where user_id = uid and role = 'admin'
  );
$$;

-- 3. List every user with email, role and verification count
create or replace function public.admin_list_users()
returns table (
  user_id uuid,
  email text,
  username text,
  role text,
  created_at timestamptz,
  verification_count bigint
)
language plpgsql
stable
security definer
set search_path = public, auth
as $$
begin
  if not public.is_admin() then
    raise exception 'Not authorized' using errcode = '42501';
  end if;

  return query
  select
    p.user_id,
    u.email::text,
    p.username,
    p.role,
    u.created_at,
    count(v.id) as verification_count
  from public.profiles p
  join auth.users u on u.id = p.user_id
  left join public.verifications v on v.user_id = p.user_id
  group by p.user_id, u.email, p.username, p.role, u.created_at
  order by u.created_at desc;
end;
$$;

-- 4. Platform-wide stats
create or replace function public.admin_global_trends()
returns table (
  total_users bigint,
  total_checks bigint,
  verified bigint,
  suspicious bigint,
  fake bigint,
  avg_score numeric
)
language plpgsql
stable
security definer
set search_path = public
as $$
begin
  if not public.is_admin() then
    raise exception 'Not authorized' using errcode = '42501';
  end if;

  return query
  select
    (select count(*) from public.profiles),
    (select count(*) from public.verifications),
    (select count(*) from public.verifications where verdict = 'verified'),
    (select count(*) from public.verifications where verdict = 'suspicious'),
    (select count(*) from public.verifications where verdict = 'fake'),
    coalesce((select round(avg(credibility_score)) from public.verifications), 0);
end;
$$;

-- 5. Recent verifications across all users
create or replace function public.admin_recent_verifications(limit_count int default 20)
returns table (
  id uuid,
  email text,
  headline text,
  credibility_score integer,
  verdict text,
  created_at timestamptz
)
language plpgsql
stable
security definer
set search_path = public, auth
as $$
begin
  if not public.is_admin() then
    raise exception 'Not authorized' using errcode = '42501';
  end if;

  return query
  select v.id, u.email::text, v.headline, v.credibility_score, v.verdict, v.created_at
  from public.verifications v
  join auth.users u on u.id = v.user_id
  order by v.created_at desc
  limit greatest(1, least(limit_count, 100));
end;
$$;

-- 6. Promote / demote a user
create or replace function public.admin_set_role(target_user uuid, new_role text)
returns void
language plpgsql
security definer
set search_path = public
as $$
begin
  if not public.is_admin() then
    raise exception 'Not authorized' using errcode = '42501';
  end if;
  if new_role not in ('user', 'admin') then
    raise exception 'Invalid role: %', new_role;
  end if;
  if target_user = auth.uid() and new_role <> 'admin' then
    raise exception 'You cannot remove your own admin role';
  end if;

  update public.profiles
  set role = new_role, updated_at = now()
  where user_id = target_user;
end;
$$;

-- 7. Delete a single verification record
create or replace function public.admin_delete_verification(target_id uuid)
returns void
language plpgsql
security definer
set search_path = public
as $$
begin
  if not public.is_admin() then
    raise exception 'Not authorized' using errcode = '42501';
  end if;
  delete from public.verifications where id = target_id;
end;
$$;

-- 8. Delete a user entirely (cascades to profile + verifications)
create or replace function public.admin_delete_user(target_user uuid)
returns void
language plpgsql
security definer
set search_path = public, auth
as $$
begin
  if not public.is_admin() then
    raise exception 'Not authorized' using errcode = '42501';
  end if;
  if target_user = auth.uid() then
    raise exception 'You cannot delete your own account here';
  end if;
  delete from auth.users where id = target_user;
end;
$$;

-- 9. Lock down execution: only authenticated sessions may call (the internal
--    is_admin() guard does the real authorization). Never anon.
revoke execute on function public.admin_list_users()                 from public, anon;
revoke execute on function public.admin_global_trends()              from public, anon;
revoke execute on function public.admin_recent_verifications(int)    from public, anon;
revoke execute on function public.admin_set_role(uuid, text)         from public, anon;
revoke execute on function public.admin_delete_verification(uuid)    from public, anon;
revoke execute on function public.admin_delete_user(uuid)            from public, anon;

grant execute on function public.admin_list_users()                  to authenticated;
grant execute on function public.admin_global_trends()               to authenticated;
grant execute on function public.admin_recent_verifications(int)     to authenticated;
grant execute on function public.admin_set_role(uuid, text)          to authenticated;
grant execute on function public.admin_delete_verification(uuid)     to authenticated;
grant execute on function public.admin_delete_user(uuid)             to authenticated;

commit;
