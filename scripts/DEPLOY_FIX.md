# DEPLOY-FIX v1.0 (2026-12-13) — what a headless fixer does when the RightsAtlas deploy is failing

Started by scripts/deploy_guard.py (hourly). Owner 12-13: "u should be notified and fix right away".
Deploys failed 10 days (12-03 → 12-13) because a research draft tripped a test and nobody acted.

1. Read the failing log: `D:\rightsatlas\logs\deploy_fail.log` (tail of `gh run view <id> --log-failed`).
2. Find the ROOT cause. Usually a data file in data/pending, data/films or content/blog that trips a test in
   tests/test_acceptance.py, or a build.py error. Fix the data or the code. NEVER weaken, skip or delete a test.
   If a research draft is wrong and cannot be fixed in a few edits, move it out of the build:
   `git mv data/pending/<id>.json data/quarantine/<id>.json` (keeps the work, ends the block).
3. Prove it locally: `python build.py` then `python tests/test_acceptance.py` → all pass.
4. Commit in UTC (the public repo blocks +0800):
   `set TZ=UTC` / `git commit --date=<UTC ISO>` with message "fix(deploy-guard): <what>", then pull --rebase, push.
5. Mail the owner ONE short plain line, starting with FIXED: or NEEDS YOU: —
   `echo FIXED: <what broke> - <what you changed> | python D:\shared-tools\alertmail\alertmail.py --name RightsAtlas`
   NEEDS YOU only for money, his accounts, or a real decision. Never send a password or token in the mail.
6. Append one line to D:\rightsatlas\logs\deploy_guard.log: `<UTC time> FIXER <FIXED|NEEDS YOU> <what>`.
If the log names a SCHEDULED TASK instead of a deploy: read its command in D:\shared-tools\taskrun\tasks.json and the
log that command writes; find the cause (frozen download with no timeout, expired login, bad data, empty queue) and fix it
in that task's own folder. A login only the owner can renew = NEEDS YOU (say which page to open).
Touch only D:\rightsatlas and the failing task's own folder. Do not start background jobs (this run exits when done).
