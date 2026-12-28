"""DEPLOY-GUARD v1.0 (2026-12-13). Owner: "u should be notified and fix right away".
Deploys failed 10 days (12-03..12-13): a research draft tripped test t16, the daily status said FAIL, nobody fixed it.
Hourly (task RA-DeployGuard): if the site deploy has failed twice in a row, save the failing log and start a headless
Claude fixer (scripts/DEPLOY_FIX.md) that fixes the cause, pushes, and mails the owner FIXED:/NEEDS YOU:.
One fixer per 6 h; still failing after 2 fixers -> mail the owner. Free when green (one gh call).
    python scripts/deploy_guard.py [--check] [--dry]"""
import json, os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE, LOG, FAIL = ROOT / "data" / "deploy_guard_state.json", ROOT / "logs" / "deploy_guard.log", ROOT / "logs" / "deploy_fail.log"
CLAUDE = str(Path.home() / "AppData" / "Roaming" / "npm" / "claude.ps1")
TOKEN = r"D:\shared-tools\production_watch\.oauth_token"
ALERT = r"D:\shared-tools\alertmail\alertmail.py"
EXITS = r"D:\shared-tools\taskrun\exits.jsonl"
GAP = 6 * 3600


def decide(runs, st, now):
    """runs: newest first [{id, conclusion}]. Returns 'ok' | 'wait' | 'fix' | 'mail'."""
    done = [r for r in runs if r.get("conclusion") in ("success", "failure")]   # skip running/cancelled
    if not done or done[0]["conclusion"] == "success":
        return "ok"
    if len(done) < 2 or done[1]["conclusion"] != "failure":
        return "wait"                                   # one failure can be a flake; the next push re-tests
    if now - st.get("last_fix", 0) < GAP:
        return "wait"
    return "mail" if st.get("fixers", 0) >= 2 else "fix"


def failing_tasks(rows, since=""):
    """exits.jsonl rows -> RightsAtlas task names whose last 2 runs both failed (12-13: Shorts killed 4 days running).
    Tasks with no run since `since` (ISO) are disabled/retired (RedditWatch, off since 11-14) and skipped."""
    last = {}
    for r in rows:
        if r.get("task", "").startswith(("RightsAtlas", "RA-")):
            last.setdefault(r["task"], []).append((r.get("start", ""), r.get("exit", 0)))
    return sorted(t for t, ex in last.items()
                  if len(ex) >= 2 and ex[-1][1] != 0 and ex[-2][1] != 0 and ex[-1][0] >= since)


def for_issue(st, key):
    """12-16: ONE global fixer count let 2 failed Shorts fixes block every later deploy fix (deploys dead 12-14..12-16,
    6 identical mails). Count fixers per issue: a new issue starts fresh."""
    return st if st.get("issue") == key else {"issue": key}


