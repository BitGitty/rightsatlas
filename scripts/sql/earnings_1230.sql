-- EARNINGS (2026-12-30). Owner: "make sure ads revenue can be tracked and shown on the dashboard, and
-- make sure I can see it too." Nan owns the money accounts and reports monthly totals by e-mail; the
-- Nan-reply handler calls set_earning (key-gated) for each figure, and the Studio shows it. Key-gated,
-- not public: amounts are only returned with the owner's studio key.
create table if not exists earnings (
  site text not null, ym text not null, source text not null,   -- ym = 'YYYY-MM', source = kofi/adsense/amazon/other
  amount numeric(12,2) not null default 0, updated timestamptz not null default now(),
  primary key (site, ym, source));
alter table earnings enable row level security;   -- reads/writes only through the key-gated functions below

create or replace function public.set_earning(p_site text, p_key text, p_ym text, p_source text, p_amount numeric)
returns text language plpgsql security definer set search_path to 'public' as $$
declare ok boolean;
begin
  select exists(select 1 from studio_keys where site = p_site and key_hash = encode(sha256(convert_to(p_key,'UTF8')),'hex')) into ok;
  if not ok then perform pg_sleep(1); return 'denied'; end if;
  if p_ym !~ '^\d{4}-\d{2}$' or lower(p_source) not in ('kofi','adsense','amazon','other') then return 'bad input'; end if;
  insert into earnings (site, ym, source, amount, updated) values (p_site, p_ym, lower(p_source), p_amount, now())
  on conflict (site, ym, source) do update set amount = excluded.amount, updated = now();
  return 'ok';
end $$;

create or replace function public.studio_earnings(p_site text, p_key text)
returns json language plpgsql security definer set search_path to 'public' as $$
declare ok boolean; r json;
begin
  select exists(select 1 from studio_keys where site = p_site and key_hash = encode(sha256(convert_to(p_key,'UTF8')),'hex')) into ok;
  if not ok then perform pg_sleep(1); return null; end if;
  select json_build_object(
    'total', (select coalesce(sum(amount),0) from earnings where site = p_site),
    'by_month', (select json_agg(x order by x.ym desc) from (
        select ym, sum(amount) total,
               sum(amount) filter (where source='kofi') kofi,
               sum(amount) filter (where source='adsense') adsense,
               sum(amount) filter (where source='amazon') amazon,
               sum(amount) filter (where source='other') other,
               max(updated) updated
        from earnings where site = p_site group by ym order by ym desc limit 24) x)
  ) into r;
  return r;
end $$;

grant execute on function public.set_earning(text,text,text,text,numeric) to anon, authenticated;
grant execute on function public.studio_earnings(text,text) to anon, authenticated;
