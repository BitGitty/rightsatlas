-- STUDIO-BOTS (2026-12-30). Owner: "make something to understand what kind of bots are visiting."
-- track.js already labels each hit human / bot / automation. This adds the bot FAMILY (Google, OpenAI,
-- Bing, ...) read from the user-agent on the client, logged as a site_events row kind='botvisit',
-- and surfaced in studio_data as bot_families. Only bots that run JavaScript reach the tracker.

-- allow the new event kind (keeps the old ones working)
create or replace function public.track_event(p_site text, p_kind text, p_label text default null, p_path text default null)
returns void language plpgsql security definer set search_path to 'public' as $$
begin
  if p_kind not in ('search','play_film','play_song','outbound','botvisit') then return; end if;
  insert into site_events (site, kind, label, path)
  values (left(coalesce(p_site,'?'),40), p_kind, left(lower(trim(p_label)),120), left(p_path,300));
end $$;

-- add bot_families to the dashboard JSON (everything else unchanged)
create or replace function public.studio_data(p_site text, p_key text, p_days int default 28)
returns json language plpgsql security definer set search_path to 'public' as $$
declare ok boolean; d int := least(greatest(coalesce(p_days,28),1),365); r json;
begin
  select exists(select 1 from studio_keys where site = p_site and key_hash = encode(sha256(convert_to(p_key,'UTF8')),'hex')) into ok;
  if not ok then perform pg_sleep(1); return null; end if;
  with v as (select * from pageviews where site = p_site and ts > now() - make_interval(days => d)),
       h as (select * from v where kind = 'human'),
       e as (select * from site_events where site = p_site and ts > now() - make_interval(days => d))
  select json_build_object(
    'days', d,
    'totals', (select json_build_object('views', count(*), 'human', count(*) filter (where kind='human'),
               'readers', count(*) filter (where kind='human' and engaged),
               'bots', count(*) filter (where kind in ('bot','automation')),
               'unknown_old', count(*) filter (where kind is null),
               'avg_secs', round(avg(secs) filter (where kind='human' and secs is not null)),
               'returning', count(*) filter (where kind='human' and is_return)) from v),
    'by_day', (select json_agg(x order by x.day) from (select (ts at time zone 'UTC')::date as day,
               count(*) filter (where kind='human') human, count(*) filter (where kind='human' and engaged) readers,
               count(*) filter (where kind is null) old_unknown, count(*) filter (where kind in ('bot','automation')) bots
               from v group by 1) x),
    'top_pages', (select json_agg(x) from (select path, count(*) views, count(*) filter (where engaged) readers,
               round(avg(secs)) avg_secs from h group by path order by count(*) desc limit 30) x),
    'sources', (select json_agg(x) from (select coalesce(utm, nullif(regexp_replace(coalesce(referrer,''),
               '^https?://(www\.)?([^/]+).*','\2'),''), '(direct / unknown)') src, count(*) views,
               count(*) filter (where engaged) readers from h group by 1 order by 2 desc limit 15) x),
    'devices', (select json_agg(x) from (select coalesce(device,'?') device, count(*) n from h group by 1 order by 2 desc) x),
    'regions', (select json_agg(x) from (select coalesce(split_part(tz,'/',1)||'/'||split_part(tz,'/',2),'?') tz,
               count(*) n from h group by 1 order by 2 desc limit 15) x),
    'searches', (select json_agg(x) from (select label, count(*) n from e where kind='search' and label <> ''
               group by 1 order by 2 desc limit 25) x),
    'plays', (select json_agg(x) from (select kind, path, count(*) n from e where kind like 'play_%'
               group by 1,2 order by 3 desc limit 20) x),
    'bot_families', (select json_agg(x) from (select coalesce(nullif(label,''),'Other') label, count(*) n
               from e where kind='botvisit' group by 1 order by 2 desc limit 20) x)
  ) into r;
  return r;
end $$;

grant execute on function public.track_event(text,text,text,text) to anon, authenticated;
grant execute on function public.studio_data(text,text,int) to anon, authenticated;
