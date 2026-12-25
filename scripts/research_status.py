"""RightsAtlas daily status — is the pipeline ACTUALLY working, end to end?

Checks what each step really produced, not that a task exited 0 (on 2026-10-04 the old
version said "OK" while research had crashed and been re-researching the same 2 titles
for days):
  1. research ran today and queued NEW titles; the refresh lane upgraded thin pages
     (data/research_runs.jsonl, written per title); 0 output for 2 days is a FAIL
  2. the local repo is not stuck mid-rebase and has nothing left unpushed
  3. the CI drip published within the last 2 days (origin/main, not the local copy)
  4. the newest published film page answers 200 on the live site
  5. the last CI build passed
  6. from 1 Nov, next Public Domain Day's "entering-public-domain-YYYY" page exists
  7. promotion lanes are alive: TBTF Shorts, TBTF comments, hourly Reddit replies (WARN only)
Prints the report and sends it to Telegram (Aurora bot, "RightsAtlas" in the first line).

  python scripts/research_status.py            # report + Telegram
  python scripts/research_status.py --no-send  # report only
  python scripts/research_status.py --check    # self-check of the verdict logic (offline)
"""
import json
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "data" / "research_runs.jsonl"
SITE = "https://rightsatlas.net"
ENV = Path("D:/Aurora/aurora-twin/.env")


def git(*args) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True,
                          encoding="utf-8").stdout.strip()


def http_status(url: str):
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return None


def gather() -> dict:
    today = date.today()
    runs = [json.loads(l) for l in RUNS.read_text(encoding="utf-8").splitlines() if l.strip()] \
        if RUNS.exists() else []
    git("fetch", "-q")
    drip = json.loads(git("show", "origin/main:data/drip_state.json") or "{}")
    last = (drip.get("log") or [{}])[-1].get("film")
    try:
        ci = json.loads(subprocess.run(
            ["gh", "run", "list", "-R", "BitGitty/rightsatlas", "-L", "1", "--json", "conclusion,status"],
            capture_output=True, text=True, timeout=60).stdout)[0]
    except Exception:
        ci = None
    week = (today - timedelta(days=7)).isoformat()
    two_days = (today - timedelta(days=1)).isoformat()
    sys.path.insert(0, str(ROOT / "scripts"))
    import seasons
    next_class = today.year + 1
    try:   # runs that exit 0 in 0 s because leftover files block them (11-25: 6 hours lost)
        rlog = (ROOT / "logs" / "daily_research.log").read_text(encoding="utf-8", errors="replace").split("==== ")
        skipped = len(rlog) > 2 and all("run skipped" in r for r in rlog[-2:])
    except OSError:
        skipped = False
    return {
        "research_skipped": skipped,
        "made_2d": [r["id"] for r in runs if r["date"] >= two_days and r["result"] in ("queued", "refreshed")],
        "refreshed_1d": [r["id"] for r in runs if r["date"] >= two_days and r["result"] == "refreshed"],
        "in_season": [c["slug"] for c in seasons.in_season(today)],
        "class_page_missing": today.month >= 11 and not (
            ROOT / "content" / f"entering-public-domain-{next_class}.html").exists(),
        "next_class": next_class,
        "today": today.isoformat(),
        # latest record per title: a title blocked then fixed on a re-run counts as queued
        "runs_today": list({r["id"]: r for r in runs if r["date"] == today.isoformat()}.values()),
        "queued_week": [r["id"] for r in runs if r["date"] >= week and r["result"] == "queued"],
        "mid_rebase": (ROOT / ".git" / "rebase-merge").exists() or (ROOT / ".git" / "rebase-apply").exists(),
        "unpushed": int(git("rev-list", "--count", "origin/main..HEAD") or 0),
        "last_release": drip.get("last_release"),
        "last_film": last,
        "live_status": http_status(f"{SITE}/film/{last}/") if last else None,
        "films": len([l for l in git("ls-tree", "--name-only", "origin/main", "data/films/").splitlines()
                      if l.endswith(".json")]),
        "pending": len([l for l in git("ls-tree", "--name-only", "origin/main", "data/pending/").splitlines()
                        if l.endswith(".json")]),
        "ci": ci,
        "lanes": lanes(today),
        "traffic": traffic(),
        "renewal_audit": renewal_audit(),
        "suggestions": new_suggestions(),
        "blog": blog_status(),
    }


