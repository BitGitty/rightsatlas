-- Security review 2026-12-25 (owner: "are we well prepared for a cyber attack?"). Same Supabase project as RoomKaki.
-- A) Flood: track_view / track_view2 / track_engaged had NO cap and no page uses them any more -> anon may not call them.
--    track_view3 / track_event: 300 writes a minute (real peak in 60 days: 145) AND 20,000 a day (real peak: 912),
--    so a bot can add at most ~5 MB a day; the daily Telegram status warns when the database passes 300 MB.
revoke execute on function public.track_view(text, text, text) from anon, authenticated, public;
revoke execute on function public.track_view2(text, text, text, text, text, text) from anon, authenticated, public;
revoke execute on function public.track_engaged(bigint, text) from anon, authenticated, public;

create or replace function public.track_view3(p_site text, p_path text default null, p_ref text default null,
  p_kind text default null, p_utm text default null, p_visit text default null, p_device text default null,
  p_tz text default null, p_returning boolean default null)
returns bigint language plpgsql security definer set search_path to 'public' as $$
declare v_id bigint;
begin
  if (select count(*) from pageviews where ts > now() - interval '1 minute') > 300
     or (select count(*) from pageviews where ts > now() - interval '1 day') > 20000 then return null; end if;
  insert into pageviews (site, path, referrer, kind, utm, visit, device, tz, is_return)
  values (left(coalesce(p_site,'?'),40), left(p_path,300), left(nullif(p_ref,''),300), left(p_kind,20),
          left(nullif(p_utm,''),60), left(p_visit,40), left(p_device,12), left(p_tz,60), p_returning)
  returning id into v_id;
  return v_id;
end $$;

create or replace function public.track_event(p_site text, p_kind text, p_label text default null, p_path text default null)
returns void language plpgsql security definer set search_path to 'public' as $$
begin
  if p_kind not in ('search', 'play_film', 'play_song', 'outbound', 'signup',   -- RightsAtlas
                    'open', 'out', 'alert') then                               -- RoomKaki
    return;
  end if;
  if (select count(*) from site_events where ts > now() - interval '1 minute') > 300
     or (select count(*) from site_events where ts > now() - interval '1 day') > 20000 then return; end if;
  insert into site_events (site, kind, label, path)
  values (left(coalesce(p_site, '?'), 40), p_kind, left(lower(trim(p_label)), 120), left(p_path, 300));
end $$;

-- B) E-mail opt-out that a stranger cannot undo, and a real one-click unsubscribe.
--    Every e-mail carries a link with a secret token for that address. The token proves the click came from
--    the inbox owner. An address that unsubscribed and signs up again stays OFF until its owner clicks the
--    confirm link we e-mail them (a stranger typing it into the box only triggers one e-mail a week at most).
create table if not exists ra_secret (k text primary key, v text not null);
alter table ra_secret enable row level security;            -- no policies: nobody but the database itself reads it
insert into ra_secret values ('email_token', replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', ''))
  on conflict (k) do nothing;
alter table subscribers add column if not exists resub_requested timestamptz;

create or replace function public.ra_email_token(p_site text, p_email text)
returns text language sql stable security definer set search_path to 'public' as $$
  select substr(encode(sha256(convert_to((select v from ra_secret where k = 'email_token') || ':' ||
         coalesce(p_site,'') || ':' || lower(trim(p_email)), 'UTF8')), 'hex'), 1, 32)
$$;
revoke execute on function public.ra_email_token(text, text) from anon, authenticated, public;

create or replace function public.subscribe(p_site text, p_email text, p_topic text default null, p_path text default null)
returns text language plpgsql security definer set search_path to 'public' as $$
declare e text := lower(trim(p_email)); s text := left(coalesce(p_site,'?'),40);
begin
  if e !~ '^[^@\s]{1,64}@[^@\s]{1,190}\.[a-z]{2,24}$' then return 'invalid'; end if;
  -- simple abuse cap: at most 30 new sign-ups per hour site-wide
  if (select count(*) from subscribers where site = s and created > now() - interval '1 hour') >= 30 then
    return 'busy'; end if;
  if exists (select 1 from subscribers where site = s and email = e and unsubscribed) then
    insert into subscribers (site, email, topic, path, unsubscribed)
    values (s, left(e,254), left(nullif(p_topic,''),120), left(p_path,300), true)
    on conflict (site, email, topic) do nothing;
    update subscribers set resub_requested = now() where site = s and email = e and unsubscribed;
    return 'confirm';
  end if;
  insert into subscribers (site, email, topic, path)
  values (s, left(e,254), left(nullif(p_topic,''),120), left(p_path,300))
  on conflict (site, email, topic) do nothing;
  return 'ok';
end $$;

create or replace function public.unsubscribe(p_site text, p_email text, p_token text)
returns text language plpgsql security definer set search_path to 'public' as $$
begin
  if coalesce(p_token,'') <> ra_email_token(p_site, p_email) then perform pg_sleep(1); return 'bad link'; end if;
  update subscribers set unsubscribed = true, resub_requested = null where site = p_site and email = lower(trim(p_email));
  return 'ok';
end $$;

create or replace function public.resubscribe(p_site text, p_email text, p_token text)
returns text language plpgsql security definer set search_path to 'public' as $$
begin
  if coalesce(p_token,'') <> ra_email_token(p_site, p_email) then perform pg_sleep(1); return 'bad link'; end if;
  update subscribers set unsubscribed = false, resub_requested = null
   where site = p_site and email = lower(trim(p_email)) and resub_requested is not null;
  return 'ok';
end $$;

grant execute on function public.subscribe(text,text,text,text) to anon, authenticated;
grant execute on function public.unsubscribe(text,text,text) to anon, authenticated;
grant execute on function public.resubscribe(text,text,text) to anon, authenticated;
