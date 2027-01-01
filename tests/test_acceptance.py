"""RightsAtlas acceptance tests (v4 Part 8). Stdlib asserts, no framework.

  python tests/test_acceptance.py     # runs all; exits non-zero on first failure

Covers the gates this codebase actually enforces (T-01, T-02, T-05, T-06, T-07,
T-08, T-10, T-12, T-13). Publish/CI runs this on every push.
"""
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import engine  # noqa: E402
sys.path.insert(0, str(ROOT / "scripts"))
import promote_candidate as pc  # noqa: E402

FILMS = ROOT / "data" / "films"


def _base(**over):
    f = {"id": "fixture-1935", "title": "Fixture", "year": 1935, "country": "US",
         "layers": {k: {"status": "undetermined", "evidence": []} for k, _ in engine.LAYERS}}
    f.update(over)
    return f


def t01_verified_pd_without_evidence_fails_validate():
    f = _base()
    f["layers"]["print"] = {"status": "verified_pd", "evidence": []}
    assert engine.validate(f), "verified_pd without evidence must produce a validate error"


def t02_likely_pd_is_warn_not_build_fail():
    # phase 1: likely_pd is allowed by validate() (only a build WARNING), not an error
    f = _base()
    f["layers"]["print"] = {"status": "likely_pd", "evidence": []}
    assert engine.validate(f) == [], "likely_pd must NOT be a validate/build error in phase 1"