def blog_status():
    """2026-11-18 owner: daily scheduled blog posts must roll out without anyone. The nightly build
    (02:17 UTC) publishes posts dated <= the UTC date, and this report runs before it, so the newest
    post that must already be live is the one dated <= yesterday (UTC). A failed build stops the posts
    silently - this line is the alarm. Returns (newest due slug, its HTTP status, posts still scheduled)."""
    utc_yday = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    files = sorted(p.name for p in (ROOT / "content" / "blog").glob("????-??-??-*.html"))
    due = [n for n in files if n[:10] <= utc_yday]
    ahead = len([n for n in files if n[:10] > utc_yday])
    if not due:
        return None, None, ahead
    slug = due[-1][11:-5]
    return slug, http_status(f"{SITE}/blog/{slug}/"), ahead


def new_suggestions():
    """Visitor suggestions from the on-site form in the last 24 h (Supabase site_suggestions).
    None = could not read (shown as a WARN, never as 'none')."""
    sql = ("select kind, coalesce(film,''), coalesce(year,''), coalesce(page,''), "
           "left(replace(coalesce(message,''), chr(10), ' '), 160), (email is not null and email <> '') "
           "from site_suggestions where ts > now() - interval '1 day' order by ts")
    try:
        out = subprocess.run([sys.executable, "D:/roomkaki/backend/run_sql.py", "-c", sql], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=60).stdout.splitlines()
    except Exception:
        return None
    if not out or not out[0].startswith("OK"):
        return None
    rows = [r.split(" | ") for r in out[2:] if " | " in r]
    return [f"[{k}] " + " ".join(x for x in (f, f"({y})" if y else "", p, m) if x).strip()
            + (" · wants a reply" if e.strip() == "t" else "") for k, f, y, p, m, e in rows]


def research_quality():
    """11-22 owner: "more research, without dropping the quality bar - check our research quality".
    7-day research outcome + the accuracy % from the newest quality audit (progress-ledger/audits/*quality*)."""
    import glob, re
    try:
        since = (date.today() - timedelta(days=7)).isoformat()
        rows = [json.loads(l) for l in (ROOT / "data" / "research_runs.jsonl").read_text(encoding="utf-8").splitlines()
                if l.strip()]
        rows = [r for r in rows if r.get("date", "") >= since]
        c = {k: sum(1 for r in rows if r["result"] == k) for k in ("queued", "refreshed", "blocked", "deferred")}
        line = (f"Research 7 days: {c['queued']} new · {c['refreshed']} improved · {c['blocked']} rejected by checks · "
                f"{c['deferred']} machine waits")
        audits = sorted(glob.glob(r"D:\progress-ledger\audits\*quality*\QUALITY_AUDIT.md"))
        if audits:
            m = re.search(r"accuracy[^0-9]{0,40}(\d{1,3}(?:\.\d)?)\s*%", Path(audits[-1]).read_text(encoding="utf-8"), re.I)
            if m:
                line += f" · last quality audit: {m.group(1)}% correct ({Path(audits[-1]).parent.name})"
        # 12-23: one gate reason blocked 57 runs in 2 weeks unnoticed (the gate itself was wrong for foreign and
        # 1964+ films). A reason that repeats 10+ times in 7 days is a pattern to look at, not bad luck.
        from collections import Counter
        # blocks for the renewal-citation reason before that gate fix (12-23) are history, not a live pattern
        top = Counter(str((r.get("reasons") or ["?"])[0])[:80] for r in rows if r["result"] == "blocked"
                      and not (r["date"] < "2026-12-23" and "renewal-registration citation" in str(r.get("reasons")))
                      ).most_common(1)
        if top and top[0][1] >= 10:
            line += f"\nWARN same block reason {top[0][1]}x in 7 days: {top[0][0]} (gate or prompt problem?)"
        return line
    except Exception:
        return None


