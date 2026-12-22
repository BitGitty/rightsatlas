"""notify_subscribers.py: send the e-mails our sign-up boxes promise (12-23 owner: "All", idea #2).

The site has asked for e-mails since 11-22 (film pages: "Get one e-mail when <film> becomes free"; the Class-of
page: "Get the full 1 January <year> list"), but nothing ever sent them. This does, once per address and topic:
  topic "pd-day-YYYY"   -> on/after 1 January YYYY: the new class is free, with the page and the dataset
  topic "<film-id>"     -> when that film's print is public domain (term ran out, or the dossier says verified_pd)
                           ponytail: an "undetermined" film that turns out protected sends nothing yet; the topic
                           does not say which box they used. Add a topic suffix in build.py if that matters.
  no topic (news)       -> not sent here yet (a monthly digest is a separate job)
Sent ones are kept in D:\\rightsatlas-private\\notify_sent.json (private, not the public repo). At most 40 per run.
Mail goes from the AlertMail Gmail account as "RightsAtlas". Every mail says how to stop them.

  python scripts/notify_subscribers.py          # send what is due (the daily status run calls this)
  python scripts/notify_subscribers.py --dry    # list what would be sent, send nothing
  python scripts/notify_subscribers.py --check  # self-test of the decision logic (no network)
"""
import json
import re
import smtplib
import ssl
import subprocess
import sys
from datetime import date
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILMS = ROOT / "data" / "films"
SENT = Path(r"D:\rightsatlas-private\notify_sent.json")
CREDS = Path(r"D:\shared-tools\alertmail\creds.json")
SITE = "https://rightsatlas.net"
CAP = 40
STOP = ("You get this because you asked for it on rightsatlas.net. To stop, reply with the word STOP.\n"
        "RightsAtlas researches US copyright status. It is not legal advice.")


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
    if st == "verified_pd" or yr + 96 <= today.year:
        return (f"{t} ({yr}) is now public domain in the US",
                f"You asked us to tell you: {t} ({yr}) is now public domain in the United States (the film print).\n\n"
                f"Our page shows the evidence, where to watch a free copy, and which parts can still be protected "
                f"(music on modern copies, trademarks, restorations):\n{link}\n")
    return None


def subscribers() -> list:
    sql = ("select email, coalesce(topic,'') from subscribers where site='rightsatlas' and not unsubscribed "
           "order by created")
    out = subprocess.run([sys.executable, "D:/roomkaki/backend/run_sql.py", "-c", sql], capture_output=True,
                         text=True, encoding="utf-8", errors="replace", timeout=60).stdout.splitlines()
    rows = [l.split(" | ") for l in out[2:] if " | " in l]
    if not out or "OK via" not in out[0]:
        raise RuntimeError("could not read subscribers: " + " / ".join(out[:2]))
    return [(r[0].strip(), r[1].strip()) for r in rows if "@" in r[0]]


def send(to: str, subject: str, body: str, creds: dict) -> None:
    m = EmailMessage()
    m["From"] = f"RightsAtlas <{creds['user']}>"
    m["To"] = to
    m["Subject"] = subject
    m.set_content(body + "\n--\n" + STOP)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=60) as s:
        s.login(creds["user"], creds["pass"])
        s.send_message(m)


def run(dry: bool = False, today: date | None = None) -> str:
    today = today or date.today()
    sent = json.loads(SENT.read_text(encoding="utf-8")) if SENT.exists() else {}
    todo = []
    for email, topic in subscribers():
        key = f"{email}|{topic}"
        if key in sent:
            continue
        p = FILMS / f"{topic}.json"
        film = json.loads(p.read_text(encoding="utf-8")) if topic and p.exists() else None
        msg = due(topic, film, today)
        if msg:
            todo.append((key, email, *msg))
    if dry:
        return f"would send {len(todo)}: " + "; ".join(f"{k.split('|')[1]} -> {s}" for k, _, s, _ in todo[:10])
    creds = json.loads(CREDS.read_text(encoding="utf-8"))
    n = 0
    for key, email, subject, body in todo[:CAP]:
        try:
            send(email, subject, body, creds)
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
    print("notify_subscribers self-check passed")


if __name__ == "__main__":
    if "--check" in sys.argv:
        check()
    else:
        print(run(dry="--dry" in sys.argv))
