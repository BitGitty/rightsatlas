"""notify_subscribers.py: send the e-mails our sign-up boxes promise (12-23 owner: "All", idea #2).

The site has asked for e-mails since 11-22 (film pages: "Get one e-mail when <film> becomes free"; the Class-of
page: "Get the full 1 January <year> list"), but nothing ever sent them. This does, once per address and topic:
  topic "pd-day-YYYY"   -> on/after 1 January YYYY: the new class is free, with the page and the dataset
  topic "<film-id>"     -> when that film's print is public domain (term ran out, or the dossier says verified_pd)
                           ponytail: an "undetermined" film that turns out protected sends nothing yet; the topic
                           does not say which box they used. Add a topic suffix in build.py if that matters.
  no topic (news)       -> from the 1st of each month: the films we published last month (drip_state.json log)
Sent ones are kept in D:\\rightsatlas-private\\notify_sent.json (private, not the public repo). At most 40 per run.
Mail goes from the AlertMail Gmail account as "RightsAtlas". Every mail has a one-click unsubscribe link; the
link's token is made and checked in the database (scripts/sql/security_1225.sql), so nobody can forge it.

  python scripts/notify_subscribers.py          # send what is due (the daily status run calls this)
  python scripts/notify_subscribers.py --dry    # list what would be sent, send nothing
  python scripts/notify_subscribers.py --confirms  # only re-subscribe confirm links (the hourly job calls this)
  python scripts/notify_subscribers.py --check  # self-test of the decision logic (no network)
"""
import json
import re
import smtplib
import ssl
import subprocess
import sys
from datetime import date
from urllib.parse import quote
from email.message import EmailMessage
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import engine  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FILMS = ROOT / "data" / "films"
SENT = Path(r"D:\rightsatlas-private\notify_sent.json")
CREDS = Path(r"D:\shared-tools\alertmail\creds.json")
SITE = "https://rightsatlas.net"
CAP = 40


def link(action: str, email: str, token: str) -> str:
    """One-click link for the /email/ page; the token (made in the database) proves it came from this inbox."""
    return f"{SITE}/email/?a={action}&e={quote(email)}&t={token}"


def footer(email: str, token: str) -> str:
    return (f"You get this because you asked for it on rightsatlas.net. Unsubscribe in one click: "
            f"{link('unsub', email, token)}\nRightsAtlas researches US copyright status. It is not legal advice.")


def due(topic: str, film: dict | None, today: date):
    """(subject, body) if this topic's promised e-mail is due today, else None. Pure: no I/O."""
    m = re.fullmatch(r"pd-day-(\d{4})", topic or "")
    if m:
        y = int(m.group(1))
        if today < date(y, 1, 1):
            return None
        return (f"Public Domain Day {y}: the films of {y - 96} are free today",
                f"Happy Public Domain Day!\n\nAs of 1 January {y}, US works published in {y - 96} are in the public "
                f"domain. Here is the full list, with what becomes free and what stays protected (music, "
                f"trademarks, restorations):\n{SITE}/entering-public-domain-{y}/?utm_source=email\n\n"
                f"The machine-readable list (free to use): {SITE}/class-{y - 96}.csv\n\n"
                f"Coming next year: {SITE}/entering-public-domain-{y + 1}/?utm_source=email\n")
    if not film:
        return None
    t, yr, st = film["title"], film["year"], film["layers"]["print"]["status"]
    link = f"{SITE}/film/{film['id']}/?utm_source=email"
    if st == "verified_pd" or engine.term_year(film) + 96 <= today.year:
        return (f"{t} ({yr}) is now public domain in the US",
                f"You asked us to tell you: {t} ({yr}) is now public domain in the United States (the film print).\n\n"
                f"Our page shows the evidence, where to watch a free copy, and which parts can still be protected "
                f"(music on modern copies, trademarks, restorations):\n{link}\n")
    return None


def digest(today: date, log: list, titles: dict):
    """(key suffix, subject, body) for the monthly news e-mail: last month's releases. None if there were none."""
    first = today.replace(day=1)
    prev = (first.replace(year=first.year - 1, month=12) if first.month == 1 else first.replace(month=first.month - 1))
    ym = prev.strftime("%Y-%m")
    ids = [r["film"] for r in log if r.get("date", "").startswith(ym) and r.get("film") in titles]
    if not ids:
        return None
    lines = "\n".join(f"- {titles[i]}: {SITE}/film/{i}/?utm_source=email" for i in ids[:40])
    return (ym, f"RightsAtlas: {len(ids)} new film checks from {prev.strftime('%B %Y')}",
            f"Here is what we checked last month, each with the copyright records:\n\n{lines}\n\n"
            f"Coming up: {SITE}/public-domain-calendar/?utm_source=email\n"
            f"Free footage for your videos: {SITE}/free-footage/?utm_source=email\n")


def subscribers() -> list:
    return _rows("select email, coalesce(topic,''), ra_email_token(site, email) from subscribers "
                 "where site='rightsatlas' and not unsubscribed order by created")


def confirm_requests() -> list:
    """Addresses that unsubscribed, then signed up again in the last 7 days: they get ONE confirm link a week.
    (12-25: a stranger typing someone's address into the box must not undo their opt-out.)"""
    return _rows("select email, to_char(max(resub_requested), 'IYYY-IW'), ra_email_token(site, email) from subscribers "
                 "where site='rightsatlas' and unsubscribed and resub_requested > now() - interval '7 days' "
                 "group by email, site")