def traffic():
    """2026-11-15 owner: 'how can I see / monitor Atlas traffic?' -> one line in the daily Telegram.
    Views in the last 7 days vs the 7 before, and how many came from search engines. None = could not read."""
    sql = ("select sum(case when ts > now() - interval '7 days' then 1 else 0 end), "
           "sum(case when ts <= now() - interval '7 days' then 1 else 0 end), "
           "sum(case when ts > now() - interval '7 days' and (referrer ilike '%google.%' or referrer ilike '%bing.%' "
           "or referrer ilike '%duckduckgo%') then 1 else 0 end), "
           "sum(case when ts > now() - interval '1 day' then 1 else 0 end) "
           # 12-03: bots + our own test browsers out (11-17..21 had ~1,000 test/bot views reported as readers)
           "from pageviews where site = 'rightsatlas' and ts > now() - interval '14 days' "
           "and coalesce(kind, '') not in ('bot', 'automation')")
    try:
        out = subprocess.run([sys.executable, "D:/roomkaki/backend/run_sql.py", "-c", sql], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=60).stdout.splitlines()
        week, prev, search, day = (int(x or 0) for x in out[2].split(" | "))
    except Exception:
        return None
    trend = f"{(week - prev) * 100 // prev:+d}%" if prev else "new"
    line = f"Traffic: {day} views today · {week} this week ({trend} vs last week) · {search} from Google/Bing"
    # v2 (11-21 owner: "understand the views with no source"): real readers = a human browser that stayed 15 s or
    # scrolled; bots and automated browsers (incl. our own tests) are counted apart; source = our ?utm_source tag
    sql2 = ("select sum(case when kind='human' and engaged then 1 else 0 end), sum(case when kind='human' then 1 else 0 end), "
            "sum(case when kind in ('bot','automation') then 1 else 0 end), "
            "coalesce(string_agg(distinct utm, ','), '') from pageviews where site='rightsatlas' "
            "and ts > now() - interval '1 day' and kind is not null")
    try:
        out = subprocess.run([sys.executable, "D:/roomkaki/backend/run_sql.py", "-c", sql2], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=60).stdout.splitlines()
        readers, humans, robots, tags = (out[2].split(" | ") + ["", "", "", ""])[:4]
        line += (f"\nLast 24 h: {readers or 0} real readers (of {humans or 0} human views) · {robots or 0} bot/test views"
                 + (f" · tagged sources: {tags}" if tags.strip() else ""))
    except Exception:
        pass
    # 12-26 owner "make sure Spanish is trackable": human views on /es/ pages, 7 days
    sql_es = ("select count(*), sum(case when engaged then 1 else 0 end) from pageviews where site='rightsatlas' "
              "and path like '%/es/%' and kind='human' and ts > now() - interval '7 days'")
    try:
        out = subprocess.run([sys.executable, "D:/roomkaki/backend/run_sql.py", "-c", sql_es], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=60).stdout.splitlines()
        es_views, es_read = (out[2].split(" | ") + ["", ""])[:2]
        line += f"\nSpanish pages (/es/, since 12-26): {es_views or 0} human views this week, {es_read or 0} real readers"
    except Exception:
        line += "\nWARN Spanish pages: could not read their views"
    # 12-23 owner: count clicks on the money links (assets/track.js sends outbound "money:<name>")
    sql3 = ("select coalesce(string_agg(label || ' ' || n, ', ' order by n desc), '') from (select label, count(*) n "
            "from site_events where site='rightsatlas' and kind='outbound' and label like 'money:%' "
            "and ts > now() - interval '7 days' group by label) t")
    try:
        out = subprocess.run([sys.executable, "D:/roomkaki/backend/run_sql.py", "-c", sql3], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=60).stdout.splitlines()
        line += f"\nMoney-link clicks (7 days): {out[2].strip() or 'none yet'}"
    except Exception:
        pass
    # 12-25 security: a bot flood fills the free 500 MB database (shared with RoomKaki); warn well before that
    try:
        out = subprocess.run([sys.executable, "D:/roomkaki/backend/run_sql.py", "-c",
                              "select pg_database_size(current_database()) / 1048576"], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=60).stdout.splitlines()
        mb = int(out[2].strip())
        line += (f"\nWARN database {mb} MB of 500 MB (bot flood? check pageviews per day)" if mb >= 300
                 else f"\nDatabase: {mb} MB of 500 MB")
    except Exception:
        line += "\nWARN database size could not be read"
    # 12-25 owner 'go' (c): traffic is capped by Google indexing; weekly URL Inspection of the whole sitemap
    import gsc_index_check
    line += "\n" + gsc_index_check.report_line()
    # 12-26 owner: max usage only until 2027-01-04; then research goes back to --auto 3 and songs to once a day
    try:
        where = json.loads((ROOT / "data" / "runner.json").read_text(encoding="utf-8")).get("where", "?")
    except Exception:
        where = "unreadable"
    line += f"\nResearch runs on: {where} (switch: data/runner.json)"
    if date.today() >= date(2027, 1, 4) and "--auto 5" in (ROOT / "scripts" / "daily_research.cmd").read_text():
        line += "\nWARN max-usage period ended 2027-01-04: set daily_research.cmd back to --auto 3 and songs to once a day"
    # 12-25 owner 'go' (a): one-time PD Day outreach task (RightsAtlas-PDOutreach, 28 Dec 22:00) - shout if it never sent
    olog = Path("D:/rightsatlas-private/promo/outreach_log.jsonl")
    if date.today() >= date(2026, 12, 29) and olog.exists() and "pdday2027" not in olog.read_text(encoding="utf-8"):
        line += "\nWARN PD Day outreach e-mails were not sent (see D:/rightsatlas-private/promo/outreach_send.log)"
    return line


