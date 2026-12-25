"""Spanish twins of the most-searched film pages (owner 12-26: "Proceed with Languages").

  python scripts/translate_es.py --pick          # list the 50 films it would translate, and why
  python scripts/translate_es.py --top 50        # translate those that have no fresh translation
  python scripts/translate_es.py ID [ID ...]     # translate these films
  python scripts/translate_es.py --check         # self-check of the number/URL guard

Only the film's prose is translated (editorial, FAQ, evidence notes, watch labels). Statuses, labels and dates are
never model output: build.py takes them from the same engine as the English page, and renders a twin only while
its source_hash matches the English text (a later English fix silently retires the Spanish page until re-run).
Guard: every number of 3+ digits and every URL in an English string must appear in its Spanish string.
"""
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import build                                    # noqa: E402
import engine                                   # noqa: E402
from research_one import _claude, _json         # noqa: E402

FILMS = ROOT / "data" / "films"
REJECTS = ROOT / "data" / "i18n" / "es_rejects.jsonl"
AUDITS = Path("D:/progress-ledger/audits/rightsatlas_1226_quality")
# 12-26 quality audit: pages with a wrong or unsupported claim stay English-only until fixed (never copy an error)
AUDIT_FLAGGED = {
    "the-public-enemy-1931", "the-maltese-falcon-1931", "frankenstein-1931", "aladdin-and-his-wonderful-lamp-1939",
    "beyond-tomorrow-1940", "the-lost-world-1925", "the-magic-cloak-1914", "monkey-business-1931",
    "the-dawn-patrol-1930", "little-caesar-1931", "the-hollywood-revue-of-1929-1929", "steamboat-bill-jr-1928",
    "charade-1963", "the-golem-1920", "camille-1921", "4-devils-1928", "white-zombie-1932"}
NUM = re.compile(r"\d{3,}")
URL = re.compile(r"https?://\S+")

PROMPT = """Translate these strings from a US copyright reference website into neutral Latin American Spanish.
Reply with ONLY a JSON object: {{"es": [ ... ]}} with exactly {n} strings, in the same order, one per input string.

Rules:
- Translate faithfully. Do not add, drop, soften or strengthen any fact, hedge or legal claim.
- Keep EXACTLY as written: every number, year, date digit, registration or renewal number (e.g. R243591, RE0000279707),
  URL, statute (17 U.S.C. 304), court case name, company name, person's name, archive or catalog name, and film or
  book title (keep the original title; never invent a Spanish title).
- Terms: public domain = dominio público; copyright = derechos de autor; renewal = renovación; registration =
  registro; film print = copia de la película; score = música; Catalog of Copyright Entries = Catalog of Copyright
  Entries (CCE); Content ID stays Content ID.
- Formal "usted", plain and clear sentences.

Strings (JSON):
{strings}
"""


def guard(en, es):
    """'' if the Spanish keeps every 3+ digit number and URL of the English, else the first missing token."""
    for tok in NUM.findall(en) + [u.rstrip(".,;)") for u in URL.findall(en)]:
        if tok not in es:
            return tok
    return ""


def thin(f):
    return (f["layers"]["print"]["status"] == "undetermined"
            and sum(len(L.get("evidence", [])) for L in f["layers"].values()) <= 2)


def pick(n=50):
    """Most Google impressions first (90 days, gsc_rows), then verified films with a player; flagged/thin skipped."""
    films = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in FILMS.glob("*.json")}
    out = subprocess.run([sys.executable, "D:/roomkaki/backend/run_sql.py", "-c",
                          "select substring(page from '/film/([^/]+)/') id, sum(impressions) imp from gsc_rows "
                          "where page like '%/film/%' and day > current_date - 90 group by 1 order by 2 desc"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    ranked = [ln.split(" | ")[0].strip() for ln in out.splitlines()[2:] if " | " in ln]
    ranked += sorted((i for i, f in films.items() if f["layers"]["print"]["status"] == "verified_pd"
                      and any("archive.org/details/" in w.get("url", "") for w in f.get("watch", []))),
                     key=lambda i: films[i]["year"])
    seen, chosen = set(), []
    for i in ranked:
        if i in seen or i not in films or i in AUDIT_FLAGGED or thin(films[i]):
            continue
        seen.add(i)
        chosen.append(i)
    return chosen[:n]


def translate(fid):
    f = json.loads((FILMS / f"{fid}.json").read_text(encoding="utf-8"))
    src = build.es_strings(f)
    uniq = list(dict.fromkeys(src))
    got = _json(_claude(PROMPT.format(n=len(uniq), strings=json.dumps(uniq, ensure_ascii=False, indent=1)),
                        model="sonnet")).get("es", [])
    problem = ""
    if len(got) != len(uniq):
        problem = f"model returned {len(got)} strings for {len(uniq)}"
    else:
        for en, es in zip(uniq, got):
            if not str(es).strip():
                problem = f"empty translation for: {en[:60]}"
            elif miss := guard(en, es):
                problem = f"missing {miss!r} in: {es[:80]}"
            if problem:
                break
    if problem:
        with REJECTS.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"id": fid, "reason": problem}, ensure_ascii=False) + "\n")
        return f"REJECTED {fid}: {problem}"
    out = ROOT / "data" / "i18n" / "es" / f"{fid}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"id": fid, "source_hash": build.es_hash(f), "strings": dict(zip(uniq, got))},
                              ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return f"ok {fid} ({len(uniq)} strings)"


def check():
    assert guard("Renewed R243591 on 12 Oct 1959.", "Renovada R243591 el 12 de octubre de 1959.") == ""
    assert guard("Renewed R243591 in 1959.", "Renovada en 1959.") == "243591"
    assert guard("See https://a.org/x.", "Vea https://a.org/x") == ""
    assert guard("See https://a.org/x.", "Vea el sitio.") == "https://a.org/x"
    f = {"editorial": "A.\n\nB.", "faq": [["Q?", "A."]], "watch": [{"label": "W"}],
         "layers": {k: {"evidence": [{"note": k}]} for k, _ in engine.LAYERS}}
    assert build.es_strings(f)[:4] == ["A.", "B.", "Q?", "A."] and build.es_strings(f)[-1] == "W"
    print("translate_es self-check passed")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--check"]:
        check()
    elif a == ["--pick"]:
        for i, fid in enumerate(pick(), 1):
            print(i, fid)
    else:
        ids = pick(int(a[1])) if a[:1] == ["--top"] else a
        todo = [i for i in ids if build.es_load(json.loads((FILMS / f"{i}.json").read_text(encoding="utf-8"))) is None]
        print(f"{len(ids)} films, {len(todo)} need a translation")
        with ThreadPoolExecutor(2) as ex:   # ponytail: 2 at a time, the PC is shared with video production
            for line in ex.map(translate, todo):
                print(line, flush=True)
