"""SAFE-COPY GUIDE v1 (2026-12-03, owner: "proceed with more ways to earn"). Paid download sold on Nan's Ko-fi shop.
Every film whose US film print is verified public domain AND has a free archival copy we checked: the copy to use,
what to watch out for (music, restorations, trademark) in plain words, and the evidence link. Same facts as the
public pages (payment never changes a verdict) - the product is the convenience. Output goes to the PRIVATE folder.

    python scripts/make_pack.py      # -> D:/rightsatlas-private/products/safe-copy-guide-<yyyy-mm>.pdf + .csv
"""
import csv
import glob
import html
import json
import subprocess
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(r"D:\rightsatlas-private\products")
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
SITE = "https://rightsatlas.net"

MUSIC = {"verified_pd": "Original soundtrack is public domain too. A copy with a NEW score is different: check it.",
         "partially_protected": "Careful: many copies carry a newer music score that is still protected. Use the "
                                "free copy listed above or replace the music with your own / public-domain music.",
         "undetermined": "Not confirmed. Safest: replace the music with your own or public-domain music."}
RESTORE = {"verified_pd": "Restorations: no protected restoration found.",
           "partially_protected": "Restorations: modern restorations (Blu-ray, tinted or re-edited versions) can be "
                                  "protected. Use the archive copy, not a disc rip.",
           "undetermined": "Restorations: unknown. Use the archive copy, not a disc rip."}


def films():
    out = []
    for p in sorted(glob.glob(str(ROOT / "data" / "films" / "*.json"))):
        f = json.loads(Path(p).read_text(encoding="utf-8"))
        arch = next((w for w in f.get("watch", []) if "archive.org/details/" in w.get("url", "")), None)
        if f["layers"]["print"]["status"] == "verified_pd" and arch:
            out.append((f, arch))
    return sorted(out, key=lambda x: (x[0]["year"], x[0]["title"]))


def main():
    rows, month = films(), date.today().strftime("%Y-%m")
    OUT.mkdir(parents=True, exist_ok=True)
    e = html.escape
    with (OUT / f"safe-copy-guide-{month}.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["title", "year", "country", "film_print", "music", "story", "restorations", "free_copy",
                    "evidence", "page", "last_verified"])
        for f, a in rows:
            L = f["layers"]
            w.writerow([f["title"], f["year"], f.get("country", "US"), "public domain (verified)",
                        L.get("score", {}).get("status", ""), L.get("story", {}).get("status", ""),
                        L.get("restorations", {}).get("status", ""), a["url"],
                        (L["print"]["evidence"] or [{}])[0].get("url", ""), f"{SITE}/film/{f['id']}/",
                        f.get("last_verified", "")])
    cards = "".join(
        f'<div class="card"><h3>{e(f["title"])} <span>({f["year"]})</span></h3>'
        f'<p class="ok">Film print: public domain in the US (verified). '
        f'<a href="{e((f["layers"]["print"]["evidence"] or [{}])[0].get("url", ""))}">Evidence</a></p>'
        f'<p><b>Free copy to use:</b> <a href="{e(a["url"])}">{e(a["url"])}</a></p>'
        f'<p><b>Music:</b> {e(MUSIC.get(f["layers"].get("score", {}).get("status"), MUSIC["undetermined"]))}</p>'
        f'<p>{e(RESTORE.get(f["layers"].get("restorations", {}).get("status"), RESTORE["undetermined"]))}</p>'
        f'<p class="pg">Full research: <a href="{SITE}/film/{f["id"]}/">{SITE}/film/{f["id"]}/</a> · '
        f'last verified {e(f.get("last_verified", "-"))}</p></div>' for f, a in rows)
    doc = f"""<!doctype html><html><head><meta charset="utf-8"><title>RightsAtlas Safe-Copy Guide</title><style>
body{{font:11pt/1.45 Georgia,serif;color:#1d1d1f;margin:0}} .cover{{height:95vh;display:flex;flex-direction:column;
justify-content:center;padding:0 12mm}} .cover h1{{font-size:30pt;margin:0 0 6mm}} .cover p{{font-size:13pt;max-width:150mm}}
h2{{font-size:16pt;margin:8mm 0 3mm}} .rules li{{margin-bottom:2mm}} .card{{border:1px solid #ccc;border-radius:3mm;
padding:3mm 4mm;margin:0 0 3.5mm;break-inside:avoid}} .card h3{{margin:0 0 1mm;font-size:12.5pt}} .card h3 span{{color:#666;
font-weight:normal}} .card p{{margin:.8mm 0;font-size:9.6pt}} .ok{{color:#1a6b36}} .pg{{color:#666}} a{{color:#1a4f8b;
word-break:break-all}} .page{{padding:0 12mm}} .small{{font-size:9pt;color:#555}}</style></head><body>
<section class="cover"><p class="small">RightsAtlas · {date.today():%B %Y} edition</p>
<h1>{len(rows)} Public Domain Films You Can Use</h1>
<p>The Safe-Copy Guide: for every film, the free copy to use, what to watch out for, and the evidence behind the
answer. Made for YouTubers, editors, teachers and film channels.</p>
<p class="small">Same research as rightsatlas.net, collected in one place. Not legal advice: it is research you can
check, with every source listed. Paying for this guide never changes a verdict.</p></section>
<section class="page"><h2>5 rules that prevent most copyright claims</h2><ol class="rules">
<li><b>Use the archive copy listed here</b>, not a Blu-ray or streaming rip. Modern restorations can carry their own copyright.</li>
<li><b>Watch the music.</b> The film can be free while a newer score on your copy is not. Replace it with your own or public-domain music if unsure.</li>
<li><b>The story can be separate.</b> Each card says when we checked it; the full page lists it layer by layer.</li>
<li><b>Names and logos are trademarks</b>, not copyright. Do not use a character or studio logo as your brand.</li>
<li><b>Outside the USA, rules differ.</b> This guide covers US law only.</li></ol>
<h2>The films (oldest first)</h2>{cards}
<p class="small">Spotted an error? {SITE}/suggest/?kind=correction · Every correction is public at {SITE}/corrections/</p>
</section></body></html>"""
    tmp = Path(tempfile.mkdtemp())
    (tmp / "guide.html").write_text(doc, encoding="utf-8")
    pdf = OUT / f"safe-copy-guide-{month}.pdf"
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", f"--user-data-dir={tmp / 'prof'}", "--no-pdf-header-footer",
                    f"--print-to-pdf={pdf}", (tmp / "guide.html").as_uri()], check=True, timeout=180,
                   capture_output=True)
    print(f"{len(rows)} films -> {pdf} ({pdf.stat().st_size // 1024} KB) + .csv")


if __name__ == "__main__":
    main()