SHORTS =Path("D:/viral-shorts-factory/extras/rightsatlas_shorts")
REDDIT_LOG = Path("D:/rightsatlas-private/logs/reddit_watch.log")


def lanes(today: date) -> dict:
    """Last activity of each promotion lane (dates), read from their own ledgers/logs."""
    def last(path, key, field="date"):
        try:
            rows = json.loads(path.read_text(encoding="utf-8")).get(key, [])
            return max((r.get(field, "") for r in rows), default=None)
        except Exception:
            return None
    try:
        reddit = REDDIT_LOG.read_text(encoding="utf-8").strip().splitlines()[-1][:16]
    except Exception:
        reddit = None
    return {"shorts": last(SHORTS / "ledger.json", "shorts", "made"),
            "comments": last(SHORTS / "comments_ledger.json", "done"),
            "comment_token": (Path.home() / ".rightsatlas" / "youtube_tbtf_state.json").exists(),
            "reddit": reddit}


def renewal_audit():
    """Live/pending pages whose PD claim the renewal records contradict (Old Dark House, Shadow
    Returns, 2026-10-10). None = the check could not run (never read as clean)."""
    try:
        import cce_check
        return [f"{r[1]}: {r[3][:160]}" for r in cce_check.audit()]
    except Exception:
        return None