def log(msg):
    LOG.parent.mkdir(exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {msg}\n")


def mail(text):
    subprocess.run([sys.executable, ALERT, "--name", "RightsAtlas"], input=text, text=True, encoding="utf-8",
                   capture_output=True, timeout=120)


def main(dry=False):
    for _ in range(2):                                  # 12-27: gh hung 120 s on 4 of 10 runs, fine when retried
        try:
            out = subprocess.run(["gh", "run", "list", "--workflow=site.yml", "--limit", "6", "--json", "databaseId,conclusion"],
                                 cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
            break
        except subprocess.TimeoutExpired:
            log("gh run list timed out (60 s)")
    else:
        log("UNKNOWN: GitHub unreachable, deploy state not checked")
        return 0                                        # 12-28: exit 1 made taskrun call the guard itself "failed" and spawn a fixer for a network hang
    if out.returncode:
        log(f"UNKNOWN: gh failed: {out.stderr.strip()[:200]}")
        return 0
    runs = [{"id": r["databaseId"], "conclusion": r["conclusion"]} for r in json.loads(out.stdout)]
    st = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    if decide(runs, {}, time.time()) != "ok":
        st = for_issue(st, "deploy")
    verdict = decide(runs, st, time.time())
    if verdict == "ok":
        rows = [json.loads(x) for x in open(EXITS, encoding="utf-8", errors="replace") if x.startswith("{") and x.rstrip().endswith("}")]
        bad = failing_tasks(rows, time.strftime("%Y-%m-%dT%H:%M", time.gmtime(time.time() - 3 * 86400)))
        if not bad:
            if st:
                log("all green again")
                STATE.unlink()
            return 0
        st = for_issue(st, "tasks:" + ",".join(bad))
        if time.time() - st.get("last_fix", 0) < GAP or dry:
            print("tasks failing:", bad)
            return 0
        if st.get("fixers", 0) >= 2:
            verdict = "mail"
        else:
            FAIL.write_text("RightsAtlas scheduled task(s) failed their last 2 runs: " + ", ".join(bad) + "\n"
                            "Their commands are in D:\\shared-tools\\taskrun\\tasks.json; their exits:\n" +
                            "\n".join([json.dumps(r) for r in rows if r.get("task") in bad][-8:]), encoding="utf-8")
            return launch(st, f"task {', '.join(bad)}")
    if verdict == "wait" or dry:
        print(verdict)
        return 0
    if verdict == "mail":
        if time.time() - st.get("mailed", 0) < 86400:      # one NEEDS YOU mail a day per issue, not every 6 h
            return 0
        st["mailed"] = time.time()
        mail("NEEDS YOU: a RightsAtlas job (site deploy or scheduled task) is still failing after 2 automatic fix "
             "attempts. Ask Claude to look at D:\\rightsatlas\\logs\\deploy_fail.log . "
             "Runs: https://github.com/BitGitty/rightsatlas/actions")
        st["last_fix"] = time.time()
        STATE.write_text(json.dumps(st), encoding="utf-8")
        log("mailed owner: 2 fixers did not fix it")
        return 0
    rid = next(r["id"] for r in runs if r["conclusion"] == "failure")
    tail = subprocess.run(["gh", "run", "view", str(rid), "--log-failed"], cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=180).stdout.splitlines()[-80:]
    FAIL.write_text(f"run https://github.com/BitGitty/rightsatlas/actions/runs/{rid}\n" + "\n".join(tail), encoding="utf-8")
    return launch(st, f"deploy run {rid}")


def launch(st, what):
    start_claude("Follow D:\\rightsatlas\\scripts\\DEPLOY_FIX.md exactly. A RightsAtlas job is failing; "
                 "the failing log is D:\\rightsatlas\\logs\\deploy_fail.log")
    st.update(last_fix=time.time(), fixers=st.get("fixers", 0) + 1)
    STATE.write_text(json.dumps(st), encoding="utf-8")
    log(f"FIXER STARTED for {what} (attempt {st['fixers']})")
    return 0


def start_claude(task):
    """Headless Sonnet, detached, output appended to logs/deploy_guard.log. Also used by money_inbox (Nan's mails)."""
    task = task.replace("'", "''")
    env = dict(os.environ, PROD_KICK="1")
    if os.path.exists(TOKEN):
        env["CLAUDE_CODE_OAUTH_TOKEN"] = open(TOKEN, encoding="utf-8").read().strip()
    cmd = f"& '{CLAUDE}' --model sonnet -p '{task}' --output-format json 2>&1 | Tee-Object -Append -FilePath '{LOG}'"
    subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd],
                     creationflags=0x08000000, env=env, cwd=str(Path.home()))  # home = signed-in profile
    log(f"CLAUDE STARTED: {task[:80]}")


def check():
    F, S = {"conclusion": "failure"}, {"conclusion": "success"}
    assert decide([S, F, F], {}, 0) == "ok"
    assert decide([F, S], {}, 0) == "wait", "one failure = maybe a flake"
    assert decide([{"conclusion": None}, F, F], {}, 1e9) == "fix", "a running deploy is skipped"
    assert decide([F, F], {"last_fix": 1e9 - 60}, 1e9) == "wait", "one fixer per 6 h"
    assert decide([F, F], {"last_fix": 0, "fixers": 2}, 1e9) == "mail", "2 fixers failed -> owner"
    rows = [{"task": "RightsAtlas-Shorts", "exit": 9012}, {"task": "RightsAtlas-Shorts", "exit": 9012},
            {"task": "RA-MoneyInbox", "exit": 1}, {"task": "RA-MoneyInbox", "exit": 0}, {"task": "GG x", "exit": 1},
            {"task": "GG x", "exit": 1}]
    assert failing_tasks(rows) == ["RightsAtlas-Shorts"], "2 fails in a row only, RightsAtlas tasks only"
    old = [{"task": "RightsAtlas-RedditWatch", "start": "2026-11-14T15:08", "exit": 1}] * 2
    assert failing_tasks(old, "2026-12-10") == [], "a task not run for days is retired, not failing"
    st = {"issue": "tasks:RightsAtlas-Shorts", "fixers": 2, "last_fix": 0}
    assert decide([F, F], for_issue(st, "deploy"), 1e9) == "fix", "used-up Shorts fixers must not block a deploy fix"
    assert for_issue(st, "tasks:RightsAtlas-Shorts") is st
    print("deploy_guard check ok")


if __name__ == "__main__":
    sys.exit(check() if "--check" in sys.argv else main("--dry" in sys.argv))
