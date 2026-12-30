"""MONEY-INBOX v1 (2026-12-03). Owner: Nan owns the money accounts and replies with her Ko-fi link + Amazon Store ID.
Daily: read the owner's inbox (IMAP, the AlertMail app password) for mail FROM her, pull out
  https://ko-fi.com/<name>  and  <store>-20  (strict patterns), check the Ko-fi page answers 200, write
data/money.json, rebuild + run the acceptance tests, commit + push (UTC), and mail the owner what changed.
Nothing found = exit 0 quietly. Already set = no change.

    python scripts/money_inbox.py            # what the daily task runs
    python scripts/money_inbox.py --dry      # show what it would set, change nothing
    python scripts/money_inbox.py --check    # self-test of the parser
"""
import email
import imaplib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MONEY = ROOT / "data" / "money.json"
CREDS = Path(r"D:\shared-tools\alertmail\creds.json")
SEEN = ROOT / "data" / "nan_seen.json"        # gitignored: Message-IDs of her mails already handled
# 12-25 owner: "if she writes mail or telegram u better be able to respond" -> her NON-RightsAtlas mails too
NANMAIL = Path(r"D:\shared-tools\nanmail")
SEEN_OTHER = NANMAIL / "seen.json"
PENDING, HANDLED = NANMAIL / "pending.json", NANMAIL / "handled.log"   # 12-30: started but not answered yet
RAW = {}
sys.path.insert(0, str(Path(__file__).resolve().parent))
SENDER = "nanwiin@gmail.com"
KOFI_RE = re.compile(r"https?://(?:www\.)?ko-fi\.com/([A-Za-z0-9_]{3,40})\b")
TAG_RE = re.compile(r"\b([a-z0-9][a-z0-9-]{1,40}-2[0-9])\b")


def parse(text: str) -> dict:
    """Her reply text -> {'kofi_url', 'amazon_tag'} (only the parts found). Quoted lines (our own e-mail) ignored."""
    own = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith(">"))
    own = own.split("On ")[0] if re.search(r"\nOn .+wrote:", own) else own   # Gmail quote header
    out = {}
    k = [m for m in KOFI_RE.findall(own) if m.lower() not in ("rightsatlas_example",)]
    if k:
        out["kofi_url"] = f"https://ko-fi.com/{k[0]}"
    t = [m for m in TAG_RE.findall(own.lower()) if not m.startswith("rightsatlas-20") or "rightsatlas-20" in own.lower()]
    if t:
        out["amazon_tag"] = t[0]
    # 12-23: her AdSense publisher id ("pub-" + 16 digits, also written "ca-pub-...")
    a = re.findall(r"\b(?:ca-)?(pub-\d{16})\b", own)
    if a:
        out["adsense_pub"] = a[0]
    return out


def body_text(msg) -> str:
    parts = msg.walk() if msg.is_multipart() else [msg]
    for p in parts:
        if p.get_content_type() == "text/plain":
            return p.get_payload(decode=True).decode(p.get_content_charset() or "utf-8", "replace")
    return ""


def fetch_replies() -> list:
    """-> [(message_id, subject, body)] of every mail from Nan since 1 Dec."""
    c = json.loads(CREDS.read_text(encoding="utf-8"))
    m = imaplib.IMAP4_SSL("imap.gmail.com")
    m.login(c["user"], c["pass"])
    m.select("INBOX", readonly=True)
    _, ids = m.search(None, f'(FROM "{SENDER}" SINCE "01-Dec-2026")')
    out = []
    for i in ids[0].split():
        _, data = m.fetch(i, "(RFC822)")
        msg = email.message_from_bytes(data[0][1])
        subj = str(email.header.make_header(email.header.decode_header(msg.get("Subject", ""))))
        out.append((msg.get("Message-ID", "").strip(), subj, body_text(msg)))
        RAW[out[-1][0]] = msg
    m.logout()
    return out


def own_text(text: str) -> str:
    """Her words only: drop quoted lines and everything from the 'On ... wrote:' header."""
    keep = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith(">"))
    return re.split(r"\nOn [^\n]+(?:\n[^\n]+)?wrote:", keep)[0].strip()


def new_messages(msgs, seen):
    """12-16 owner: 'make sure u get notified and act upon her request'. Her 12-14 reply sat unread 2 days
    (only links were parsed, her PayPal problem was never seen). Every new RightsAtlas mail from her -> handled."""
    return [(i, s, t) for i, s, t in msgs if i and i not in seen and "rightsatlas" in s.lower()]


def other_messages(msgs, seen):
    """Her mails that are NOT about RightsAtlas (Cargo Sort bank deposit, anything new)."""
    return [(i, s, t) for i, s, t in msgs if i and i not in seen and "rightsatlas" not in s.lower()]


