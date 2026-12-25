"""Weekly Google index check (owner 12-25: 'go' for c).

Asks Google's URL Inspection API about every URL in the live sitemap and keeps the answer in
D:/rightsatlas-private/index_status.json (+ .csv). research_status.py shows one line from it daily and
warns when it is older than 9 days (weekly task RightsAtlas-IndexCheck runs it). 12-25 finding: only 149 of 379 pages were indexed.

  python scripts/gsc_index_check.py          # run now
  python scripts/gsc_index_check.py --line   # the report line (reads the last result)
  python scripts/gsc_index_check.py --check  # offline self-check of the line logic
"""
import collections, csv, json, re, sys, urllib.request
from datetime import date
from pathlib import Path

OUT = Path("D:/rightsatlas-private/index_status.json")
API = "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect"
OK = "Submitted and indexed"


def run() -> dict:
    sys.path.insert(0, str(Path(__file__).parent))
    import gsc_pull
    h = {"Authorization": "Bearer " + gsc_pull.access_token(), "Content-Type": "application/json"}
    sm = urllib.request.urlopen("https://rightsatlas.net/sitemap.xml", timeout=60).read().decode()
    rows = []
    for u in re.findall(r"<loc>([^<]+)</loc>", sm):
        body = json.dumps({"inspectionUrl": u, "siteUrl": "sc-domain:rightsatlas.net"}).encode()
        try:
            r = json.load(urllib.request.urlopen(urllib.request.Request(API, body, h), timeout=60))
            st = r["inspectionResult"]["indexStatusResult"].get("coverageState", "?")
        except Exception as e:
            st = f"ERROR {type(e).__name__}"
        rows.append((u, u.split("rightsatlas.net/")[1].split("/")[0] or "home", st))
    prev = json.loads(OUT.read_text()) if OUT.exists() else {}
    res = {"date": date.today().isoformat(), "total": len(rows),
           "counts": dict(collections.Counter(r[2] for r in rows)),
           "prev_indexed": prev.get("counts", {}).get(OK), "prev_date": prev.get("date")}
    OUT.write_text(json.dumps(res, indent=1))
    with open(OUT.with_suffix(".csv"), "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([("url", "kind", "state"), *rows])
    return res


def line(res: dict) -> str:
    c, n = res["counts"], res["total"]
    ok = c.get(OK, 0)
    errs = sum(v for k, v in c.items() if k.startswith("ERROR"))
    trend = f" ({ok - res['prev_indexed']:+d} since {res['prev_date']})" if res.get("prev_indexed") is not None else ""
    s = (f"Google index ({res['date']}): {ok} of {n} pages indexed{trend} · "
         f"{c.get('Crawled - currently not indexed', 0)} crawled-not-indexed · "
         f"{c.get('Discovered - currently not indexed', 0)} discovered · {c.get('URL is unknown to Google', 0)} unknown")
    if errs > n // 2:
        return "WARN Google index check failed: " + s
    return ("WARN " if ok * 100 < n * 60 else "") + s


def report_line() -> str:
    """Read-only: a full check takes ~30 min (379 URLs), longer than the status task's limit, so the weekly task
    RightsAtlas-IndexCheck (Sun 03:00) runs it. A result older than 9 days = that task is not running: WARN."""
    try:
        res = json.loads(OUT.read_text()) if OUT.exists() else None
        if not res:
            return "WARN Google index: no weekly check result yet (task RightsAtlas-IndexCheck)"
        if (date.today() - date.fromisoformat(res["date"])).days >= 9:
            return "WARN Google index check is stale (last " + res["date"] + "): " + line(res)
        return line(res)
    except Exception as ex:
        return f"WARN Google index check failed: {type(ex).__name__}: {str(ex)[:100]}"


def check():
    r = {"date": "2026-12-25", "total": 379, "prev_indexed": None, "prev_date": None,
         "counts": {OK: 149, "Crawled - currently not indexed": 71, "Discovered - currently not indexed": 89,
                    "URL is unknown to Google": 70}}
    s = line(r)
    assert s.startswith("WARN ") and "149 of 379" in s and "71 crawled" in s, s
    r.update(prev_indexed=100, prev_date="2026-12-18", counts={OK: 300})
    s = line(r)
    assert not s.startswith("WARN") and "+200 since 2026-12-18" in s, s
    r["counts"] = {"ERROR HTTPError": 379}
    assert line(r).startswith("WARN Google index check failed"), line(r)
    print("gsc_index_check self-check passed")


if __name__ == "__main__":
    if "--check" in sys.argv:
        check()
    elif "--line" in sys.argv:
        print(report_line())
    else:
        print(line(run()))