def evaluate(f: dict):
    """facts -> (verdict, lines). FAIL beats WARN beats OK; unknown is never OK."""
    fails, warns, lines = [], [], []
    queued = [r["id"] for r in f["runs_today"] if r["result"] == "queued"]
    blocked = [r for r in f["runs_today"] if r["result"] == "blocked"]
    if not f["runs_today"]:
        fails.append("research did not run today (no run record)")
    elif all(r["result"] == "idle" for r in f["runs_today"]):
        fails.append("research is IDLE: the topic list is empty - add new topics (data/queues)")
    elif not queued and not any(r["result"] in ("refreshed", "deferred") for r in f["runs_today"]):
        warns.append(f"research ran but all {len(blocked)} title(s) were blocked")
    if not f["made_2d"]:
        fails.append("nothing researched or refreshed in 2 days (check logs/daily_research.log)")
    # 2026-11-15: ~85% of runs failed for 2 weeks with "no JSON in model output" (owner-rules Stop hook rewrote
    # the headless answer) while this check stayed quiet. A tool error is not a research verdict: alarm on it.
    broken = [b for b in blocked if any(("no JSON" in x) or ("Error" in x[:40]) for x in (b.get("reasons") or []))]
    if f["runs_today"] and len(broken) * 2 >= len(f["runs_today"]):
        fails.append(f"{len(broken)} of {len(f['runs_today'])} runs today failed with a TOOL error "
                     f"(e.g. {(broken[0]['reasons'] or ['?'])[0][:90]}) - the pipeline is broken, not the films")
    ra = f.get("renewal_audit", [])
    if ra is None:
        warns.append("renewal audit could not run (archive.org / copyright.gov unreachable)")
    for r in ra or []:
        fails.append(f"page claims PD but a renewal is on record - {r}")
    refreshed = [r["id"] for r in f["runs_today"] if r["result"] == "refreshed"]
    for r in f["runs_today"]:          # Plan 9 went Clear on a model's legal opinion (AGF P2b, 2026-10-07)
        if r["result"] == "refreshed" and r.get("reasons"):
            warns.append(f"{r['id']}: {', '.join(r['reasons'])} - spot-check the evidence")
    deferred = [r["id"] for r in f["runs_today"] if r["result"] == "deferred"]
    lines.append(f"Research today: {len(queued)} new" + (f" ({', '.join(queued)})" if queued else "")
                 + f", {len(refreshed)} upgraded, {len(blocked)} blocked")
    if deferred:   # say the real cause: 11-25 a full disk was reported as "usage limit"
        why = next((r.get("reasons") or ["?"] for r in f["runs_today"] if r["result"] == "deferred"), ["?"])[0]
        warns.append(f"research paused ({len(deferred)} title(s) deferred, retried next run): {str(why)[:100]}")
    if f.get("research_skipped"):
        fails.append("research blocked: the last runs were skipped (files left in data/films or data/pending)")
    for b in blocked:
        lines.append(f"  blocked {b['id']}: {(b['reasons'] or ['?'])[0][:140]}")
    dupes = sorted({i for i in f["queued_week"] if f["queued_week"].count(i) > 1})
    if dupes:
        fails.append(f"same title researched twice this week: {', '.join(dupes)}")
    if f["mid_rebase"]:
        fails.append("local repo stuck mid-rebase (next research run will fail)")
    if f["unpushed"]:
        fails.append(f"{f['unpushed']} research commit(s) never reached GitHub")
    utc_today = datetime.now(timezone.utc).date()
    if not f["last_release"] or f["last_release"] < (utc_today - timedelta(days=2)).isoformat():
        fails.append(f"site has not published since {f['last_release']}")
    lines.append(f"Last published: {f['last_film']} ({f['last_release']}) — "
                 + ("live" if f["live_status"] == 200 else f"NOT live ({f['live_status']})"))
    if f["live_status"] != 200:
        fails.append(f"newest film page not live ({f['live_status']})")
    lines.append(f"Live films: {f['films']} · waiting to publish: {f['pending']}")
    q = research_quality()
    if q:
        lines.append(q)
    if f["refreshed_1d"]:
        lines.append(f"Thin pages upgraded: {', '.join(f['refreshed_1d'])}")
    if f["in_season"]:
        lines.append(f"In season (prioritised): {', '.join(f['in_season'])}")
    slug, code, ahead = f.get("blog") or (None, None, 0)
    if slug:
        lines.append(f"Blog: newest post {slug} " + ("live" if code == 200 else f"NOT live ({code})")
                     + f" · {ahead} scheduled ahead")
        if code != 200:
            fails.append(f"blog post {slug} is due but not live (did the nightly build fail?)")
    if ahead < 7:
        warns.append(f"only {ahead} blog posts left in the schedule - write more or decide to stop")
    if f["class_page_missing"]:
        warns.append(f"Public Domain Day page for {f['next_class']} not written yet")
    if f["pending"] < 5:
        warns.append(f"only {f['pending']} films waiting to publish")
    ci = f["ci"]
    if ci is None:
        warns.append("site build status unknown (gh unavailable)")
    elif ci.get("status") == "completed" and ci.get("conclusion") in ("failure", "timed_out", "startup_failure"):
        # "cancelled" is normal: a newer push supersedes a running deploy
        fails.append(f"last site build: {ci.get('conclusion')}")
    ln, stale = f.get("lanes") or {}, (date.fromisoformat(f["today"]) - timedelta(days=2)).isoformat()
    if ln:
        lines.insert(0, f.get("traffic") or "Traffic: could not read (Supabase)")
        sg = f.get("suggestions", [])
        if sg is None:
            warns.append("could not read visitor suggestions (Supabase)")
        elif sg:
            lines.append(f"Visitor suggestions (24 h): {len(sg)}\n  - " + "\n  - ".join(sg[:10]))
        lines.append(f"Promotion: Shorts last {ln.get('shorts') or 'never'} · comments last "
                     f"{ln.get('comments') or 'never'} · Reddit check {ln.get('reddit') or 'never'}")
        if not ln.get("shorts") or ln["shorts"] < stale:
            warns.append("no TBTF Short made in 2 days (see rightsatlas_shorts/logs/shorts.log)")
        if not ln.get("comment_token"):
            warns.append("TBTF comments off: web login missing - run rightsatlas_shorts/yt_web_login.py")
        elif not ln.get("comments") or ln["comments"] < stale:
            warns.append("no TBTF comments posted in 2 days")
        # 2026-11-14: RightsAtlas-RedditWatch disabled on purpose (Reddit blocks it with 403 since 10-22);
        # re-add this warning when it is re-enabled with an official Reddit API app
    verdict = "FAIL" if fails else "WARN" if warns else "OK"
    return verdict, [f"FAIL: {x}" for x in fails] + [f"WARN: {x}" for x in warns] + lines


