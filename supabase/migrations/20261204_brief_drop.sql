-- Morning brief drop: stores only ciphertext (XSalsa20-Poly1305, key never leaves the paired devices).
create table if not exists public.brief_drop (
  channel    text primary key check (channel ~ '^[0-9a-f]{40}$'),
  env        jsonb not null,
  updated_at timestamptz not null default now()
);
alter table public.brief_drop enable row level security;
-- No table policies: direct access is denied; clients use the two functions below.
revoke all on public.brief_drop from anon, authenticated;

create or replace function public.brief_put(p_channel text, p_env jsonb)
returns void language plpgsql security definer set search_path = public as $$
begin
  if p_channel !~ '^[0-9a-f]{40}$' then raise exception 'bad channel'; end if;
  if pg_column_size(p_env) > 524288 then raise exception 'too large'; end if;
  if not (p_env ? 'n' and p_env ? 'c') then raise exception 'not an envelope'; end if;
  insert into public.brief_drop(channel, env, updated_at) values (p_channel, p_env, now())
  on conflict (channel) do update set env = excluded.env, updated_at = now();
end $$;

create or replace function public.brief_get(p_channel text)
returns jsonb language sql security definer set search_path = public stable as $$
  select jsonb_build_object('env', env, 'updated_at', updated_at)
  from public.brief_drop where channel = p_channel;
$$;

revoke all on function public.brief_put(text, jsonb) from public;
revoke all on function public.brief_get(text) from public;
grant execute on function public.brief_put(text, jsonb) to anon;
grant execute on function public.brief_get(text) to anon;
-- Only the anon key is used (the channel is a 160-bit secret derived from pair_key; content is ciphertext).
revoke execute on function public.brief_put(text, jsonb) from authenticated;
revoke execute on function public.brief_get(text) from authenticated;
-- Applied to the lecture-desk project on 2026-12-04.