def _rows(sql: str) -> list:
    out = subprocess.run([sys.executable, "D:/roomkaki/backend/run_sql.py", "-c", sql], capture_output=True,
                         text=True, encoding="utf-8", errors="replace", timeout=60).stdout.splitlines()
    rows = [l.split(" | ") for l in out[2:] if " | " in l]
    if not out or "OK via" not in out[0]:
        raise RuntimeError("could not read subscribers: " + " / ".join(out[:2]))
    return [tuple(x.strip() for x in r) for r in rows if "@" in r[0]]


def send(to: str, subject: str, body: str, creds: dict, token: str) -> None:
    m = EmailMessage()
    m["From"] = f"RightsAtlas <{creds['user']}>"
    m["To"] = to
    m["Subject"] = subject
    m["List-Unsubscribe"] = f"<{link('unsub', to, token)}>"   # mail apps show their own "Unsubscribe" button
    m.set_content(body + "\n--\n" + footer(to, token))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=60) as s:
        s.login(creds["user"], creds["pass"])
        s.send_message(m)


def run(dry: bool = False, today: date | None = None, confirms_only: bool = False) -> str:
    today = today or date.today()
    sent = json.loads(SENT.read_text(encoding="utf-8")) if SENT.exists() else {}
    todo = []
    for email, week, token in confirm_requests():
        key = f"{email}|confirm|{week}"
        if key not in sent:
            todo.append((key, email, "Confirm: e-mails from RightsAtlas again?",
                         f"Someone, probably you, asked for RightsAtlas e-mails at this address, which unsubscribed "
                         f"before. To get them again, click:\n{link('resub', email, token)}\n\n"
                         f"Not you? Do nothing: you stay unsubscribed and we will not ask again this week.\n", token))
    if confirms_only:
        return _send(todo, sent, dry, today)
    titles = {p.stem: json.loads(p.read_text(encoding="utf-8"))["title"] for p in FILMS.glob("*.json")}
    log = json.loads((ROOT / "data" / "drip_state.json").read_text(encoding="utf-8")).get("log", [])
    news = digest(today, log, titles)
    for email, topic, token in subscribers():
        if not topic:   # monthly news: one per address per month
            if news and f"{email}|news|{news[0]}" not in sent:
                todo.append((f"{email}|news|{news[0]}", email, news[1], news[2], token))
            continue
        key = f"{email}|{topic}"
        if key in sent:
            continue
        p = FILMS / f"{topic}.json"
        film = json.loads(p.read_text(encoding="utf-8")) if topic and p.exists() else None
        msg = due(topic, film, today)
        if msg:
            todo.append((key, email, *msg, token))
    return _send(todo, sent, dry, today)


def _send(todo: list, sent: dict, dry: bool, today: date) -> str:
    if dry:
        return f"would send {len(todo)}: " + "; ".join(f"{k.split('|')[1]} -> {s}" for k, _, s, _, _ in todo[:10])
    if not todo:
        return "Reader e-mails sent: 0"
    creds = json.loads(CREDS.read_text(encoding="utf-8"))
    n = 0
    for key, email, subject, body, token in todo[:CAP]:
        try:
            send(email, subject, body, creds, token)
        except Exception as ex:   # one bad address must not stop the rest; it is retried next run
            print(f"send failed for a {key.split('|')[1]} reader: {type(ex).__name__}")
            continue
        sent[key] = today.isoformat()
        SENT.write_text(json.dumps(sent, indent=1), encoding="utf-8")
        n += 1
    left = len(todo) - n
    return f"Reader e-mails sent: {n}" + (f" ({left} still due)" if left else "")


def check() -> None:
    d = date(2027, 1, 1)
    assert due("pd-day-2027", None, date(2026, 12, 31)) is None, "not before the day"
    assert "1931" in due("pd-day-2027", None, d)[0]
    kk = {"id": "king-kong-1933", "title": "King Kong", "year": 1933, "layers": {"print": {"status": "not_pd"}}}
    assert due("king-kong-1933", kk, d) is None, "King Kong is not free in 2027"
    assert "now public domain" in due("king-kong-1933", kk, date(2029, 1, 1))[0]
    wz = {"id": "white-zombie-1932", "title": "White Zombie", "year": 1932, "layers": {"print": {"status": "verified_pd"}}}
    assert due("white-zombie-1932", wz, date(2026, 12, 23)), "an already-free film is due at once"
    assert due("unknown-film", None, d) is None and due("", None, d) is None
    lg = [{"date": "2026-12-05", "film": "a-1920"}, {"date": "2026-11-30", "film": "b-1921"}]
    dg = digest(date(2027, 1, 1), lg, {"a-1920": "A", "b-1921": "B"})
    assert dg[0] == "2026-12" and "/film/a-1920/" in dg[2] and "b-1921" not in dg[2], dg
    assert digest(date(2027, 3, 1), lg, {"a-1920": "A"}) is None
    f = footer("a+b@x.com", "t0k")
    assert "/email/?a=unsub&e=a%2Bb%40x.com&t=t0k" in f and "STOP" not in f, f
    print("notify_subscribers self-check passed")


if __name__ == "__main__":
    if "--check" in sys.argv:
        check()
    else:
        print(run(dry="--dry" in sys.argv, confirms_only="--confirms" in sys.argv))