def send_telegram(text: str) -> str:
    env = {}
    if ENV.exists():
        for l in ENV.read_text(encoding="utf-8").splitlines():
            if "=" in l and not l.lstrip().startswith("#"):
                k, _, v = l.partition("=")
                env[k.strip()] = v.strip().strip('"')
    token, chat = env.get("AURORA_TELEGRAM_BOT_TOKEN"), env.get("AURORA_TELEGRAM_CHAT_ID")
    if not (token and chat):
        return "telegram: not sent (no bot credentials)"
    try:
        data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data, timeout=30) as r:
            return "telegram: sent" if json.load(r).get("ok") else "telegram: refused"
    except Exception as e:
        return f"telegram: failed ({type(e).__name__})"


def check() -> None:
    good = {"today": "2026-10-05", "runs_today": [{"id": "a", "result": "queued", "reasons": []}],
            "made_2d": ["a"], "refreshed_1d": [], "in_season": [], "class_page_missing": False,
            "next_class": 2027,
            "queued_week": ["a", "b"], "mid_rebase": False, "unpushed": 0,
            "last_release": datetime.now(timezone.utc).date().isoformat(), "last_film": "x",
            "live_status": 200, "films": 100, "pending": 20, "ci": {"status": "completed", "conclusion": "success"},
            "blog": ("p", 200, 30)}
    assert evaluate(good)[0] == "OK", evaluate(good)
    assert "research blocked" in " ".join(evaluate({**good, "research_skipped": True})[1])
    assert evaluate({**good, "runs_today": []})[0] == "FAIL", "no research run must FAIL"
    assert evaluate({**good, "queued_week": ["a", "a"]})[0] == "FAIL", "re-researching a title must FAIL"
    assert evaluate({**good, "mid_rebase": True})[0] == "FAIL", "stuck rebase must FAIL"
    assert evaluate({**good, "live_status": 404})[0] == "FAIL", "unpublished page must FAIL"
    assert evaluate({**good, "last_release": "2026-01-01"})[0] == "FAIL", "stalled drip must FAIL"
    assert evaluate({**good, "ci": None})[0] == "WARN", "unknown build is never OK"
    assert evaluate({**good, "unpushed": 1})[0] == "FAIL", "an unpushed research commit must FAIL"
    assert evaluate({**good, "made_2d": []})[0] == "FAIL", "2 days without output must FAIL"
    assert evaluate({**good, "class_page_missing": True})[0] == "WARN", "missing class page must WARN"
    lane_ok = {"shorts": "2026-10-05", "comments": "2026-10-05", "comment_token": True, "reddit": "2026-10-05 09:00"}
    assert evaluate({**good, "lanes": lane_ok})[0] == "OK"
    assert evaluate({**good, "lanes": {**lane_ok, "shorts": None}})[0] == "WARN", "a dead Shorts lane must WARN"
    print("research_status self-check passed")


def main() -> int:
    # the 08:30 task redirects stdout to a file (cp1252 on Windows): a model-written reason
    # with a character outside it would crash the report before Telegram is sent
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--check" in sys.argv:
        check()
        return 0
    verdict, lines = evaluate(gather())
    # 12-23: send the e-mails our sign-up boxes promise (Public Domain Day list, "tell me when <film> is free")
    if "--no-send" not in sys.argv:
        try:
            import notify_subscribers
            lines.append(notify_subscribers.run())
        except Exception as ex:
            lines.append(f"WARN reader e-mails failed: {type(ex).__name__}: {str(ex)[:120]}")
    report = "\n".join([f"RightsAtlas daily — {verdict}"] + lines)
    print(report)
    if "--no-send" not in sys.argv:
        print(send_telegram(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
