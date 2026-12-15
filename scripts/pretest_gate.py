"""PRETEST-GATE v1.0 (2026-12-16). Run by daily_research.cmd BEFORE it commits and pushes.

Twice a research draft passed research_one's own gates but broke a site acceptance test, so every deploy
failed: 12-03..12-13 (t16, "95-year rule" on Felix 1919) and 12-14..12-16 (t17, Stanford link on Silver
Dollar 1932). Copying each test into research_one is whack-a-mole. This runs the REAL build + tests on the
working tree; a draft that breaks them is set aside (pending -> data/candidates, refreshed film -> reverted)
and logged as blocked, then the tests run again. Exit 0 = safe to push. Exit 1 = do not push.
    python scripts/pretest_gate.py [--check]"""
import json, re, subprocess, sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CAND, RUNS = ROOT / "data" / "candidates", ROOT / "data" / "research_runs.jsonl"
BAD = re.compile(r"\b(pending|films)/([\w.-]+)\.json")


def sh(*cmd, timeout=900):
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return r.returncode, r.stdout + r.stderr


def culprit(output, changed):
    """Test output + paths changed by this run -> (folder, id) to set aside, or None."""
    for d, i in BAD.findall(output):
        if f"data/{d}/{i}.json" in changed:
            return d, i
    return None


def changed_paths():
    _, out = sh("git", "status", "--porcelain", "--untracked-files=all", "data/pending", "data/films")
    return {line[3:].strip().strip('"') for line in out.splitlines() if line.strip()}


def set_aside(d, i, why):
    p = ROOT / "data" / d / f"{i}.json"
    if d == "pending" and p.exists():
        CAND.mkdir(parents=True, exist_ok=True)
        f = json.loads(p.read_text(encoding="utf-8"))
        (CAND / p.name).write_text(json.dumps({**f, "_blocked": [why]}, ensure_ascii=False, indent=2), encoding="utf-8")
        tracked = sh("git", "ls-files", "--error-unmatch", str(p))[0] == 0
        sh("git", "rm", "-q", "-f", str(p)) if tracked else p.unlink()
    else:
        sh("git", "checkout", "--", str(p))           # a refreshed live film: keep the published version
    with RUNS.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"date": date.today().isoformat(), "id": i, "result": "blocked", "reasons": [why]}) + "\n")


def main():
    for _ in range(6):
        rc, out = sh(sys.executable, "build.py")
        if rc == 0:
            rc, out = sh(sys.executable, "tests/test_acceptance.py")
        if rc == 0:
            print("pretest gate: build + acceptance tests pass")
            return 0
        c = culprit(out, changed_paths())
        if not c:   # can't tell which draft: set this run's drafts aside (no stuck dirty tree), task fails -> deploy guard
            for p in sorted(changed_paths()):
                m = BAD.search(p)
                if m:
                    set_aside(*m.groups(), "set aside: build/tests failed and the culprit was unclear")
            print("pretest gate FAIL (culprit unclear) - this run's drafts set aside:\n" + out[-1500:])
            return 1
        why = "breaks a site acceptance test: " + next(l.strip() for l in out.splitlines() if c[1] in l)[:300]
        print(f"pretest gate: set aside {c[0]}/{c[1]} ({why})")
        set_aside(*c, why)
    print("pretest gate FAIL: still failing after 6 set-asides - not pushing")
    return 1


def check():
    out = "AssertionError: pending/silver-dollar-1932.json: Stanford link for a film renewal"
    assert culprit(out, {"data/pending/silver-dollar-1932.json"}) == ("pending", "silver-dollar-1932")
    assert culprit(out, {"data/pending/other-1940.json"}) is None, "only a file THIS run changed is set aside"
    assert culprit("films/x-1930.json: bad", {"data/films/x-1930.json"}) == ("films", "x-1930")
    print("pretest_gate check ok")


if __name__ == "__main__":
    sys.exit(check() if "--check" in sys.argv else main())