def _film_with_open_layer(ex):
    """11-22: the fixture used to be his-girl-friday-1940, until research settled its music and the test (and every
    deploy) broke. Pick any live film whose print export is allowed but another layer is still undetermined."""
    for p in sorted((ROOT / "data" / "films").glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        if d["layers"]["print"]["status"] in ("verified_pd", "likely_pd") and \
                any(L.get("status") == "undetermined" for k, L in d["layers"].items() if k != "print"):
            return ex.load(d["id"])
    raise AssertionError("no film with an undetermined non-print layer left to test with")


def t05a_print_export_ok_with_undetermined_score():
    sys.path.insert(0, str(ROOT / "scripts"))
    import export_evidence as ex
    f = _film_with_open_layer(ex)
    p = ex.packet(f, "print")
    assert "Tier A" in p and "NOT legal advice" in p


def t05b_full_export_refused_when_undetermined():
    import export_evidence as ex
    f = _film_with_open_layer(ex)
    try:
        ex.packet(f, "full")
        raise AssertionError("tier B must be refused when a layer is undetermined")
    except ValueError:
        pass


def t06_promote_rejects_search_url_evidence():
    f = _base()
    f["layers"]["print"] = {"status": "verified_pd",
        "evidence": [{"type": "registration", "url": "https://x.org/search?q=a", "note": "n"}]}
    assert any("primary-source" in r for r in pc.gate(f)), "search-URL evidence must be rejected"


def t07_foreign_without_uraa_cannot_be_pd():
    f = _base(country="DE")
    f["layers"]["print"] = {"status": "verified_pd", "evidence": [{"type": "term_expiry", "note": "old"}]}
    assert any("uraa" in r for r in pc.gate(f)), "foreign PD needs uraa_analysis"


def t08_jan1_cutoff_semantics():
    d = date(2026, 7, 15)
    assert engine.pd_term_expired_through_year(d) == 1930, "through 1930 as of 2026"
    assert engine.pd_entering_class_year(d) == 1931, "1931 is the upcoming class as of 2026"
    assert engine.pd_term_expired_through_year(date(2027, 1, 1)) == 1931, "through 1931 on 2027"


def t10_known_renewed_blocked_without_renewal_evidence():
    # queue tags stagecoach known_renewed; a candidate with no renewal cite must be blocked
    f = _base(id="stagecoach-1939", title="Stagecoach", year=1939)
    f["layers"]["print"] = {"status": "verified_pd",
        "evidence": [{"type": "renewal_absence_search", "note": "x", "url": "https://exhibits.stanford.edu/copyrightrenewals"}]}
    reasons = pc.gate(f)
    assert any("known_renewed" in r for r in reasons), f"known_renewed row must be blocked, got {reasons}"


def t12_no_internal_signals_in_public_html():
    site = ROOT / "site"
    if not (site / "queue" / "index.html").exists():
        return  # site not built; skipped
    html = (site / "queue" / "index.html").read_text(encoding="utf-8")
    for leak in ("demand_score", "archetype", "renewal_truth", "priority_rank"):
        assert leak not in html, f"public /queue/ must not leak '{leak}'"


def t13_candidates_are_gitignored():
    r = subprocess.run(["git", "check-ignore", "data/candidates/x.json"], cwd=ROOT,
                       capture_output=True, text=True)
    assert r.returncode == 0, "data/candidates/ must be gitignored"


def t14_blog_schedule_and_links():
    """A future-dated post never ships early; every internal link/image in a live post resolves."""
    import re
    site = ROOT / "site"
    if not (site / "blog" / "index.html").exists():
        return  # site not built; skipped
    film_ids = {p.stem for p in FILMS.glob("*.json")}
    for src in (ROOT / "content" / "blog").glob("????-??-??-*.html"):
        # every post, scheduled or live: its film links and images must exist, or the build on its
        # release day fails and blocks the whole site deploy
        text = src.read_text(encoding="utf-8")
        lines = text.split("\n", 3)
        assert len(lines) == 4 and lines[0].strip() and lines[1].strip(), f"{src.name}: header lines missing"
        for img in [lines[2].partition("|")[0].strip()] + re.findall(r'\{\{BASE\}\}blog/img/([^"]+)"', text):
            assert not img or (ROOT / "content" / "blog" / "img" / img).exists(), f"{src.name}: missing image {img}"
        for fid in re.findall(r'\{\{BASE\}\}film/([^/"]+)/', text):
            assert fid in film_ids, f"{src.name}: links to unknown film {fid}"
        # a post may only link to posts released on or before its own date (2026-11-20: a post linked
        # to a guide scheduled 5 days later, which broke the build the day it went live)
        for slug in re.findall(r'\{\{BASE\}\}blog/([a-z0-9-]+)/', text):
            if slug == "img":
                continue
            target = sorted((ROOT / "content" / "blog").glob(f"????-??-??-{slug}.html"))
            assert target, f"{src.name}: links to unknown post {slug}"
            assert target[0].name[:10] <= src.name[:10], f"{src.name}: links to {slug}, released later"
        live = (site / "blog" / src.stem[11:] / "index.html")
        if date.fromisoformat(src.name[:10]) > date.today():
            assert not live.exists(), f"scheduled post {src.name} was published early"
            continue
        assert live.exists(), f"post {src.name} is due but was not built"
        for ref in re.findall(r'(?:href|src)="/([^"#?]*)"', live.read_text(encoding="utf-8")):
            target = site / ref
            assert target.exists() or (target / "index.html").exists(), f"{src.name}: broken link /{ref}"


def t15_songs_have_sources():
    """Every song dossier names its writers and backs its status with at least one sourced evidence line."""
    for p in sorted((ROOT / "data" / "songs").glob("*.json")):
        s = json.loads(p.read_text(encoding="utf-8"))
        assert s.get("id") == p.stem and s.get("title") and isinstance(s.get("year"), int), f"{p.name}: id/title/year"
        c = s.get("composition", {})
        assert c.get("status") in ("verified_pd", "not_pd", "undetermined") or str(c.get("status")).startswith(
            "enters_pd_"), f"{p.name}: bad status {c.get('status')}"
        assert c.get("evidence") and all(x.get("url", "").startswith("http") for x in c["evidence"]), \
            f"{p.name}: status without a sourced evidence line"
        # 2026-11-21 (audit N3): the term rule depends on the publication year. Pre-1923 = free by Y+76 at the
        # latest (75-year max); from 1923 = Y+96. A Y+96 date on a pre-1923 song was published 22 times.
        st = str(c.get("status"))
        if st.startswith("enters_pd_"):
            want = s["year"] + (76 if s["year"] < 1923 else 96)
            assert int(st.rsplit("_", 1)[1]) <= want, f"{p.name}: {st} is later than the legal maximum {want}"
            for post in (ROOT / "content" / "blog").glob(f"*-song-{s['id']}.html"):
                body = post.read_text(encoding="utf-8")
                for y in re.findall(r"(?:since|on|from) (?:1 January )?(\d{4})", body):
                    assert int(y) <= want, f"{post.name}: says free since {y}, legal maximum is {want}"
        # 2026-11-21 (Crucible R2): URAA restoration needs ALL its conditions; a song text that claims a restoration
        # must state them (the "30 days" US-publication condition is the marker), never a one-condition rule
        if re.search(r"copyright (back|restored)", json.dumps(s, ensure_ascii=False)):
            assert "30 days" in json.dumps(s, ensure_ascii=False), f"{p.name}: URAA restoration stated without its conditions"
        for x in s.get("listen", []):  # only public domain recordings, sourced from Commons
            assert int(x.get("year", 9999)) <= date.today().year - 101, f"{p.name}: listen recording too recent"
            assert x.get("page", "").startswith("https://commons.wikimedia.org/") and \
                x.get("audio", "").startswith("https://upload.wikimedia.org/"), f"{p.name}: listen source must be Commons"
            assert x.get("performer"), f"{p.name}: listen without performer"
        m = s.get("mm")  # Burmese songs: both languages and a sourced Myanmar status
        if m:
            for k in ("label_en", "label_my", "note_en", "note_my"):
                assert m.get(k), f"{p.name}: mm.{k} missing"
            assert any("က" <= ch <= "႟" for ch in m["note_my"]), f"{p.name}: mm.note_my has no Burmese"
            assert m.get("evidence") and all(x.get("url", "").startswith("http") for x in m["evidence"]), \
                f"{p.name}: Myanmar status without a sourced evidence line"


def t_all_live_films_validate():
    errs = []
    for p in sorted(FILMS.glob("*.json")):
        errs += engine.validate(json.loads(p.read_text(encoding="utf-8")))
    assert not errs, f"live dossiers failed validate: {errs}"


def t16_pre1923_no_95_year_term():
    """2026-11-21 (audit N3): works published before 1923 had a 75-year maximum US term (free by 1998 at the
    latest). Dossier prose claimed '95-year term ... expired 2014/2015' 69 times. No pre-1923 film may say that."""
    # 12-23: also "Y + 96" (the 1923+ rule): 15 pre-1923 song posts stated it (the song job flagged them)
    bad = re.compile(r"95[- ]year|95 years|\+ ?9[56]\b", re.I)
    for d in ("films", "pending"):
        for p in sorted((ROOT / "data" / d).glob("*.json")):
            f = json.loads(p.read_text(encoding="utf-8"))
            if f.get("year", 9999) < 1923:
                m = bad.search(json.dumps(f, ensure_ascii=False))
                assert not m, f"{d}/{p.name}: pre-1923 work mentions a 95-year term"
    # posts: the subject is the hero image name (= film id) or the -song-<id> slug
    years = {q.stem: json.loads(q.read_text(encoding="utf-8"))["year"]
             for d in ("films", "pending", "songs") for q in (ROOT / "data" / d).glob("*.json")}
    for p in (ROOT / "content" / "blog").glob("*.html"):
        lines = p.read_text(encoding="utf-8").splitlines()
        song = re.search(r"-song-(.+)$", p.stem)
        wid = song.group(1) if song else (lines[2].split("|")[0].strip()[:-4] if len(lines) > 2 else "")
        y = years.get(wid)
        if y and y < 1923:
            assert not bad.search("\n".join(lines)), f"{p.name}: post on a {y} work mentions a 95-year term"


def t17_no_stanford_for_film_renewals():
    """11-22 (audit R7): 115 film pages sent readers to the Stanford database to check a FILM renewal; it covers
    books only. No film's do-it-yourself links may point there again."""
    for d in ("films", "pending"):
        for p in sorted((ROOT / "data" / d).glob("*.json")):
            f = json.loads(p.read_text(encoding="utf-8"))
            for link in (f.get("renewal_search") or {}).get("diy_links", []):
                assert "stanford.edu" not in str(link.get("url", "")), f"{d}/{p.name}: Stanford link for a film renewal"


def t18_buy_line_unpaid_until_tag_and_skips_lost_films():
    import build
    lost = json.loads((ROOT / "data" / "films" / "4-devils-1928.json").read_text(encoding="utf-8"))
    assert build.buy_line(lost) == "", "a lost film must not get a buy link"
    ok = dict(lost, editorial="", layers=dict(lost["layers"], restorations={"status": "undetermined", "evidence": []}))
    live = build.AMAZON_TAG   # 12-16: was assumed "" -> once Nan's real tag landed, this test rolled it back every run
    try:
        build.AMAZON_TAG = ""
        html_ = build.buy_line(ok)
        assert "tag=" not in html_ and "Not a paid link" in html_ and "sponsored" not in html_, html_
        build.AMAZON_TAG = "x-20"
        paid = build.buy_line(ok)
        assert "tag=x-20" in paid and "sponsored" in paid and "never changes a verdict" in paid, paid
    finally:
        build.AMAZON_TAG = live


def t_term_expiry_flips_on_pd_day():
    """12-23: on 1 Jan 2027 the Class of 1931 must read "public domain", not "No, still protected" (the build's own
    "Not yet: free on" line switches off that day). Print layer only; never earlier; never a later class."""
    from datetime import date as _d
    def film(y, st):
        return {"id": f"x-{y}", "title": "X", "year": y,
                "layers": {k: {"status": st if k == "print" else "not_pd", "evidence": []} for k, _ in engine.LAYERS}}
    assert engine.apply_term_expiry(film(1931, "not_pd"), _d(2026, 12, 31))["layers"]["print"]["status"] == "not_pd"
    f = engine.apply_term_expiry(film(1931, "not_pd"), _d(2027, 1, 1))
    assert f["layers"]["print"]["status"] == "verified_pd" and f["layers"]["print"]["evidence"][0]["type"] == "term_expiry"
    assert f["layers"]["score"]["status"] == "not_pd", "music keeps its own status"
    assert engine.apply_term_expiry(film(1932, "not_pd"), _d(2027, 1, 1))["layers"]["print"]["status"] == "not_pd"
    assert engine.apply_term_expiry(film(1931, "likely_restored"), _d(2027, 1, 1))["layers"]["print"]["status"] == "verified_pd"
    assert not engine.validate(f), engine.validate(f)


def t_later_copyright_date_never_flips_early():
    """2027-01-01: Dr. Jekyll (c) 5 Jan 1932 was shown as free on 1 Jan 2027. A record that says 2028 waits for 2028."""
    from datetime import date as _d
    for i in ("dr-jekyll-and-mr-hyde-1931", "sooky-1931", "arrowsmith-1931"):
        f = json.loads((FILMS / f"{i}.json").read_text(encoding="utf-8"))
        assert engine.term_year(f) == 1932, i
        g = engine.apply_term_expiry(engine.apply_auto_rules(json.loads(json.dumps(f)), _d(2027, 1, 1)), _d(2027, 1, 1))
        assert g["layers"]["print"]["status"] == "not_pd" and not g["auto_notes"], i
        assert engine.apply_term_expiry(f, _d(2028, 1, 1))["layers"]["print"]["status"] == "verified_pd", i


def t_flipped_page_never_says_not_yet():
    """2027-01-01: the Class of 1931 pages said Clear on top and "Not yet" in the Q&A that Google reads."""
    from datetime import date as _d
    for i in ("dracula-1931", "city-lights-1931", "m-1931", "the-public-enemy-1931"):
        f = json.loads((FILMS / f"{i}.json").read_text(encoding="utf-8"))
        g = engine.apply_term_expiry(f, _d(2027, 1, 1))
        assert g["faq"][0][1].startswith("Yes."), i
        assert not [q for q in g["faq"][1:] if re.search(r"not yet|still protected", " ".join(q), re.I)], i
        assert g["editorial"].startswith("Update: this film has been public domain"), i


def t_lost_film_never_says_watch_it_free():
    """2027-01-01: London After Midnight (lost in 1965) was titled "Yes: watch it free" over a slideshow of stills."""
    for p in FILMS.glob("*.json"):
        f = json.loads(p.read_text(encoding="utf-8"))
        text = f.get("editorial", "").lower()
        if "no original print survives" in text or "only lost film" in text:
            assert not f.get("watch"), f"{p.stem}: a lost film lists a copy to watch"


def t_spanish_twin_same_verdict_never_stale():
    """12-26: a Spanish page shows the SAME verdict and layer badges as its English page, and a translation of an
    older English text is never rendered (a fix to the English page retires the twin until it is re-translated)."""
    import tempfile
    import build
    checked = 0
    for p in sorted((ROOT / "data" / "i18n" / "es").glob("*.json")):
        f = json.loads((FILMS / f"{p.stem}.json").read_text(encoding="utf-8"))
        fresh = build.es_load(f)
        if fresh is None:
            continue
        build.ES[f["id"]] = fresh
        g = engine.apply_term_expiry(engine.apply_auto_rules(f))
        ids = frozenset([g["id"]])
        en, es = build.film_page(g, es_ids=ids), build.film_page(g, lang="es", es_ids=ids)
        badges = lambda s: re.findall(r'<span class="badge (\w+)"', s)
        verdict = lambda s: re.search(r'<div class="verdict (\w+)">.*?<strong>(.*?)</strong>', s, re.S).groups()
        assert badges(en) == badges(es), f"{g['id']}: Spanish layer badges differ"
        (ce, le), (cs, ls) = verdict(en), verdict(es)
        assert ce == cs and build.ES_LABEL[le] == ls, f"{g['id']}: Spanish verdict {ls} != English {le}"
        assert '<html lang="es">' in es and f'hreflang="es" href="{build.HOST}{build.BASE}es/film/{g["id"]}/"' in en
        checked += 1
    fx = _base(editorial="One paragraph.")
    keep = build.ES_DIR
    with tempfile.TemporaryDirectory() as d:
        try:
            build.ES_DIR = Path(d)
            (Path(d) / f"{fx['id']}.json").write_text(json.dumps(
                {"source_hash": build.es_hash(fx), "strings": {"One paragraph.": "Un párrafo."}}), encoding="utf-8")
            assert build.es_load(fx) == {"One paragraph.": "Un párrafo."}
            assert build.es_load(dict(fx, editorial="One corrected paragraph.")) is None, "stale twin rendered"
        finally:
            build.ES_DIR = keep
    print(f"      ({checked} Spanish twins checked)")


TESTS = [v for k, v in sorted(globals().items()) if k.startswith(("t0", "t1", "t_"))]


def main() -> int:
    passed = 0
    for fn in TESTS:
        fn()
        passed += 1
        print(f"  ok  {fn.__name__}")
    print(f"{passed}/{len(TESTS)} acceptance tests passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