def pending_step(p, handled_mtime, now):
    """12-30: on 12-29 the headless Claude died on the spend limit, the mail was already marked seen, and her question
    ('job mail before 8 am?') got no answer for 19 h. Answered = a new line in handled.log after the start.
    -> done | wait | retry | retry+mail (owner told once, at the 4th try) | give_up"""
    if handled_mtime > p["first"]:
        return "done"
    if now - p["last"] < 25 * 60:
        return "wait"
    return "give_up" if p["tries"] >= 24 else "retry+mail" if p["tries"] == 3 else "retry"


def start_answer():
    import deploy_guard
    deploy_guard.start_claude("Follow D:\\shared-tools\\nanmail\\NAN_MAIL.md exactly. Nan's new mail is in "
                              "D:\\shared-tools\\nanmail\\latest.txt")


def tell_owner(text):
    subprocess.run([sys.executable, r"D:\shared-tools\alertmail\alertmail.py", "--name", "Nan wrote (not RightsAtlas)"],
                   input=text, text=True, encoding="utf-8")


def still_pending():
    """True = her last mail is not answered yet, so latest.txt must not be overwritten by a newer one."""
    if not PENDING.exists():
        return False
    p, now = json.loads(PENDING.read_text(encoding="utf-8")), time.time()
    step = pending_step(p, HANDLED.stat().st_mtime if HANDLED.exists() else 0, now)
    if step in ("done", "give_up"):
        PENDING.unlink()
        if step == "give_up":
            tell_owner(f"NEEDS YOU: no automatic answer to Nan was possible for 10 hours ({p['subject']}). Please open Claude and say: answer Nan.")
        return False
    if step.startswith("retry"):
        p.update(last=now, tries=p["tries"] + 1); PENDING.write_text(json.dumps(p), encoding="utf-8")
        if step == "retry+mail":
            tell_owner(f"The automatic answer to Nan failed 3 times ({p['subject']}). It keeps trying every 25 minutes. No action needed yet.")
        start_answer()
    return True


def handle_other(msgs):
    """One new non-RightsAtlas mail per run -> headless Claude answers her in the same thread (NAN_MAIL.md).
    First run only records what exists (so old mails are never answered twice)."""
    if not SEEN_OTHER.exists():
        SEEN_OTHER.write_text(json.dumps(sorted(i for i, _, _ in msgs if i)), encoding="utf-8")
        return
    if still_pending():
        return
    seen = set(json.loads(SEEN_OTHER.read_text(encoding="utf-8")))
    fresh = other_messages(msgs, seen)
    if not fresh:
        return
    i, s, t = fresh[0]
    photos = []
    msg = RAW.get(i)
    if msg is not None:
        for n, p in enumerate(msg.walk()):
            if p.get_content_maintype() == "image" and p.get_payload(decode=True):
                f = NANMAIL / f"photo_{n}.{p.get_content_subtype() or 'jpg'}"
                f.write_bytes(p.get_payload(decode=True)); photos.append(str(f))
    head = f"MSGID: {i}\nSUBJECT: {s}\n" + "".join(f"PHOTO: {f}\n" for f in photos)
    (NANMAIL / "latest.txt").write_text(head + "\n" + own_text(t) + "\n", encoding="utf-8")
    subprocess.run([sys.executable, r"D:\shared-tools\alertmail\alertmail.py", "--name", "Nan wrote (not RightsAtlas)"],
                   input=f"Nan wrote ({s}). Claude is answering her in the same thread now.\n\n{own_text(t)}",
                   text=True, encoding="utf-8")
    PENDING.write_text(json.dumps({"subject": s, "first": time.time(), "last": time.time(), "tries": 1}), encoding="utf-8")
    start_answer()
    seen.add(i)
    SEEN_OTHER.write_text(json.dumps(sorted(seen)), encoding="utf-8")


def handle_new(msgs):
    seen = set(json.loads(SEEN.read_text(encoding="utf-8"))) if SEEN.exists() else set()
    fresh = new_messages(msgs, seen)
    for i, s, t in fresh:
        words = own_text(t)
        (ROOT / "logs").mkdir(exist_ok=True)
        (ROOT / "logs" / "nan_latest.txt").write_text(f"Subject: {s}\n\n{words}\n", encoding="utf-8")
        subprocess.run([sys.executable, r"D:\shared-tools\alertmail\alertmail.py", "--name", "RightsAtlas: Nan replied"],
                       input=f"Nan replied ({s}). Claude is acting on it now; you get a second mail with what was done.\n\n{words}",
                       text=True, encoding="utf-8")
        import deploy_guard
        deploy_guard.start_claude("Follow D:\\rightsatlas\\scripts\\NAN_REPLY.md exactly. Nan's new message is in "
                                  "D:\\rightsatlas\\logs\\nan_latest.txt")
        seen.add(i)
        SEEN.write_text(json.dumps(sorted(seen)), encoding="utf-8")
        break                                           # one handler at a time; the next run takes the next mail


def kofi_ok(url: str) -> bool:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 RightsAtlas"})
        return urllib.request.urlopen(req, timeout=20).status == 200
    except Exception:
        return False


def run(*cmd):
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")


def check():
    assert parse("Ko-fi: https://ko-fi.com/rightsatlas\nAmazon: rightsatlas-20") == \
        {"kofi_url": "https://ko-fi.com/rightsatlas", "amazon_tag": "rightsatlas-20"}
    assert parse("thanks!\n\n> Ko-fi: https://ko-fi.com/rightsatlas\n> Amazon: rightsatlas-20") == {}, "quoted text ignored"
    assert parse("my store is nanwin0a-20 ok") == {"amazon_tag": "nanwin0a-20"}
    assert parse("Ko-fi https://ko-fi.com/NanWin_RA") == {"kofi_url": "https://ko-fi.com/NanWin_RA"}
    assert parse("my adsense is ca-pub-1234567890123456") == {"adsense_pub": "pub-1234567890123456"}
    assert parse("pub-123 is too short") == {}
    m = [("<a>", "Re: RightsAtlas: 2 accounts", "x"), ("<b>", "Re: Application for PM", "y"), ("<c>", "RE: RIGHTSATLAS", "z")]
    assert [i for i, _, _ in new_messages(m, {"<c>"})] == ["<a>"], "new + RightsAtlas subject only"
    assert [i for i, _, _ in other_messages(m, {"<x>"})] == ["<b>"], "other = not RightsAtlas, not seen"
    assert own_text("PayPal error\n\nOn Sun, Dec 13, 2026 at 5:24 PM Bit Git <b@x> wrote:\n> Hi") == "PayPal error"
    q = {"first": 1000, "last": 1000, "tries": 1}
    assert pending_step(q, 1500, 1600) == "done" and pending_step(q, 500, 1600) == "wait"
    assert pending_step(q, 500, 1000 + 26 * 60) == "retry" and pending_step({**q, "tries": 3}, 500, 9999) == "retry+mail"
    assert pending_step({**q, "tries": 24}, 500, 99999) == "give_up"
    print("money_inbox self-check passed")


def main() -> int:
    if "--check" in sys.argv:
        check()
        return 0
    msgs = fetch_replies()
    rc = links(msgs)
    if "--dry" not in sys.argv:
        handle_new(msgs)
        handle_other(msgs)
    return rc


def links(msgs) -> int:
    found = {}
    for _, _, t in msgs:
        for k, v in parse(t).items():
            found.setdefault(k, v)
    cur = json.loads(MONEY.read_text(encoding="utf-8"))
    new = {k: v for k, v in found.items() if not cur.get(k)}
    if "kofi_url" in new and not kofi_ok(new["kofi_url"]):
        print(f"ko-fi page does not answer yet: {new.pop('kofi_url')}")
    if not new:
        print(f"nothing new (found: {found or 'no reply yet'})")
        return 0
    if "--dry" in sys.argv:
        print(f"would set: {new}")
        return 0
    cur.update(new)
    MONEY.write_text(json.dumps(cur, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    env = dict(os.environ, SITE_ORIGIN="https://rightsatlas.net")
    b = subprocess.run([sys.executable, "build.py"], cwd=ROOT, env=env, capture_output=True, text=True)
    t = run(sys.executable, "tests/test_acceptance.py")
    if b.returncode or t.returncode:
        MONEY.write_text(json.dumps({**cur, **{k: "" for k in new}}, indent=1) + "\n", encoding="utf-8")
        msg = f"NEEDS YOU: Nan's money links {new} came in but build/tests failed, money.json rolled back:\n{b.stderr[-500:]}{t.stdout[-500:]}"
        # 12-16: this rolled back silently 3 days (exit 1 only); a reply from Nan must never sit unseen
        subprocess.run([sys.executable, r"D:\shared-tools\alertmail\alertmail.py", "--name", "RightsAtlas money"],
                       input=msg, text=True)
        print(msg)
        return 1
    d = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000")
    os.environ.update(GIT_COMMITTER_DATE=d, TZ="UTC")
    run("git", "add", "data/money.json")
    run("git", "commit", "-q", "--date", d, "-m", f"Money links on: {', '.join(new)} (from Nan's reply)")
    run("git", "pull", "-q", "--rebase")
    p = run("git", "push", "-q")
    status = "pushed" if p.returncode == 0 else f"PUSH FAILED: {p.stderr[-300:]}"
    note = f"RightsAtlas money links switched on: {new}. Git: {status}. Live after the next deploy (~5 min)."
    subprocess.run([sys.executable, r"D:\shared-tools\alertmail\alertmail.py", "--name", "RightsAtlas money"],
                   input=note, text=True)
    print(note)
    return 0 if p.returncode == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
