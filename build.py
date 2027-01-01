"""RightsAtlas static site generator. Python stdlib only.

  python build.py            -> site/ (BASE_URL env for subpath hosting)
Build FAILS on provenance errors (engine.validate) — by design.
"""

import hashlib
import html
import json
import os
import re
import shutil
import sys
from datetime import date
from pathlib import Path
from urllib.parse import quote

import engine
sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))
import seasons  # noqa: E402

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "site"
BASE = os.environ.get("BASE_URL", "/").rstrip("/") + "/"
YEAR = date.today().year
CUTOFF = engine.pd_cutoff_year()
NEXT_CLASS = engine.next_pd_class_year()
# lower-case so canonical/sitemap URLs match the Search Console property (bitgitty.github.io) exactly
HOST = os.environ.get("SITE_ORIGIN", "https://example.org").lower()
# Every "entering-public-domain-YYYY" page ever written stays built. The nav links next
# January's class; until that page is written it falls back to the newest one, so the
# Class-of page never 404s on Public Domain Day (it used to vanish on 1 January).
CLASSES = sorted(int(p.stem.rsplit("-", 1)[1])
                 for p in (ROOT / "content").glob("entering-public-domain-*.html"))
CLASS_YEAR = NEXT_CLASS + 96 if (NEXT_CLASS + 96) in CLASSES or not CLASSES else CLASSES[-1]

DISCLAIMER = (
    "RightsAtlas publishes research about the copyright status of works — "
    "it is not legal advice, and it describes <strong>United States</strong> status only; "
    "other countries' terms differ. Verify independently before commercial use."
)
DISCLAIMER_ES = (
    "RightsAtlas publica investigación sobre el estado de los derechos de autor de las obras: "
    "no es asesoría legal y describe solo la situación en <strong>Estados Unidos</strong>; "
    "los plazos de otros países son distintos. Verifíquelo por su cuenta antes de cualquier uso comercial."
)

# same Supabase project/key the analytics snippet already uses (publishable anon key —
# safe client-side, same trust level as the existing track_view/stats calls).
SUPABASE_URL = "https://uumiwuvbxzmtxuwmutis.supabase.co"
SUPABASE_KEY = "sb_publishable_E2ECaIgR-2fLWAEeDfVnMA_5_balO9b"

# GitHub issue template — kept as the <noscript> / network-failure fallback now that
# /suggest/ submits straight to Supabase (submit_suggestion RPC) for JS-enabled visitors.
SUGGEST_URL = "https://github.com/BitGitty/rightsatlas/issues/new?template=film-suggestion.yml"

# 11-25 owner: earning is a main goal, without hurting trust. Empty = plain search links, no income. Fill in only
# once a payout account exists in a legally allowed name (owner is on an S Pass). The link never touches a verdict.
MONEY = json.loads((ROOT / "data" / "money.json").read_text(encoding="utf-8"))
AMAZON_TAG = MONEY["amazon_tag"]
KOFI = MONEY["kofi_url"].rstrip("/")   # empty = no Support / priority-check buttons anywhere
GUIDE = MONEY.get("guide_url", "")      # Ko-fi shop item: the US$12 Safe-Copy guide (12-16, from Nan)
COMMISSIONS = KOFI and MONEY.get("commissions")   # priority check only once a commission offer is live on Ko-fi
# 12-23 owner: "small ad income accumulates". Nan's own AdSense publisher id ("pub-" + 16 digits; S Pass: the money
# accounts are hers). Empty = no ad code, no ads.txt. Filled from her reply by scripts/money_inbox.py.
ADSENSE = MONEY.get("adsense_pub", "") if re.fullmatch(r"pub-\d{16}", MONEY.get("adsense_pub", "")) else ""
ADSENSE_HEAD = (f'<meta name="google-adsense-account" content="ca-{ADSENSE}">\n'
                f'<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-{ADSENSE}" '
                f'crossorigin="anonymous"></script>\n') if ADSENSE else ""


def buy_line(f):
    """Labelled 'own a restored copy' line under the watch section; skipped for lost films."""
    blob = (f.get("editorial", "") + " ".join(ev.get("note", "") for ev in f["layers"]["restorations"]["evidence"])).lower()
    if "largely lost" in blob or "is lost" in blob:  # ponytail: word match; a structured 'lost' flag if it misfires
        return ""
    q = quote(f'{f["title"]} {f["year"]} blu-ray dvd')
    tag = f"&tag={AMAZON_TAG}" if AMAZON_TAG else ""
    label = ("We may earn a small fee from this link. It never changes a verdict." if AMAZON_TAG
             else "Not a paid link.")
    return (f'<p class="buycopy">Want a restored copy to keep? <a href="https://www.amazon.com/s?k={q}&amp;i=movies-tv{tag}" '
            f'rel="nofollow{" sponsored" if AMAZON_TAG else ""} noopener" target="_blank">Find it on Blu-ray or DVD</a>. '
            f'<span class="packet-note">{label} Restorations can carry their own copyright (see the record above).</span></p>')

# v3 sticky top nav (owner feature A). "class2027" always points at whichever
# entering-public-domain-YYYY page is actually live (CLASS_YEAR, computed above).
# 2026-11-20 owner redesign: 5 main tabs + "More" + an always-visible search button; phones get a ☰ menu.
NAV = [
    ("films", "Films", f"{BASE}films/"),
    ("songs", "Songs", f"{BASE}songs/"),
    ("tools", "Tools", f"{BASE}tools/"),
    ("blog", "Blog", f"{BASE}blog/"),
    ("about", "About", f"{BASE}about/"),
]
NAV_MORE = [
    ("class2027", f"Free on 1 January {CLASS_YEAR}", f"{BASE}entering-public-domain-{CLASS_YEAR}/"),
    ("collections", "Collections", f"{BASE}collections/"),
    ("how", "How we check", f"{BASE}methodology/"),
    ("corrections", "Corrections", f"{BASE}corrections/"),
    ("suggest", "Suggest a title", f"{BASE}suggest/"),
]

# short tab labels for the collections sub-nav (owner feature B) — real names/order,
# keyed by the slugs data/collections.json actually defines.
COLLECTION_SHORT = {
    "halloween-horror": "Halloween",
    "christmas-classics": "Christmas",
    "thanksgiving": "Thanksgiving",
    "new-years-eve": "New Year's Eve",
    "valentines-romance": "Valentine's",
    "independence-day-americana": "Independence Day",
    "class-of-1931": "Class of 1931",
}

# plain-English risk tag for the "Can I..." panel — derived straight from the
# green/amber/red tier engine.guidance() already computes, not a new claim.
RISK_TAG = {"green": "Lower risk", "amber": "Caution", "red": "Higher risk"}


def e(s):
    return html.escape(str(s), quote=True)


def main_nav(current):
    def links(items):
        return "".join(f'<a href="{href}" class="{"tab current" if key == current else "tab"}"'
                       f'{" aria-current=\"page\"" if key == current else ""}>{e(label)}</a>' for key, label, href in items)
    more_cur = " current" if any(k == current for k, _, _ in NAV_MORE) else ""
    return (f'<nav class="mainnav" aria-label="Main">{links(NAV)}'
            f'<details class="more"><summary class="tab{more_cur}">More ▾</summary><div class="moremenu">{links(NAV_MORE)}</div></details></nav>'
            f'<a class="searchbtn" href="{BASE}search/" aria-label="Search films and songs">🔎<span> Search</span></a>'
            f'<details class="mobmenu"><summary aria-label="Menu">☰</summary><nav aria-label="Menu">{links(NAV + NAV_MORE)}</nav></details>')


def collections_subnav(collections, current_slug=None):
    items = [("All collections", f"{BASE}collections/", current_slug is None)]
    for c in collections:
        items.append((COLLECTION_SHORT.get(c["slug"], c["h1"]),
                      f"{BASE}collections/{c['slug']}/", c["slug"] == current_slug))
    links = ""
    for label, href, cur in items:
        cls = "tab sub current" if cur else "tab sub"
        aria = ' aria-current="page"' if cur else ""
        links += f'<a href="{href}" class="{cls}"{aria}>{e(label)}</a>'
    return f'<div class="subnav-wrap"><nav class="subnav" aria-label="Collections">{links}</nav></div>'


def signup_box(text, topic=""):
    """11-22 owner: our own audience (e-mail) that Google's AI answers cannot take. Handled by assets/track.js."""
    return (f'<form class="ra-signup" data-topic="{e(topic)}"><p><strong>✉ {e(text)}</strong></p>'
            f'<div class="ra-row"><label class="sr" for="em-{e(topic or "news")}">E-mail</label>'
            f'<input id="em-{e(topic or "news")}" type="email" required placeholder="you@example.com" autocomplete="email">'
            f'<button type="submit">Notify me</button></div>'
            f'<p class="ra-note">Only your e-mail is stored, never shared. One click to unsubscribe in every e-mail.</p>'
            f'<p class="ra-msg" role="status"></p></form>')


def page(title, desc, body, extra_head="", nav=None, path="", subnav="", card="summary", lang="en"):
    canon = f"{HOST}{BASE}{path}"
    T = (lambda en, sp: sp if lang == "es" else en)
    es_links = (f'<a href="{BASE}es/" class="tab">Películas en español</a>'
                f'<a href="{BASE}" class="tab" hreflang="en" lang="en">English</a>')
    # 12-26: phones hide .mainnav, so the Spanish header also needs the ☰ menu (same as English)
    nav_html = main_nav(nav) if lang == "en" else (
        f'<nav class="mainnav" aria-label="Principal">{es_links}</nav>'
        f'<details class="mobmenu"><summary aria-label="Menú">☰</summary><nav aria-label="Menú">{es_links}</nav></details>')
    head = f"""<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@62..125,400..800&family=IBM+Plex+Mono:wght@400;500&family=Source+Serif+4:opsz,wght@8..60,400;8..60,600&display=swap" rel="stylesheet">
<link rel="canonical" href="{canon}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="RightsAtlas">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{canon}">
<meta name="twitter:card" content="{card}">
<meta name="robots" content="max-image-preview:large">
<meta name="p:domain_verify" content="0a3a02be80579a322d28fc07d6c05c25">
<link rel="alternate" type="application/rss+xml" title="RightsAtlas blog" href="{BASE}blog/feed.xml">
{ADSENSE_HEAD}{extra_head}"""
    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="object-src 'none'; base-uri 'self'; form-action 'self'; upgrade-insecure-requests">
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<link rel="stylesheet" href="{BASE}assets/style.css">
{head}
</head>
<body>
<header class="top">
  <div class="topin">
    <a class="brand" href="{BASE}">
      <span class="bars" aria-hidden="true"><span class="b1"></span><span class="b2"></span><span class="b3"></span><span class="b4"></span><span class="b5"></span></span>
      <span class="word">RightsAtlas</span>
    </a>
    {nav_html}
  </div>
{subnav}</header>
<main>
{body}
</main>
<footer>
  <div class="footin">
    <div class="footleft">
      <p class="disclaimer">{T(DISCLAIMER, DISCLAIMER_ES)}</p>
      <p class="copyright">© {YEAR} RightsAtlas · {T("research last-reviewed dates are shown per page.", "cada página muestra la fecha de su última revisión.")}</p>
    </div>
    <nav class="footnav" aria-label="Footer">
      <a href="{BASE}methodology/">{T("How it works", "Cómo funciona (en inglés)")}</a>
      <a href="{BASE}corrections/">{T("Corrections", "Correcciones")}</a>
      <a href="{BASE}suggest/">{T("Suggestions", "Sugerencias")}</a>
      <a href="{BASE}about/">{T("About", "Acerca de")}</a>
      <a href="{BASE}license-data/">{T("Use our data", "Use nuestros datos")}</a>
      <a href="{BASE}privacy/">{T("Privacy", "Privacidad")}</a>{f'''
      <a href="{KOFI}" rel="noopener" target="_blank">{T("Support the research", "Apoye la investigación")}</a>''' if KOFI else ''}{f'''
      <a href="{GUIDE}" rel="noopener" target="_blank">{T("Safe-Copy Guide (PDF)", "Guía Safe-Copy (PDF, en inglés)")}</a>''' if GUIDE else ''}
    </nav>
  </div>
  <div class="footin follow"><span>{T("Follow us:", "Síganos:")}</span>
    <a href="https://bsky.app/profile/rightsatlas.net" rel="me noopener">Bluesky</a>
    <a href="https://mastodon.social/@rightsatlas" rel="me noopener">Mastodon</a>
    <a href="https://x.com/RightsAtlas" rel="me noopener">X</a>
    <a href="https://www.pinterest.com/rightsatlas/" rel="me noopener">Pinterest</a>
    <a href="{BASE}blog/feed.xml">RSS</a>
  </div>
</footer>
<script src="{BASE}assets/track.js" defer></script>
</body>
</html>"""


def status_badge(status, lang="en"):
    # public UI shows Clear/Unclear/Active; the precise internal status is the tooltip
    label, cls = engine.public_label(status)
    if lang == "es":
        return f'<span class="badge {cls}" title="{e(ES_STATUS[status])}">{e(ES_LABEL[label])}</span>'
    return f'<span class="badge {cls}" title="{e(engine.STATUSES[status][0])}">{e(label)}</span>'


def evidence_list(evidence, tr=None):
    if not evidence:
        return ('<p class="ev none">No primary evidence on file — treated as unverified.</p>' if not tr else
                '<p class="ev none">No hay pruebas primarias en el expediente: se trata como no verificado.</p>')
    items = []
    for ev in evidence:
        link = f' — <a href="{e(ev["url"])}" rel="nofollow noopener">{e(ev.get("source", "source"))}</a>' if ev.get("url") else ""
        items.append(f'<li><span class="evtype">{e(ev.get("type", "note"))}</span> {e(tr(ev["note"]) if tr else ev["note"])}{link}</li>')
    return f'<ul class="ev">{"".join(items)}</ul>'


# 12-26 owner "Proceed with Languages": Spanish twins of the most-searched film pages. The film's prose comes from
# data/i18n/es/<id>.json (scripts/translate_es.py). A twin renders only while its source_hash still matches the
# English text, so a later English correction can never leave a wrong Spanish page live; the status labels are
# never translated data, they come from the same engine as the English page.
ES_DIR = ROOT / "data" / "i18n" / "es"
ES = {}   # film id -> {English string: Spanish string}, filled by build() for fresh translations only
ES_LABEL = {"Clear": "Libre", "Unclear": "Sin confirmar", "Active rights": "Derechos vigentes"}
ES_STATUS = {"verified_pd": "Dominio público verificado", "likely_pd": "Probablemente de dominio público",
             "partially_protected": "Parcialmente protegida", "likely_restored": "Probablemente restaurada (URAA)",
             "not_pd": "No es de dominio público", "undetermined": "Sin determinar"}
ES_LAYERS = {"print": "Copia de la película", "score": "Música", "story": "Historia original / guion",
             "trademark": "Marcas de los personajes", "restorations": "Restauraciones / reediciones"}
ES_RISK = {"green": "Riesgo bajo", "amber": "Precaución", "red": "Riesgo alto"}
ES_FIXED = {   # engine.guidance() and apply_auto_rules() texts (fixed English sentences)
    "Strong public-domain case across print, score and story — reuse and monetization carry the lowest risk profile.":
        "Caso sólido de dominio público en la copia, la música y la historia: reutilizarla y monetizarla es lo de menor riesgo.",
    "One or more rights layers appears protected or restored — reusing this film commercially is risky without "
    "licensing or specific legal advice.":
        "Una o más partes parecen protegidas o restauradas: reutilizar esta película con fines comerciales es "
        "arriesgado sin una licencia o asesoría legal específica.",
    "The film print may be free, but at least one layer (music, story, or restoration) is unresolved — expect "
    "Content ID claims; keep evidence handy and consider removing or replacing the score.":
        "La copia puede ser libre, pero al menos una parte (música, historia o restauración) no está resuelta: espere "
        "reclamos de Content ID; tenga las pruebas a mano y piense en quitar o cambiar la música.",
    "Public-domain case is probable but not fully verified — keep this page's evidence for any dispute.":
        "El dominio público es probable pero no está del todo verificado: guarde las pruebas de esta página para "
        "cualquier disputa.",
    "Watching via the linked archival copies is generally the lowest-risk activity.":
        "Ver las copias de archivo enlazadas suele ser lo de menor riesgo.",
    "Status unclear — the linked copies may not be authorized.":
        "Estado sin confirmar: puede que las copias enlazadas no estén autorizadas.",
    "URAA gate: non-US work in the renewal era without a documented URAA analysis — status downgraded to 'likely "
    "restored' (Uruguay Round Agreements Act; Golan v. Holder, 565 U.S. 302).":
        "Regla URAA: obra no estadounidense de la época de renovaciones sin un análisis URAA documentado; el estado "
        "baja a 'probablemente restaurada' (Uruguay Round Agreements Act; Golan v. Holder, 565 U.S. 302).",
    "Franchise-character trademark flag: copyright expiry does not extinguish trademark rights (see Edgar Rice "
    "Burroughs v. Dynamite; Conan Doyle Estate v. Netflix). Check marks before branded use.":
        "Aviso de marca de personaje: que venza el derecho de autor no extingue los derechos de marca (vea Edgar Rice "
        "Burroughs v. Dynamite; Conan Doyle Estate v. Netflix). Revise las marcas antes de un uso con marca.",
}


def es_strings(f):
    """The English prose a Spanish twin shows, in a fixed order; its hash is the twin's source_hash. Call it on the
    film as stored (before engine rules add their own notes)."""
    out = [p for p in f.get("editorial", "").split("\n\n") if p.strip()]
    for q, a in f.get("faq", []):
        out += [q, a]
    for key, _ in engine.LAYERS:
        out += [ev["note"] for ev in (f["layers"][key].get("evidence") or []) if ev.get("note")]
    out += [w["label"] for w in f.get("watch", []) if w.get("label")]
    return out


def es_hash(f):
    return hashlib.sha256(json.dumps(es_strings(f), ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def es_load(f):
    """{English: Spanish} for a fresh translation of the stored film f, else None (missing or stale)."""
    p = ES_DIR / f"{f['id']}.json"
    if not p.exists():
        return None
    t = json.loads(p.read_text(encoding="utf-8"))
    return t["strings"] if t.get("source_hash") == es_hash(f) else None


def es_tr(fid, s):
    """Spanish for one English string of film fid. KeyError = not translated: the build then skips the twin."""
    if not str(s).strip():
        return s
    if s in ES.get(fid, {}):
        return ES[fid][s]
    if s in ES_FIXED:
        return ES_FIXED[s]
    m = re.fullmatch(r"Published (\d{4}): the longest possible US term, 95 years, ended on 31 December (\d{4})\. "
                     r"The film print has been public domain in the US since 1 January (\d{4}), whether or not it was "
                     r"renewed\. \(The notes below were written before that date\.\)", s)
    if m:
        return (f"Publicada en {m[1]}: el plazo más largo posible en EE. UU., 95 años, terminó el 31 de diciembre de "
                f"{m[2]}. La copia de la película es de dominio público en EE. UU. desde el 1 de enero de {m[3]}, se "
                f"haya renovado o no. (Las notas de abajo se escribieron antes de esa fecha.)")
    m = re.fullmatch(r"Update: this film has been public domain in the US since 1 January (\d{4})\. .*", s)
    if m:
        return (f"Actualización: esta película es de dominio público en EE. UU. desde el 1 de enero de {m[1]}. El texto de "
                f"abajo se escribió antes de esa fecha; donde dice que la película sigue protegida, eso ya terminó. La "
                f"música, la historia, las marcas y las versiones más nuevas son asuntos aparte.")
    if s == "Is this film in the public domain in the US now?":
        return "¿Esta película ya es de dominio público en EE. UU.?"
    m = re.fullmatch(r"Yes\. The film itself has been public domain in the US since 1 January (\d{4}), when .*", s)
    if m:
        return (f"Sí. La película en sí es de dominio público en EE. UU. desde el 1 de enero de {m[1]}, cuando terminó su "
                f"plazo de 95 años. La música, la historia, las marcas y las restauraciones más nuevas son asuntos aparte: "
                f"vea cada respuesta arriba.")
    m = re.fullmatch(r"Published (\d{4}): US copyright term \(95 years\) has expired for works published through "
                     r"(\d{4}) — the film print is public domain in the US by term expiry, regardless of country of "
                     r"origin\.", s)
    if m:
        return (f"Publicada en {m[1]}: el plazo de derechos de autor de EE. UU. (95 años) ya venció para las obras "
                f"publicadas hasta {m[2]}; la copia de la película es de dominio público en EE. UU. por vencimiento "
                f"del plazo, sea cual sea su país de origen.")
    raise KeyError(s[:80])


def es_title_desc(ft, fy, ps, free_on, arch):
    """Google title + description for a Spanish twin: the same answers as the English lines, in Spanish."""
    if arch:
        return (f'¿{ft} ({fy}) es de dominio público? Sí: véala gratis',
                f'Sí: vea {ft} ({fy}) gratis y de forma legal. Su copia es de dominio público verificado en EE. UU.; '
                f'aquí están las pruebas, y la música y la historia que debe revisar antes de reutilizarla.')
    if ps in ("verified_pd", "likely_pd"):
        return (f'¿{ft} ({fy}) es de dominio público? Sí, la película es libre en EE. UU.',
                f'Sí: {ft} ({fy}) es de dominio público en EE. UU. La música, la historia y las restauraciones aún '
                f'pueden estar protegidas; revisamos cada parte, con fuentes.')
    if ps == "not_pd" and free_on and free_on > YEAR:
        return (f'¿{ft} ({fy}) es de dominio público? Todavía no: libre el 1 de enero de {free_on}',
                f'Todavía no. {ft} ({fy}) entra en el dominio público de EE. UU. el 1 de enero de {free_on}. Qué está '
                f'protegido hoy (película, música, historia, marca) y qué ya puede usar, con fuentes.')
    if ps in ("not_pd", "likely_restored"):
        return (f'¿{ft} ({fy}) es de dominio público? No, sigue protegida en EE. UU.',
                f'No: {ft} ({fy}) sigue protegida por derechos de autor en EE. UU. Por qué, hasta cuándo y qué partes '
                f'puede usar, con fuentes.')
    if ps == "partially_protected":
        return (f'¿{ft} ({fy}) es de dominio público? En parte: esto es lo libre',
                f'En parte. Algunas partes de {ft} ({fy}) son libres en EE. UU. y otras no. Cada parte revisada: '
                f'película, música, historia, marca, con fuentes.')
    return (f'¿{ft} ({fy}) es de dominio público? Aún sin confirmar: lo que encontramos',
            f'Aún sin confirmar. Lo que encontramos sobre {ft} ({fy}) hasta ahora, los registros que faltan revisar y '
            f'qué significa si quiere usarla.')


def es_index(films):
    """/es/: the Spanish twins, A to Z."""
    rows = "".join(f'<li><a href="{BASE}es/film/{f["id"]}/">{e(f["title"])}</a> ({f["year"]}) · '
                   f'{e(ES_LABEL[engine.public_label(f["layers"]["print"]["status"])[0]])}</li>'
                   for f in sorted(films, key=lambda f: (f["title"].lower(), f["year"])))
    body = (f'<article class="dossier" lang="es"><h1>¿Es de dominio público? Películas clásicas en español</h1>'
            f'<p class="lead">Revisamos películas clásicas en EE. UU., parte por parte: la película, su música, su '
            f'historia. Cada respuesta muestra de dónde viene.</p>'
            f'<p>{len(films)} películas traducidas al español. El resto del sitio está en '
            f'<a href="{BASE}" hreflang="en" lang="en">inglés</a>.</p><ul class="related">{rows}</ul></article>')
    return page("Películas clásicas de dominio público en EE. UU. (en español)",
                "¿Es de dominio público? Respuestas con fuentes para películas clásicas, en español: la película, "
                "su música y su historia, revisadas por separado.", body,
                extra_head=f'<link rel="alternate" hreflang="es" href="{HOST}{BASE}es/">'
                           f'\n<link rel="alternate" hreflang="en" href="{HOST}{BASE}films/">',
                path="es/", lang="es")


def film_page(f, post=None, related=(), lang="en", es_ids=frozenset()):
    # 12-26: lang="es" renders the Spanish twin from the same template. T() picks the UI text, tr() the film's own
    # prose (data/i18n/es); English output is unchanged apart from the hreflang links when a twin exists.
    es = lang == "es"
    T = (lambda en, sp: sp if es else en)
    tr = (lambda s: es_tr(f["id"], s)) if es else (lambda s: s)
    lab = (lambda st: ES_LABEL[engine.public_label(st)[0]] if es else engine.public_label(st)[0])
    fpath = f"es/film/{f['id']}/" if es else f"film/{f['id']}/"
    g = engine.guidance(f)
    decade = (f["year"] // 10) * 10
    breadcrumb = (f'<nav class="breadcrumb" aria-label="Breadcrumb">'
                  f'<a href="{BASE}films/">Films</a> / <a href="{BASE}films/{decade}s/">{decade}s</a> / '
                  f'<span>{e(f["title"])}</span></nav>') if not es else (
                  f'<nav class="breadcrumb" aria-label="Ruta"><a href="{BASE}es/">Películas en español</a> / '
                  f'<span>{e(f["title"])}</span> · <a href="{BASE}film/{e(f["id"])}/" hreflang="en" lang="en">'
                  f'Read in English</a></nav>')

    rf_rows = "".join(
        f'<div class="rf-row"><span class="rf-label">{e(ES_LAYERS[key] if es else label)}</span>'
        f'{status_badge(f["layers"][key]["status"], lang)}</div>'
        for key, label in engine.LAYERS)
    rightsfacts = f"""<div class="rightsfacts" aria-label="{T("Rights Facts for", "Derechos de")} {e(f["title"])}">
  <div class="rf-title">{T("Rights Facts", "Derechos, parte por parte")}</div>
  <div class="rf-head"><span>{T("Layer", "Parte")}</span><span>{T("US status", "Estado en EE. UU.")}</span></div>
  {rf_rows}
  <p class="rf-note">{T("Verified", "Verificado el")} {e(f.get("last_verified", "—"))} · {T("sources cited per layer · United States only", "fuentes citadas en cada parte · solo Estados Unidos")}</p>
</div>"""

    risk_tag = (lambda tier: ES_RISK[tier] if es else RISK_TAG[tier])
    canpanel = f"""<div class="canpanel">
  <h2>{T("Can I…", "¿Puedo…")}</h2>
  <div class="qrow">
    <div class="qhead"><h3>{T("Watch it (stream the archival copy, share the link)?", "verla (ver la copia de archivo, compartir el enlace)?")}</h3>
      <span class="risktag {g["watch"][0]}">{e(risk_tag(g["watch"][0]))}</span></div>
    <p>{e(tr(g["watch"][1]))}</p>
  </div>
  <div class="qrow">
    <div class="qhead"><h3>{T("Reuse it (remix, upload, monetize)?", "reutilizarla (remezclar, subir, monetizar)?")}</h3>
      <span class="risktag {g["reuse"][0]}">{e(risk_tag(g["reuse"][0]))}</span></div>
    <p>{e(tr(g["reuse"][1]))}</p>
  </div>
</div>"""

    record_rows = "".join(f"""<details>
  <summary>{e(ES_LAYERS[key] if es else label)} <span class="rtoggle">{status_badge(f["layers"][key]["status"], lang)} ▾</span></summary>
  <div class="recbody">{evidence_list(f["layers"][key].get("evidence"), tr if es else None)}</div>
</details>""" for key, label in engine.LAYERS)

    watch_html = ""
    for w in f.get("watch", []):
        watch_html += (f'<li><a href="{e(w["url"])}" rel="nofollow noopener">'
                       f'{e(tr(w["label"]) if "label" in w else T("Watch on archive.org", "Ver en archive.org"))}</a>'
                       f'{" · " + e(w["quality"]) if w.get("quality") else ""}</li>')
    # 11-22 (audit C1/C3, quality audit): "Watch it free" only when the film print is free. Not confirmed -> plain
    # archival list with a caution; protected -> no watch list at all (it would read as our endorsement).
    _ps = f["layers"]["print"]["status"]
    if not watch_html or _ps in ("not_pd", "likely_restored", "partially_protected"):
        watch_section = ""
    elif _ps in ("verified_pd", "likely_pd"):
        watch_section = f'<h2>{T("Watch it free (archival copies)", "Véala gratis (copias de archivo)")}</h2><ul class="watch">{watch_html}</ul>'
    else:
        watch_section = (f'<h2>{T("Archival copies online", "Copias de archivo en línea")}</h2><p class="caution">'
                         + T('Rights not confirmed yet (see the answer '
                             'above). Watching is up to you; do not reuse or republish it until the status is clear.',
                             'Derechos aún sin confirmar (vea la respuesta de arriba). Verla es decisión suya; no la '
                             'reutilice ni la vuelva a publicar hasta que su estado esté claro.')
                         + f'</p><ul class="watch">{watch_html}</ul>')
    # 2026-11-20 owner "go": people search "watch <film> free" far more than "is it public domain".
    # Embed the archive.org player, but only when the print is verified public domain (never on
    # unverified pages: that would read as our endorsement of copying it).
    verified = f["layers"]["print"]["status"] == "verified_pd"
    arch = next((w["url"].rsplit("/details/", 1)[1].strip("/") for w in f.get("watch", [])
                 if "archive.org/details/" in w["url"]), None) if verified else None
    player = (f'<section class="embed watchnow" id="watch"><h2>{T("Watch", "Vea")} {e(f["title"])} ({f["year"]}) {T("free", "gratis")}</h2>'
              f'<iframe loading="lazy" src="https://archive.org/embed/{e(arch)}" title="{e(f["title"])} '
              f'{T("on the Internet Archive", "en el Internet Archive")}" allowfullscreen></iframe>'
              f'<p class="credit">{T("Streamed from the", "Transmitida desde el")} <a href="https://archive.org/details/{e(arch)}" '
              f'rel="nofollow noopener">Internet Archive</a>. '
              + T('The film print is public domain in the US; '
                  'a copy with a newer added score may carry separate music rights.',
                  'La copia de la película es de dominio público en EE. UU.; una copia con una música añadida más '
                  'tarde puede tener sus propios derechos musicales.')
              + '</p></section>') if arch else ""
    faq_html, faq_ld = "", []
    for q, a in f.get("faq", []):
        q, a = tr(q), tr(a)
        faq_html += f"<h3>{e(q)}</h3><p>{e(a)}</p>"
        faq_ld.append({"@type": "Question", "name": q,
                       "acceptedAnswer": {"@type": "Answer", "text": a}})
    notes = "".join(f'<li>{e(tr(n))}</li>' for n in f.get("auto_notes", []))
    embed = ""
    if f.get("youtube_recap"):
        embed = (f'<div class="embed"><h2>{T("Our video on this film", "Nuestro video sobre esta película")}</h2>'
                 f'<iframe loading="lazy" src="https://www.youtube-nocookie.com/embed/{e(f["youtube_recap"])}" '
                 f'title="{T("Video recap", "Resumen en video")}" allowfullscreen></iframe></div>')
    ld = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "Movie", "name": f["title"], "datePublished": str(f["year"]),
             "countryOfOrigin": f.get("country", "US"), "url": f"{HOST}{BASE}{fpath}",
             **({"isAccessibleForFree": True} if arch else {})},
            {"@type": "FAQPage", "mainEntity": faq_ld} if faq_ld else {},
        ],
    }
    if es:
        ld["@graph"][0]["inLanguage"] = "es"
    ps_label = lab(f["layers"]["print"]["status"])
    whyunclear_likely = T('<p class="whyunclear">Why <b>Unclear</b>, not Clear? This film is widely treated as public domain, but we have not yet attached a primary renewal-search citation — so the verdict stays Unclear until that evidence is on this page. The background and notes below describe the widely-understood status; the label above is the conservative, evidence-gated verdict.</p>',
                          '<p class="whyunclear">¿Por qué <b>Sin confirmar</b> y no Libre? Esta película suele considerarse de dominio público, pero aún no hemos adjuntado una cita de una búsqueda primaria de renovación, así que el veredicto sigue Sin confirmar hasta que esa prueba esté en esta página. El contexto y las notas de abajo describen el estado que se acepta en general; la etiqueta de arriba es el veredicto prudente, basado solo en pruebas.</p>')
    whyunclear_und = T('<p class="whyunclear">Why <b>Unclear</b>? We have not yet found the primary record that settles this film (its copyright renewal, or proof there was none). Until that evidence is on this page, treat the film as possibly still protected.</p>',
                       '<p class="whyunclear">¿Por qué <b>Sin confirmar</b>? Aún no hemos encontrado el registro primario que resuelve el caso de esta película (su renovación de derechos de autor, o la prueba de que no la hubo). Hasta que esa prueba esté en esta página, trate la película como posiblemente aún protegida.</p>')
    risk_box = T(f"""<div class="risk">⚠️ <strong>Planning to upload or monetize?</strong> A public-domain film print does
<em>not</em> clear the <a href="#layers">music score, story, or restorations</a> — and the score is
the single most common cause of YouTube Content ID claims. Check every layer, not just the print.{
'  <br><strong>Pre-1972 sound recordings</strong> can be protected under US state law and the Music Modernization Act until 2067 or later — the print being public domain does not free the recorded music.' if f["year"] < 1972 else ''}</div>""",
                 f"""<div class="risk">⚠️ <strong>¿Piensa subirla o monetizarla?</strong> Que la copia de una película sea de dominio público
<em>no</em> libera la <a href="#layers">música, la historia ni las restauraciones</a>, y la música es
la causa más común de reclamos de Content ID en YouTube. Revise cada parte, no solo la copia.{
'  <br><strong>Las grabaciones de sonido anteriores a 1972</strong> pueden estar protegidas por leyes estatales de EE. UU. y por la Music Modernization Act hasta 2067 o más: que la copia sea de dominio público no libera la música grabada.' if f["year"] < 1972 else ''}</div>""")
    hint = T("""<p class="hint">A film is not one copyright — it is several. Each layer below
can be free or protected independently. This is why one-click “public domain”
answers are wrong so often.</p>""", """<p class="hint">Una película no tiene un solo derecho de autor, sino varios. Cada parte de abajo
puede ser libre o estar protegida por separado. Por eso las respuestas rápidas de “dominio público”
se equivocan tan a menudo.</p>""")
    packet = T(f"""<p class="packet"><a href="{BASE}packets/{e(f["id"])}.md" rel="nofollow" download>📄 Download the print-layer research packet (Markdown)</a>
<span class="packet-note">— citations you can attach to a dispute. Not legal advice; print layer only.</span>
· <a href="{BASE}suggest/?kind=correction&amp;page={quote(f"{f['title']} ({f['year']})")}">Spotted an error? Send a correction</a></p>""",
               f"""<p class="packet"><a href="{BASE}packets/{e(f["id"])}.md" rel="nofollow" download>📄 Descargar el expediente de la copia (Markdown, en inglés)</a>
<span class="packet-note">· Citas que puede adjuntar a una disputa. No es asesoría legal; solo la copia de la película.</span>
· <a href="{BASE}suggest/?kind=correction&amp;page={quote(f"{f['title']} ({f['year']})")}">¿Vio un error? Envíe una corrección</a></p>""")
    rel_href = (lambda o: f"{BASE}es/film/{o['id']}/" if es and o["id"] in es_ids else f"{BASE}film/{o['id']}/")
    body = f"""
{breadcrumb}
<article class="dossier"{' lang="es"' if es else ''}>
<h1>{e(f["title"])}</h1>
<p class="lead">{T("Is", "¿Es")} <em>{e(f["title"])}</em> ({f["year"]}) {T("public domain?", "de dominio público?")}</p>
<p class="meta">{T("Country of origin", "País de origen")}: {e(f.get("country", "US"))} · {T("Last verified:", "Última verificación:")}
{e(f.get("last_verified", "—"))} · {T("Researched by RightsAtlas (AI-assisted, with automated evidence and fact checks)", "Investigado por RightsAtlas (con ayuda de IA, con controles automáticos de pruebas y de hechos)")}</p>

<div class="verdict {engine.public_label(f["layers"]["print"]["status"])[1]}">
  <span class="vhead">{T("Film print:", "Copia de la película:")}</span> <strong>{e(ps_label)}</strong>
  <span class="vsub">{T("— this answer is about the film itself only, not its music, story or restorations (see below).", "(esta respuesta trata solo de la película en sí, no de su música, su historia ni sus restauraciones: vea abajo).")}</span>
</div>
{player}
{whyunclear_likely if f["layers"]["print"]["status"] == "likely_pd" else ''}
{whyunclear_und if f["layers"]["print"]["status"] == "undetermined" else ''}

{risk_box}

{hint}
<div class="layercols">{rightsfacts}{canpanel}</div>

{packet}

<section class="record"><h2 id="layers">{T("The record behind each answer", "Las pruebas detrás de cada respuesta")}</h2>{record_rows}</section>
{f'<h2>{T("Automatic rule notes", "Notas de reglas automáticas")}</h2><ul class="notes">{notes}</ul>' if notes else ''}

{watch_section}
{buy_line(f) if not es else ''}

{f'<p class="readpost">{T("Read our article:", "Lea nuestro artículo (en inglés):")} <a href="{BASE}blog/{post["slug"]}/">{e(post["title"])}</a></p>' if post else ''}
<h2>{T("Background", "Contexto")}</h2>
{"".join(f"<p>{e(tr(p))}</p>" for p in f.get("editorial", "").split(chr(10) * 2) if p.strip())}

{f'<h2>{T("Common questions", "Preguntas frecuentes")}</h2>{faq_html}' if faq_html else ''}
{(f'<h2>{T("More films to check", "Más películas para revisar")}</h2><ul class="related">' + "".join(f'<li><a href="{rel_href(o)}">{e(o["title"])}</a> ({o["year"]}) · {e(lab(o["layers"]["print"]["status"]))}</li>' for o in related) + '</ul>') if related else ''}
{f'<p class="readpost">{T("When do other classics become free? See the", "¿Cuándo quedan libres otros clásicos? Vea el")} <a href="{BASE}public-domain-calendar/">{T("public domain calendar", "calendario del dominio público (en inglés)")}</a>.</p>' if f["year"] >= NEXT_CLASS and f["layers"]["print"]["status"] != "verified_pd" else ''}
{embed}
</article>
<script type="application/ld+json">{json.dumps(ld)}</script>"""
    # 11-22 (Search Console: King Kong shown 1,831x, 1 click): people search "is X public domain / when". The Google
    # line must ANSWER: yes / not yet + the date / partly / not confirmed. Brand suffix dropped (titles were cut off).
    ft, fy, ps = f["title"], f["year"], f["layers"]["print"]["status"]
    free_on = engine.term_year(f) + 96 if 1923 <= fy <= 1977 else None      # 95-year term for 1923-1977 works
    if es:
        title, desc = es_title_desc(ft, fy, ps, free_on, arch)
    elif ps in ("verified_pd", "likely_pd"):
        title = f'Is {ft} ({fy}) public domain? Yes, the film is free in the US'
        desc = (f'Yes: {ft} ({fy}) is public domain in the US. The music, story and restorations can still be '
                f'protected; we checked each part, with sources.')
    elif ps == "not_pd" and free_on and free_on > YEAR:
        title = f'Is {ft} ({fy}) public domain? Not yet: free on 1 January {free_on}'
        desc = (f'Not yet. {ft} ({fy}) enters the US public domain on 1 January {free_on}. What is protected now '
                f'(film, music, story, trademark) and what you can already use, with sources.')
    elif ps in ("not_pd", "likely_restored"):
        title = f'Is {ft} ({fy}) public domain? No, still protected in the US'
        desc = (f'No: {ft} ({fy}) is still under US copyright. Why, until when, and which parts you can use, '
                f'with sources.')
    elif ps == "partially_protected":
        title = f'Is {ft} ({fy}) public domain? Partly: here is what is free'
        desc = (f'Partly. Some parts of {ft} ({fy}) are free in the US and some are not. Each part checked: film, '
                f'music, story, trademark, with sources.')
    else:
        title = f'Is {ft} ({fy}) public domain? Not confirmed yet: what we found'
        desc = (f'Not confirmed yet. What we found about {ft} ({fy}) so far, the records still to check, and '
                f'what that means if you want to use it.')
    if arch and not es:
        title = f'Is {ft} ({fy}) public domain? Yes: watch it free'
        desc = (f'Yes: watch {ft} ({fy}) free and legally. Its US film print is verified public domain; here is '
                f'the evidence, plus the music and story layers to check before reuse.')
    # 2026-11-20: share previews + film<->blog internal links (Google ranks pages that link each other)
    img = f'{HOST}{BASE}blog/img/{post["hero"]}' if post else ""
    head = f'<meta property="og:image" content="{img}">\n<meta name="twitter:image" content="{img}">' if img else ""
    if f["id"] in es_ids:   # 12-26: each language names the other (Google pairs them by hreflang, both ways)
        head += (f'\n<link rel="alternate" hreflang="en" href="{HOST}{BASE}film/{f["id"]}/">'
                 f'\n<link rel="alternate" hreflang="es" href="{HOST}{BASE}es/film/{f["id"]}/">'
                 f'\n<link rel="alternate" hreflang="x-default" href="{HOST}{BASE}film/{f["id"]}/">')
    # 11-22: e-mail sign-up, worded for the page's answer
    if es:
        sig = ""   # ponytail: the e-mails are English only; add a Spanish box when Spanish e-mails exist
    elif ps == "not_pd" and free_on and free_on > YEAR:
        sig = signup_box(f"Get one e-mail when {ft} becomes free on 1 January {free_on}", f["id"])
    elif ps in ("verified_pd", "likely_pd"):
        sig = signup_box("New public-domain finds by e-mail, about once a month")
    else:
        sig = signup_box(f"Get an e-mail when we confirm the answer for {ft}", f["id"])
    # 12-03: 0 sign-ups in 9 days with the box at the very end; now right under the answer, where readers are
    body = body.replace('<div class="risk">', sig + '<div class="risk">', 1)
    # 11-22: a page with no answer and almost no evidence stays out of Google until research fills it (thin pages
    # are what Google's "scaled content" demotion targets). It is still reachable on the site.
    if ps == "undetermined" and sum(len(L.get("evidence", [])) for L in f["layers"].values()) <= 2:
        head += '\n<meta name="robots" content="noindex,follow">'
    return page(title, desc, body, extra_head=head, card="summary_large_image" if img else "summary",
                nav="films", path=fpath, lang=lang)


def index_page(films, backlog_count):
    """12-30 (owner go): SHORT home page. It was about 67 phone screens long: the paid guide was the last link and the e-mail box
    12 screens down. The full film and song lists live on /films/ and /songs/ (same links, with sorting)."""
    in_season = [c for c in seasons.in_season() if len(seasons.published(c, {f["id"] for f in films})) >= seasons.MIN_FILMS]
    def callout(c):
        return (f'<section class="callout seasonal"><h2>{e(c["h1"])}</h2><p>{e(c["intro"][0])}</p>'
                f'<p><a href="{BASE}collections/{c["slug"]}/">See what\'s actually free →</a></p></section>')
    first = next((c for c in in_season if c["slug"].startswith("class-of-")), None)   # Public Domain Day news goes on top
    top = callout(first) if first else f"""<section class="callout seasonal"><h2>January 1, {NEXT_CLASS + 96}: the next public domain class</h2>
<p>Every film published in {NEXT_CLASS} enters the US public domain on January 1, {NEXT_CLASS + 96}.
<a href="{BASE}entering-public-domain-{CLASS_YEAR}/">See what's coming →</a></p></section>"""
    seasonal = "".join(callout(c) for c in in_season if c is not first)
    guide = (f"""<section class="callout" id="guide"><h2>Making videos with old films?</h2>
<p><strong>The Safe-Copy Guide</strong> (paid PDF): for each film, the free copy to use, what to watch out for in the music and
restorations, and the evidence. The research on this site stays free.</p>
<a class="suggest-btn" href="{GUIDE}" rel="noopener" target="_blank">See the guide</a></section>""" if GUIDE else "")
    songs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(SONGS.glob("*.json"))] if SONGS.exists() else []
    n_songs = len(songs)
    # the free player was only visible deep inside film pages (owner 2026-11-20): show it on the front page
    famous = ["nosferatu-1922", "metropolis-1927", "steamboat-willie-1928", "night-of-the-living-dead-1968"]
    by_id = {f["id"]: f for f in films}
    def thumb(i):  # our own public-domain still from the blog when we have one, else archive.org's frame
        return (f"{BASE}blog/img/{i}.jpg" if (BLOG / "img" / f"{i}.jpg").exists()
                else f"https://archive.org/services/img/{watch_id(by_id[i])}")
    watch_cards = "".join(
        f'<a class="watchcard" href="{BASE}film/{i}/#watch"><img src="{e(thumb(i))}" '
        f'alt="" loading="lazy"><span>▶ {e(by_id[i]["title"])} ({by_id[i]["year"]})</span></a>'
        for i in famous if i in by_id and watch_id(by_id[i]))
    n_watch = sum(1 for f in films if watch_id(f))
    # 2026-11-21 owner: "put music players together with the film player ... better design by adding artwork".
    # Each card: public-domain artwork (data/song_art.json, Commons sheet-music covers) + a real player on the home page.
    art = json.loads((ROOT / "data" / "song_art.json").read_text(encoding="utf-8")) \
        if (ROOT / "data" / "song_art.json").exists() else {}
    def music_card(s):
        L, a = s["listen"][0], art.get(s["id"])
        pic = (f'<img src="{BASE}{e(a["img"])}" alt="{e(a.get("what", s["title"]))}" loading="lazy">' if a else
               f'<div class="noart" aria-hidden="true"><span>♪</span><b>{s["year"]}</b></div>')
        return (f'<div class="musiccard">{pic}<div class="mc-body"><a href="{BASE}song/{s["id"]}/"><strong>{e(s["title"])}'
                f'</strong></a><span>{e(L["performer"])}, {L["year"]}</span>'
                f'<audio controls preload="none" src="{e(L["audio"])}"></audio></div></div>')
    playable = [s for s in songs if s.get("listen")]   # home shows 3 famous ones; all of them are on /songs/
    listen_cards = "".join(music_card(s) for s in sorted(playable, key=lambda x: x["id"] not in ("charleston-1923", "rhapsody-in-blue-1924", "maple-leaf-rag-1899"))[:3])
    body = f"""<section class="hero">
<div class="hero-main">
<p class="kicker">Free answers, with sources</p>
<h1>Is it public domain?</h1>
<p class="lead">We check classic films and songs in the US, part by part: the film itself, its music, its story.
Every answer shows where it comes from.</p>
<form class="bigsearch" action="{BASE}search/" method="get" role="search">
<label for="hq" class="sr">Search a film or a song</label>
<input id="hq" name="q" type="search" placeholder="Search a film or a song, e.g. Nosferatu" autocomplete="off">
<button type="submit">🔎 Search</button></form>
<div class="homecards">
<a class="homecard" href="{BASE}films/"><b>{len(films)}</b><span>Films</span><small>Which classic films are free, and why</small></a>
<a class="homecard" href="{BASE}songs/"><b>{n_songs}</b><span>Songs</span><small>Songs and recordings, checked separately</small></a>
<a class="homecard" href="{BASE}tools/"><b>4</b><span>Tools</span><small>Calculator, record finder, free movie picker</small></a>
</div>
<p id="ra-usage">🔎 <strong id="ra-usecount">0</strong> research lookups and counting</p>
<script>fetch("https://uumiwuvbxzmtxuwmutis.supabase.co/rest/v1/rpc/stats",{{method:"POST",headers:{{"apikey":"sb_publishable_E2ECaIgR-2fLWAEeDfVnMA_5_balO9b","Authorization":"Bearer sb_publishable_E2ECaIgR-2fLWAEeDfVnMA_5_balO9b","Content-Type":"application/json"}},body:JSON.stringify({{p_site:"rightsatlas"}})}}).then(function(r){{return r.json()}}).then(function(n){{var el=document.getElementById("ra-usecount"),w=document.getElementById("ra-usage");if(el&&w&&Number(n)>0){{el.textContent=Number(n).toLocaleString();w.style.display="block";}}}}).catch(function(){{}});</script>
<p class="coverage">{len(films)} films checked in full ·
<a href="{BASE}queue/">{backlog_count} more films waiting to be researched</a>
<span class="cov-note">(waiting = no answer yet, not a list of free films)</span></p>
</div>
</section>
{top}
<section class="watchfree">
<h2>▶ Watch free classic films</h2>
<p>{n_watch} films on this site are verified public domain in the US, and you can watch them right here, free.</p>
<div class="watchgrid">{watch_cards}</div>
<p><a href="{BASE}films/?watch=1">See all {n_watch} films you can watch free →</a></p>
</section>
<section class="signup-home">{signup_box('New public-domain finds by e-mail, about once a month')}</section>
{guide}
<section class="watchfree listenfree" id="listen">
<h2>♪ Listen free: old recordings that are public domain</h2>
<p>US recordings published before {YEAR - 100} are free. Press play right here; tap a title for the full story.</p>
<div class="musicgrid">{listen_cards}</div>
<p><a href="{BASE}songs/">All {n_songs} songs, {len(playable)} you can play here →</a></p>
</section>
{seasonal}
<section class="callout tools-callout">
<h2>Free tools</h2>
<ul>
<li><a href="{BASE}tools/#calculator">Public domain calculator</a>: enter a year and country, get the likely US status.</li>
<li><a href="{BASE}tools/#renewal-finder">Renewal record finder</a>: open the exact copyright catalog pages for any 1931-1963 film.</li>
<li><a href="{BASE}tools/#movie-night">Free movie night picker</a>: a random verified public domain film, ready to watch.</li>
<li><a href="{BASE}tools/#by-year">What becomes public domain each year</a>, and <a href="{BASE}blog/">our blog</a>: a new sourced post every day.</li>
<li><a href="{BASE}songs/">Public domain songs</a>: famous songs checked with sources, like the songs of 1931 that became free on 1 January 2027.</li>
</ul>
</section>
<section class="suggest">
<h2>Missing a film? Spotted something wrong?</h2>
<p>RightsAtlas grows from the community. Suggest a film to research, flag a broken
link or error, or pitch a feature — it goes straight to our research queue.</p>
<a class="suggest-btn" href="{BASE}suggest/">💡 Suggest a film or improvement</a>
</section>"""
    return page("Is it public domain? Free checks of classic films and songs — RightsAtlas",
                "Free, sourced answers: is a classic film or song public domain in the US? We check the film, "
                "its music and its story separately, and link a free copy to watch where the film is free.",
                body, nav=None, path="")


def collection_page(c, by_id, collections):
    fs = sorted((by_id[i] for i in seasons.published(c, set(by_id))), key=lambda f: (f["year"], f["title"]))
    short = {"print": "Film print", "score": "Music", "story": "Story", "trademark": "Trademarks",
             "restorations": "Restorations"}
    head = "".join(f"<th>{short.get(k, lbl)}</th>" for k, lbl in engine.LAYERS)
    rows = "".join(
        f'<tr><td><a href="{BASE}film/{f["id"]}/">{e(f["title"])}</a></td><td>{f["year"]}</td>'
        + "".join(f'<td>{status_badge(f["layers"][k]["status"])}</td>' for k, _ in engine.LAYERS)
        + "</tr>" for f in fs)
    intro = "".join(f"<p>{e(x)}</p>" for x in c["intro"])
    body = f"""<h1>{e(c["h1"])}</h1>
{intro}
<div class="tablewrap"><table class="listing">
<tr><th>Film</th><th>Year</th>{head}</tr>
{rows}</table></div>
<p class="backlink">{len(fs)} films · <a href="{BASE}collections/">all collections</a> ·
<a href="{BASE}films/">all researched films</a></p>"""
    return page(f'{c["title"]} ({YEAR}) — RightsAtlas', c["description"], body,
                nav="collections", path=f'collections/{c["slug"]}/',
                subnav=collections_subnav(collections, c["slug"]))


def collections_index(collections, by_id):
    items = "".join(
        f'<li><a href="{BASE}collections/{c["slug"]}/">{e(c["h1"])}</a> '
        f'({len(seasons.published(c, set(by_id)))} films)</li>' for c in collections)
    body = f"""<h1>Collections</h1>
<p>Classic films grouped by season and theme, each checked layer by layer.</p>
<ul>{items}</ul>"""
    return page("Collections — RightsAtlas", "Seasonal and themed collections of classic films "
                "with their US public-domain status, layer by layer.", body,
                nav="collections", path="collections/",
                subnav=collections_subnav(collections, None))


def watch_id(f):
    """archive.org id of a free copy, only when the film print is verified public domain (else None)."""
    if f["layers"]["print"]["status"] != "verified_pd":
        return None
    return next((w["url"].rsplit("/details/", 1)[1].strip("/") for w in f.get("watch", [])
                 if "archive.org/details/" in w["url"]), None)


def films_index(films):
    rows = ""
    for f in sorted(films, key=lambda x: (x["year"], x["title"])):
        p = f["layers"]["print"]["status"]
        w = watch_id(f)
        rows += (f'<tr{" class=\"canwatch\"" if w else ""}><td><a href="{BASE}film/{f["id"]}/">{e(f["title"])}</a></td>'
                 f'<td>{f["year"]}</td><td>{e(f.get("country", "US"))}</td>'
                 f'<td>{status_badge(p)}</td><td>{f"<a class=\"watchtag\" href=\"{BASE}film/{f["id"]}/#watch\">▶ Watch free</a>" if w else ""}</td></tr>')
    n_watch = sum(1 for f in films if watch_id(f))
    decades = sorted({(f["year"] // 10) * 10 for f in films})
    dec_links = " · ".join(f'<a href="{BASE}films/{d}s/">{d}s</a>' for d in decades)
    body = f"""<h1>All films we have checked</h1>
<p class="decnav">Browse by decade: {dec_links}</p>
<p class="decnav">Still protected? See <a href="{BASE}public-domain-calendar/">when each film becomes free</a>.
Surprises: <a href="{BASE}already-free/">famous films that are already free</a>. Making videos? <a href="{BASE}free-footage/">Free footage to download</a>.</p>
<p><label class="inclq"><input type="checkbox" id="onlywatch"> Show only the {n_watch} films you can watch free here</label></p>
<p class="sorthint">Click a column heading to sort.</p>
<div class="tablewrap"><table class="listing" id="filmtable">
<tr><th data-s="text">Title ↕</th><th data-s="num">Year ↕</th><th data-s="text">Origin ↕</th><th data-s="text">Is the film free? ↕</th><th data-s="text">Watch ↕</th></tr>
{rows}</table></div>
<script>document.getElementById('onlywatch').onchange=function(){{var on=this.checked;
document.querySelectorAll('#filmtable tr:not(:first-child)').forEach(function(r){{r.hidden=on&&!r.classList.contains('canwatch');}});}};
if(/watch=1/.test(location.search)){{var c=document.getElementById('onlywatch');c.checked=true;c.onchange();}}</script>
<script>
(function() {{
  var t = document.getElementById('filmtable'), asc = {{}};
  t.rows[0].querySelectorAll('th').forEach(function(th, i) {{
    th.style.cursor = 'pointer';
    th.onclick = function() {{
      asc[i] = !asc[i];
      var rows = Array.prototype.slice.call(t.rows, 1);
      rows.sort(function(a, b) {{
        var x = a.cells[i].textContent.trim(), y = b.cells[i].textContent.trim();
        if (th.dataset.s === 'num') {{ x = +x; y = +y; return asc[i] ? x - y : y - x; }}
        return asc[i] ? x.localeCompare(y) : y.localeCompare(x);
      }});
      rows.forEach(function(r) {{ t.appendChild(r); }});
    }};
  }});
}})();
</script>"""
    return page("All films we have checked — RightsAtlas",
                f"Every classic film RightsAtlas has checked, with its US public domain status. {n_watch} can be "
                f"watched free.", body, nav="films", path="films/")


def decade_hub(decade, films):
    fs = sorted(films, key=lambda x: x["title"])
    cards = ""
    for f in fs:
        pl, cls = engine.public_label(f["layers"]["print"]["status"])
        cards += (f'<a class="card {cls}" href="{BASE}film/{f["id"]}/">'
                  f'<strong>{e(f["title"])}</strong><span>{f["year"]} · {e(pl)}</span></a>')
    breadcrumb = (f'<nav class="breadcrumb" aria-label="Breadcrumb">'
                  f'<a href="{BASE}films/">Films</a> / <span>{decade}s</span></nav>')
    body = f"""{breadcrumb}
<h1>{decade}s films — US copyright status</h1>
<p>Evidence-backed US copyright status for {len(fs)} researched film{'s' if len(fs)!=1 else ''}
from the {decade}s — each with sources and a part-by-part answer. This is a
research list, <strong>not</strong> a public-domain list: “Clear” means the film print is public
domain in the US, “Unclear” means researched-but-not-yet-evidenced, “Active rights” means
protected. Always check the music and story layers before reuse.</p>
<div class="grid">{cards}</div>
<p class="backlink"><a href="{BASE}films/">← all researched films</a></p>"""
    return page(f"{decade}s Films — US Copyright Status · RightsAtlas",
                f"US copyright status of {decade}s films — layer-by-layer, evidence-backed, "
                f"with renewal records and watch links. A research list, not a PD list.", body,
                nav="films", path=f"films/{decade}s/")


def calendar_page(films):
    """12-23: our top Google queries are "when will King Kong be public domain". One page answers it for every
    checked film that is still protected: grouped by the 1 January its 95-year US term ends (publication year + 96).
    Only dossiers whose print is not already free; the date is the latest possible one (the dossier says if sooner)."""
    waiting = [f for f in films if engine.term_year(f) >= NEXT_CLASS and f["layers"]["print"]["status"] != "verified_pd"]
    by_year = {}
    for f in sorted(waiting, key=lambda f: (f["year"], f["title"])):
        by_year.setdefault(engine.term_year(f) + 96, []).append(f)
    sections = ""
    for y in sorted(by_year):
        items = "".join(f'<li><a href="{BASE}film/{f["id"]}/">{e(f["title"])}</a> ({f["year"]})</li>'
                        for f in by_year[y])
        cls = (f' (<a href="{BASE}entering-public-domain-{y}/">the full Class of {y - 96}</a>)' if y in CLASSES else "")
        sections += f'<h2 id="y{y}">Free on 1 January {y}{cls}</h2>\n<ul class="cal">{items}</ul>\n'
    years = " · ".join(f'<a href="#y{y}">{y}</a>' for y in sorted(by_year))
    body = f"""<article class="dossier">
<h1>Public domain calendar: when classic films become free</h1>
<p class="lead">In the United States a film published from {NEXT_CLASS} to 1977 stays protected for 95 years: it becomes public
domain on 1 January of the 96th year after it came out. Here is every film we have checked that is still protected,
by the day it becomes free.</p>
<p class="meta">This is the <strong>latest</strong> possible date. A film whose copyright was never renewed may already be
free (like <a href="{BASE}film/white-zombie-1932/">White Zombie</a>): each dossier shows the records. Trademarks, music and
remakes can stay protected after the date. Jump to: {years}</p>
{sections}
<p class="backlink"><a href="{BASE}films/">← all researched films</a></p>
</article>"""
    return page("Public domain calendar: when classic films enter the public domain (US) · RightsAtlas",
                f"When does a classic film become public domain? {len(waiting)} checked films by the year their US "
                f"copyright ends, from {min(by_year) if by_year else ''} on: King Kong, Freaks, Scarface and more, "
                f"with sources.", body, nav="films", path="public-domain-calendar/")


_WHY_FREE = {"cce_entry": "its copyright was never renewed (no renewal in the Catalog of Copyright Entries)",
             "renewal_absence_search": "its copyright was never renewed (official renewal search came back empty)",
             "notice_failure": "it was published without a valid copyright notice",
             "notice_failure_doc": "it was published without a valid copyright notice"}


def _layer_label(f, layer):
    return engine.public_label(f["layers"].get(layer, {}).get("status", "undetermined"))[0]


def already_free_page(films):
    """12-23 owner idea #3: famous films people assume are protected but are free. Only post-1930 films whose print is
    verified_pd in our own dossiers; the reason comes from the evidence type, the music layer is shown beside it."""
    # year > CUTOFF: a film free by plain term expiry (the Class of 1931 from 2027) is not a surprise
    fs = sorted((f for f in films if f["year"] > CUTOFF and f["layers"]["print"]["status"] == "verified_pd"),
                key=lambda f: f["year"])
    items = "".join(
        f'<li><h3><a href="{BASE}film/{f["id"]}/">{e(f["title"])}</a> ({f["year"]})</h3>'
        f'<p>Free because {e(_WHY_FREE.get((f["layers"]["print"]["evidence"] or [{}])[0].get("type"), "our dossier shows the record"))}. '
        f'Music on it: <strong>{e(_layer_label(f, "score"))}</strong>.</p></li>' for f in fs)
    body = f"""<article class="dossier">
<h1>{len(fs)} famous films you probably thought were protected, but are public domain</h1>
<p class="lead">Most US films from after 1930 are still under copyright. These are not: each one fell into the public
domain early, because a studio forgot to renew it or left off the copyright notice. Every entry links to our dossier with
the record we checked.</p>
<p class="meta">The film print is free; check the music line before you reuse a copy, since a score or a modern
soundtrack can still be protected. US status only. Not legal advice.</p>
<ol class="freelist">{items}</ol>
<p>Looking for footage to use? See <a href="{BASE}free-footage/">free public domain footage for video creators</a>.
Waiting for a film? See the <a href="{BASE}public-domain-calendar/">public domain calendar</a>.</p>
</article>"""
    return page(f"{len(fs)} famous films that are already public domain (and why) · RightsAtlas",
                f"{', '.join(f['title'] for f in fs[:4])} and more: famous post-1930 films that fell into the US public "
                f"domain early. The record behind each one, and what about the music.", body, nav="films",
                path="already-free/")


def footage_page(films, coll_of, coll_title):
    """12-23 owner idea #5: video creators need free clips. Every film whose print is verified_pd and that has an
    archive.org copy, by theme (our collections) then decade, with the music status beside it."""
    fs = [f for f in films if f["layers"]["print"]["status"] == "verified_pd"
          and any("archive.org/details/" in w.get("url", "") for w in f.get("watch", []))]
    groups = {}
    for f in sorted(fs, key=lambda f: (f["year"], f["title"])):
        slugs = sorted(coll_of.get(f["id"], set()) & set(coll_title))
        groups.setdefault(coll_title[slugs[0]] if slugs else f"{f['year'] // 10 * 10}s films", []).append(f)
    def row(f):
        url = next(w["url"] for w in f["watch"] if "archive.org/details/" in w.get("url", ""))
        return (f'<li><a href="{BASE}film/{f["id"]}/">{e(f["title"])}</a> ({f["year"]}) · '
                f'<a href="{e(url)}" rel="noopener">download at the Internet Archive</a> · music: {e(_layer_label(f, "score"))}</li>')
    order = sorted(groups, key=lambda g: (bool(re.fullmatch(r"\d{4}s films", g)), g.lower()))
    sections = "".join(f'<h2>{e(g)}</h2><ul class="footage">{"".join(row(f) for f in groups[g])}</ul>' for g in order)
    body = f"""<article class="dossier">
<h1>Free public domain film footage for video creators</h1>
<p class="lead">{len(fs)} classic films whose film print we have verified as public domain in the US, each with a free
copy to download at the Internet Archive. Use them in videos, edits, essays and remixes.</p>
<p class="meta">Before you publish: the <strong>music</strong> on a copy can be protected even when the images are free (see the
music line), and YouTube's Content ID can still claim a free film; our dossier gives you the record to dispute it.
US status only. Not legal advice.</p>
{sections}
<p>Also see the <a href="{BASE}already-free/">famous films that are already free</a>.</p>
</article>"""
    return page("Free public domain film footage for YouTube and video creators · RightsAtlas",
                f"{len(fs)} classic films verified public domain in the US, with free downloads: horror, Christmas, "
                f"silent comedy and more, with the music status of each.", body, nav="films", path="free-footage/")


def queue_page(backlog):
    # public backlog view: Title / Year / Status only — NO archetype, demand, or renewal_truth.
    rows = ""
    for r in sorted(backlog, key=lambda x: (x["year"], x["title"])):
        rows += (f'<tr id="{e(r["id"])}"><td>{e(r["title"])}</td>'
                 f'<td>{r["year"]}</td><td class="unr">not researched</td></tr>')
    body = f"""<h1>Films waiting to be researched (<em>not</em> a list of free films)</h1>
<p class="hint">These are titles queued for future research. <strong>A row here means
nothing about a film's copyright status</strong> — we have not verified it. Only the
Only <a href="{BASE}films/">films we have checked</a> have answers, with sources.
Want one prioritised? <a href="{BASE}suggest/?kind=film">Suggest it →</a></p>
<div class="tablewrap"><table class="listing queue" id="queuetable">
<tr><th>Title</th><th>Year</th><th>Status</th></tr>
{rows}</table></div>
<button id="qmore" type="button">Show more</button>
<script>
(function() {{
  var rows = Array.prototype.slice.call(document.querySelectorAll('#queuetable tr')).slice(1);
  var shown = 0, STEP = 50, btn = document.getElementById('qmore');
  function render() {{
    rows.forEach(function(r, i) {{ r.style.display = i < shown ? '' : 'none'; }});
    btn.style.display = shown >= rows.length ? 'none' : '';
    btn.textContent = 'Show more (' + (rows.length - shown) + ' left)';
  }}
  function more() {{ shown = Math.min(shown + STEP, rows.length); render(); }}
  btn.addEventListener('click', more);
  more();
  // if the URL targets a specific row, reveal up to it and scroll
  if (location.hash) {{
    var idx = rows.findIndex(function(r) {{ return '#' + r.id === location.hash; }});
    if (idx >= 0) {{ shown = Math.min(rows.length, Math.max(shown, idx + 1)); render();
      var el = document.getElementById(location.hash.slice(1)); if (el) el.scrollIntoView(); }}
  }}
}})();
</script>"""
    return page("Films waiting to be researched — RightsAtlas",
                "Titles queued for future copyright research. Not a public-domain list — "
                "no answers here yet; only checked films have answers.", body,
                extra_head='<meta name="robots" content="noindex">', nav="films", path="queue/")


def corrections_page(corrections):
    if corrections:
        rows = ""
        for c in sorted(corrections, key=lambda x: x["date"], reverse=True):
            fid = c.get("film_id")
            title = (f'<a href="{BASE}film/{e(fid)}/">{e(c.get("title", fid))}</a>'
                     if fid else e(c.get("title", "—")))
            rows += (f'<tr><td>{e(c["date"])}</td><td>{title}</td>'
                     f'<td>{e(c.get("layer", "—"))}</td>'
                     f'<td>{e(c["change"])}<div class="why">{e(c["why"])}</div></td></tr>')
        table = (f'<div class="tablewrap"><table class="listing corrections"><tr><th>Date</th><th>Film</th>'
                 f'<th>Layer</th><th>What changed &amp; why</th></tr>{rows}</table></div>')
    else:
        table = "<p>No corrections issued yet.</p>"
    body = f"""<h1>Corrections</h1>
<p class="hint">When we get something wrong, we fix it in the open and log it here.
A public correction is a health signal, not an embarrassment — it is how an
evidence-first project earns trust. Spotted an error?
<a href="{BASE}suggest/?kind=correction">Tell us →</a></p>
{table}"""
    return page("Corrections — RightsAtlas",
                "Every correction RightsAtlas has issued, with what changed and why.", body,
                nav="corrections", path="corrections/")


# (value, tile title, tile hint, message label, message placeholder) — one definition
# shared by the radio tiles and the per-kind message copy, so the two can't drift apart.
SUGGEST_KINDS = [
    ("film", "A film to research", "A title you want checked, layer by layer.",
     "Why this film? (optional)", "e.g. I perform live scores to it and need to know what is safe to use."),
    ("correction", "A correction", "Something on a page is wrong, outdated, or a link is dead.",
     "What is wrong?", "Tell us what the page says and what you believe is right. A source helps."),
    ("idea", "An idea for the site", "A tool, or a better way to show the evidence.",
     "Your idea", "What would make RightsAtlas more useful to you?"),
    ("other", "Something else", "Questions, partnerships, anything at all.",
     "Your message", "Anything you want to tell us."),
]

# message label/placeholder per kind, generated from SUGGEST_KINDS above so the JS and the
# server-rendered defaults can never drift apart.
_LABELS_JS = json.dumps({v: [lbl, ph] for v, _, _, lbl, ph in SUGGEST_KINDS})

# Plain vanilla JS — no framework. Submits straight to the submit_suggestion Supabase RPC
# (same project/key as the analytics snippet above); falls back to the GitHub issue link on
# a network/server error so the suggestion is never a dead end.
SUGGEST_JS = ("""
(function () {
  var SUPA = "%s/rest/v1/rpc/submit_suggestion";
  var KEY = "%s";
  var LABELS = %s;
  var form = document.getElementById("sform");
  var done = document.getElementById("sdone");
  var err = document.getElementById("serr");
  var fallback = document.getElementById("sfallback");
  var msgLabel = document.getElementById("msglabel");
  var msgInput = document.getElementById("msg");
  var filmGroup = document.getElementById("filmgroup");
  var whereGroup = document.getElementById("wheregroup");
  var tiles = form.querySelectorAll(".skind");

  function kind() {
    var r = form.querySelector('input[name="kind"]:checked');
    return r ? r.value : "film";
  }
  function sync() {
    var k = kind();
    filmGroup.hidden = k !== "film";
    whereGroup.hidden = k !== "correction";
    var lab = LABELS[k] || LABELS.other;
    msgLabel.textContent = lab[0];
    msgInput.placeholder = lab[1];
    msgInput.required = k !== "film";
    Array.prototype.forEach.call(tiles, function (t) {
      var on = t.querySelector("input").checked;
      t.classList.toggle("on", on);
    });
  }
  Array.prototype.forEach.call(form.querySelectorAll('input[name="kind"]'), function (r) {
    r.addEventListener("change", sync);
  });

  // prefill from ?kind=correction&page=... or ?kind=film&film=...
  var qs = new URLSearchParams(location.search);
  var qkind = qs.get("kind");
  if (qkind && LABELS[qkind]) {
    var radio = form.querySelector('input[name="kind"][value="' + qkind + '"]');
    if (radio) radio.checked = true;
  }
  if (qs.get("film")) document.getElementById("film").value = qs.get("film");
  if (qs.get("page")) document.getElementById("where").value = qs.get("page");
  sync();

  function showError(text) {
    err.textContent = text;
    err.hidden = false;
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    err.hidden = true;
    fallback.hidden = true;
    var k = kind();
    var film = document.getElementById("film").value.trim();
    var year = document.getElementById("year").value.trim();
    var where = document.getElementById("where").value.trim();
    var msg = msgInput.value.trim();
    var email = document.getElementById("email").value.trim();
    var hp = document.getElementById("website").value;
    if (k === "film" && !film) { showError("Please add the film title."); return; }
    if (k !== "film" && !msg) { showError("Please write a few words first."); return; }
    var btn = form.querySelector('button[type="submit"]');
    btn.disabled = true;
    btn.textContent = "Sending\\u2026";
    fetch(SUPA, {
      method: "POST",
      headers: { apikey: KEY, Authorization: "Bearer " + KEY, "Content-Type": "application/json" },
      body: JSON.stringify({
        p_site: "rightsatlas", p_kind: k, p_film: film || null, p_year: year || null,
        p_page: where || null, p_message: msg || null, p_email: email || null, p_hp: hp
      })
    }).then(function (r) { return r.json(); }).then(function (result) {
      btn.disabled = false;
      btn.textContent = "Send suggestion";
      if (result === "ok") {
        form.hidden = true;
        done.hidden = false;
        done.focus();
      } else {
        showError(typeof result === "string" ? result : "Something went wrong \\u2014 please try again.");
      }
    }).catch(function () {
      btn.disabled = false;
      btn.textContent = "Send suggestion";
      fallback.hidden = false;
    });
  });

  document.getElementById("sagain").addEventListener("click", function () {
    form.reset();
    form.hidden = false;
    done.hidden = true;
    err.hidden = true;
    fallback.hidden = true;
    sync();
    form.querySelector('input[name="kind"]:checked').focus();
  });
})();
""") % (SUPABASE_URL, SUPABASE_KEY, _LABELS_JS)


TOOLS_JS = r"""
(function(){
var BASE=%BASE%, Y=new Date().getFullYear(), FILMS=[];
var VOLS=%VOLS%;
function $(id){return document.getElementById(id);}
function esc(s){return String(s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
function norm(s){return String(s).toLowerCase().replace(/^(the|a|an)\s+/,'').replace(/[^a-z0-9]/g,'');}
function match(t,y){var n=norm(t);return FILMS.filter(function(f){return n&&norm(f.t)===n&&(!y||Math.abs(f.y-y)<=1);});}
function href(f){return BASE+(f.k==='song'?'song/':'film/')+f.id+'/';}
function dbLine(t,y){var m=match(t,y);return m.length?'<p class="tool-db">We have checked this: '+m.map(function(f){return '<a href="'+href(f)+'">'+esc(f.t)+' ('+f.y+(f.k==='song'?', song':'')+')</a> &rarr; '+esc(f.l);}).join(', ')+'</p>':'';}
// US sound recordings (Music Modernization Act 2018 for pre-1972 recordings): a different clock from songs/films
function recording(y){
  if(y<1923) return '<strong>Public domain in the US.</strong> Sound recordings published before 1923 are free.';
  if(y<=1946) return (y+100<Y)?'<strong>Public domain in the US.</strong> Recordings published 1923-1946 are protected for 100 years; this one was freed on 1 January '+(y+101)+'.':'<strong>Protected</strong> until 1 January '+(y+101)+' (recordings published 1923-1946 get 100 years).';
  if(y<=1956) return (y+110<Y)?'<strong>Public domain in the US</strong> (110-year term for 1947-1956 recordings).':'<strong>Protected</strong> until 1 January '+(y+111)+' (recordings published 1947-1956 get 110 years).';
  if(y<1972) return '<strong>Protected</strong> until 15 February 2067: all recordings from 1957 to 15 February 1972 stay protected until then.';
  if(y===1972) return '<strong>Protected.</strong> If it was recorded before 15 February 1972 it is protected until 15 February 2067; if later in 1972, it has federal copyright (95 years from publication).';
  return '<strong>Protected.</strong> Recordings from 1972 on have federal copyright, generally 95 years from publication or longer.';
}
var free=Y-96;  // works published in or before this year are public domain by age
// 1. calculator
function calc(){
  var y=parseInt($('cy').value,10), foreign=$('cc').value==='foreign', r=$('cr').value, n=$('cn').value, out, kind=$('ck').value;
  if(!y||y<1800||y>Y){$('cout').innerHTML='<p>Enter the year it was first published.</p>';return;}
  if(kind==='recording'){ $('crw').hidden=true; $('cnw').hidden=true;
    $('cout').innerHTML='<p>'+recording(y)+'</p><p class="tool-note">This is the recording only. The song itself (music and lyrics) has its own term: choose "Song" to check it. US only; not legal advice.</p>'+dbLine($('ct').value,y); return; }
  // 2026-11-21 (Crucible): a missing notice freed a work at publication in ANY year up to 1977, renewal or not
  $('crw').hidden=!(y>free&&y<=1963); $('cnw').hidden=!(y>free&&y<=1977);
  var until='protected until 1 January '+(y+96);
  if(y<=free) out='<strong>Public domain in the US.</strong> Works published in '+free+' or earlier have finished their copyright term.';
  else if(foreign&&y<=1977) out='<strong>Probably still protected in the US.</strong> Most foreign works from these years had their US copyright restored on 1 January 1996 (URAA), even without a renewal or notice. If so, it is '+until+'.';
  else if(y<=1963){
    if(n==='no') out='<strong>Public domain in the US</strong>, if it was really published without a copyright notice: it lost protection on publication.';
    else if(r==='no') out='<strong>Public domain in the US</strong>, if the copyright was really not renewed: it lapsed at the end of '+(y+28)+'.';
    else if(r==='yes') out='<strong>Protected</strong>, if it carried a copyright notice. A renewed work from '+y+' is '+until+'.';
    else out='<strong>It depends on the renewal.</strong> Not renewed: public domain since '+(y+29)+'. Renewed: '+until+'. Use the renewal record finder below.';
  } else if(y<=1977){
    if(n==='no') out='<strong>Public domain in the US</strong>, if it was published without a valid copyright notice.';
    else if(n==='yes') out='<strong>Protected.</strong> Renewal was automatic for works from 1964 on, so it is '+until+'.';
    else out='<strong>It depends on the copyright notice.</strong> Renewal was automatic from 1964, so only a missing notice can make it free.';
  } else if(y<1989) out='<strong>Most likely protected.</strong> A missing notice could still be fixed by registering within five years, so few works from these years are free.';
  else out='<strong>Protected.</strong> Works published from March 1989 on need no notice.';
  var note=kind==='song'?'This covers the song (music and lyrics) only. Every recording of it is a separate right: choose "Sound recording" to check one.':'This covers the main work only. Music, the underlying story, restorations and trademarks are separate.';
  $('cout').innerHTML='<p>'+out+'</p><p class="tool-note">'+note+' US only; not legal advice.</p>'+dbLine($('ct').value,y);
}
// 2. renewal record finder
function renew(){
  var t=$('rt').value.trim(), y=parseInt($('ry').value,10), h='';
  if(!t||!y){$('rout').innerHTML='<p>Enter the title and the year it was published.</p>';return;}
  if(y<=free) h='<p>No renewal needed: works from '+y+' are already public domain by age.</p>';
  else if(y>=1964) h='<p>Renewal became automatic for works from 1964 on, so there is nothing to look up. Check the copyright notice instead.</p>';
  else {
    h='<p>The renewal had to be filed in '+(y+27)+' or '+(y+28)+'. Look for "'+esc(t)+'" in these records:</p><ul>';
    if($('rk').value==='song') [y+27,y+28].forEach(function(v){ if(v<1978) h+='<li><a href="https://archive.org/search?query='+encodeURIComponent('"catalog of copyright entries" music '+v)+'" rel="nofollow noopener" target="_blank">Catalog of Copyright Entries, '+v+', music volumes (renewals)</a>: open the '+v+' volume and search "'+esc(t)+'"</li>'; });
    else [y+27,y+28].forEach(function(v){ if(VOLS[v]) h+='<li><a href="https://archive.org/details/'+VOLS[v]+'?q='+encodeURIComponent(t)+'" rel="nofollow noopener" target="_blank">Catalog of Copyright Entries, '+v+', motion pictures (renewals section)</a></li>'; });
    if(y+28>=1978) h+='<li><a href="https://publicrecords.copyright.gov/" rel="nofollow noopener" target="_blank">US Copyright Office public records</a>: search "'+esc(t)+'" (renewals filed from 1978 on are here)</li>';
    h+='</ul><p class="tool-note">An entry starting with "R" and a number is a renewal. No entry for the film in either year usually means it was not renewed; also check the music and story.</p>';
  }
  $('rout').innerHTML=h+dbLine(t,y);
}
// 3. movie night picker
function pick(){
  var w=FILMS.filter(function(f){return f.a&&f.k!=='song';}); if(!w.length) return;
  var f=w[Math.floor(Math.random()*w.length)];
  $('pout').innerHTML='<h3>'+esc(f.t)+' ('+f.y+')</h3><div class="embed"><iframe loading="lazy" src="https://archive.org/embed/'+encodeURIComponent(f.a)+'" title="'+esc(f.t)+'" allowfullscreen></iframe></div><p><a href="'+BASE+'film/'+f.id+'/">Why it is public domain, with the evidence</a></p>';
}
// which US recordings become free on 1 January x (Music Modernization Act bands)
function recYear(x){
  if(x<2022) return 'no US recordings were federally public domain before 1 January 2022.';
  if(x===2022) return 'on 1 January 2022 all US recordings published before 1923 became free.';
  if(x===2023) return 'no new recordings became free on 1 January 2023.';
  if(x<=2047) return 'on 1 January '+x+', US recordings published in '+(x-101)+' become free.';
  if(x<=2057) return 'no new recordings become free on 1 January '+x+' (recordings from 1947-1956 get 110 years).';
  if(x<=2067) return 'on 1 January '+x+', US recordings published in '+(x-111)+' become free; the rest fixed before 15 February 1972 follow on 15 February 2067.';
  return 'recordings from after 15 February 1972 follow the normal federal term.';
}
// 4. free in year X
function year(){
  var x=parseInt($('xy').value,10); if(!x||x<1978){$('xout').innerHTML='<p>Enter a year from 1978 on. (Before 1978 the term was 28 or 56 years, so it depended on renewal.)</p>';return;}
  // 2026-11-21 (Crucible): 1978-1998 -> renewed works from x-76 (75-year term); 1999-2018 -> nothing new (1998 term extension); 2019 on -> x-96
  if(x>=1999&&x<=2018){$('xout').innerHTML='<p>Nothing new entered the US public domain on 1 January '+x+'. The 1998 term extension added 20 years, so the next class (works from 1923) only became free on 1 January 2019.</p>';return;}
  var c=x>=2019?x-96:x-76, list=FILMS.filter(function(f){return f.y===c;});
  var h='<p>On 1 January '+x+', US works published in <strong>'+c+'</strong> '+(x<=Y?'entered':'enter')+' the public domain'+(x<2019?' (the ones still protected that long; most older works had already lapsed)':'')+'.</p>';
  h+=list.length?'<p>Films and songs from '+c+' we have checked:</p><ul>'+list.map(function(f){return '<li><a href="'+href(f)+'">'+esc(f.t)+'</a>'+(f.k==='song'?' (song)':'')+'</li>';}).join('')+'</ul>':'<p>We have no films or songs from '+c+' in our database yet. <a href="'+BASE+'suggest/">Suggest one</a>.</p>';
  h+='<p class="tool-note">Sound recordings follow a different clock: '+recYear(x)+'</p>';
  $('xout').innerHTML=h;
}
fetch(BASE+'assets/tools.json').then(function(r){return r.json();}).then(function(d){FILMS=d;}).catch(function(){});
['cy','cc','cr','cn','ct','ck'].forEach(function(i){$(i).addEventListener('input',calc);});
$('rgo').addEventListener('click',renew); $('pgo').addEventListener('click',pick); $('xgo').addEventListener('click',year);
$('xy').value=Y+1;
})();
"""


def tools_page():
    from cce_check import VOLS
    js = TOOLS_JS.replace("%VOLS%", json.dumps(VOLS)).replace("%BASE%", json.dumps(BASE))
    sel = lambda i, opts: f'<select id="{i}">' + "".join(f'<option value="{v}">{e(t)}</option>' for v, t in opts) + "</select>"
    ld = {"@context": "https://schema.org", "@type": "WebApplication", "name": "RightsAtlas public domain tools",
          "url": f"{HOST}{BASE}tools/", "applicationCategory": "ReferenceApplication", "operatingSystem": "Any",
          "isAccessibleForFree": True, "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
          "description": "Free public domain calculator, copyright renewal record finder, free movie picker and "
                         "a public-domain-by-year lookup for films, songs and sound recordings."}
    body = f"""<article class="dossier tools">
<h1>Free public domain tools</h1>
<p class="lead">Four free tools for checking whether a film, a song or a sound recording is public domain in the US,
finding the copyright renewal records yourself, and watching verified free films.</p>

<section class="tool" id="calculator"><h2>1. Public domain calculator</h2>
<p>Answer a few questions about a film, a song, a sound recording or any published work, and get its likely US status.
Songs and recordings are checked separately, because they follow different rules.</p>
<div class="toolform">
<label>What is it? {sel("ck", [("film", "Film, book or other work"), ("song", "Song (music and lyrics)"), ("recording", "Sound recording")])}</label>
<label>Title (optional) <input id="ct" type="text" autocomplete="off"></label>
<label>Year first published <input id="cy" type="number" min="1800" max="2100" inputmode="numeric"></label>
<label>Country {sel("cc", [("us", "United States"), ("foreign", "Outside the US")])}</label>
<label id="crw" hidden>Was the copyright renewed in its 28th year? {sel("cr", [("unknown", "I don't know"), ("no", "No"), ("yes", "Yes")])}</label>
<label id="cnw" hidden>Did it carry a copyright notice? {sel("cn", [("unknown", "I don't know"), ("yes", "Yes"), ("no", "No")])}</label>
</div><div id="cout" class="toolout" aria-live="polite"></div></section>

<section class="tool" id="renewal-finder"><h2>2. Renewal record finder</h2>
<p>For films and songs published 1931 to 1963, the copyright had to be renewed in its 28th year. Enter the title and
year, and we open the right catalog volumes to search.</p>
<div class="toolform"><label>Type {sel("rk", [("film", "Film"), ("song", "Song")])}</label>
<label>Title <input id="rt" type="text" autocomplete="off"></label>
<label>Year published <input id="ry" type="number" min="1900" max="2100" inputmode="numeric"></label>
<button id="rgo" type="button">Find the records</button></div>
<div id="rout" class="toolout" aria-live="polite"></div></section>

<section class="tool" id="movie-night"><h2>3. Free movie night picker</h2>
<p>One click picks a film whose US print we have verified as public domain, with a free copy to watch.</p>
<div class="toolform"><button id="pgo" type="button">Pick a free film</button></div>
<div id="pout" class="toolout" aria-live="polite"></div></section>

<section class="tool" id="by-year"><h2>4. What becomes public domain in a given year?</h2>
<p>Pick a year to see which works enter the US public domain on 1 January, and the films from that class we cover.</p>
<div class="toolform"><label>Year <input id="xy" type="number" min="1978" max="2200" inputmode="numeric"></label>
<button id="xgo" type="button">Show</button></div>
<div id="xout" class="toolout" aria-live="polite"></div></section>

<p class="tool-note">These tools apply the US rules explained in <a href="{BASE}methodology/">how it works</a>.
They are research aids, not legal advice.</p>
</article>
<script type="application/ld+json">{json.dumps(ld)}</script>
<script>{js}</script>"""
    return page("Free public domain calculator and film tools — RightsAtlas",
                "Free tools: a public domain calculator, a copyright renewal record finder, a free movie picker, "
                "and what enters the US public domain each year.", body, nav="tools", path="tools/")


def suggest_page(backlog_count):
    tiles = "".join(
        f'<label class="skind"><input type="radio" name="kind" value="{v}"{" checked" if v == "film" else ""}>'
        f'<span><b>{e(title)}</b><small>{e(hint)}</small></span></label>'
        for v, title, hint, _, _ in SUGGEST_KINDS)

    body = f"""<h1>Suggestions</h1>
<p class="lead">A film to research, a mistake to fix, or an idea for the site — tell us directly.
No account needed.</p>
{f'<p class="priority"><strong>Need an answer fast?</strong> A <a href="{KOFI}/commissions" rel="noopener" target="_blank">priority check</a> (US$29) puts your film at the front of the queue, with the evidence pack, within 7 days. Paying never changes the verdict. Free suggestions below still get researched, just in queue order.</p>' if COMMISSIONS else ''}

<form id="sform" novalidate>
  <fieldset class="skindset">
    <legend>What kind of suggestion?</legend>
    <div class="suggestkinds">{tiles}</div>
  </fieldset>

  <div class="field" id="filmgroup">
    <label for="film">Film title</label>
    <input id="film" type="text" placeholder="e.g. The Phantom Carriage">
    <label for="year" class="sub">Year <span>(if known)</span></label>
    <input id="year" type="text" inputmode="numeric" placeholder="1921">
  </div>

  <div class="field" id="wheregroup" hidden>
    <label for="where">Which film or page?</label>
    <input id="where" type="text" placeholder="e.g. Nosferatu (1922), music score layer">
  </div>

  <div class="field">
    <label for="msg" id="msglabel">Why this film? (optional)</label>
    <textarea id="msg" rows="6" placeholder="e.g. I perform live scores to it and need to know what is safe to use."></textarea>
  </div>

  <div class="field">
    <label for="email">Email <span>(optional — only if you want a reply; never shown on the site)</span></label>
    <input id="email" type="email" placeholder="you@example.com">
  </div>

  <span class="hp" aria-hidden="true"><input type="text" id="website" name="website" tabindex="-1" autocomplete="off"></span>

  <p id="serr" class="formerr" role="alert" hidden></p>

  <div class="field-row">
    <button type="submit" class="suggest-btn">Send suggestion</button>
    <span class="suggest-note">Takes under a minute.</span>
  </div>
  <p id="sfallback" class="formerr" hidden>Couldn't reach the server. <a href="{SUGGEST_URL}" rel="nofollow">Send it on GitHub instead →</a></p>
</form>

<div id="sdone" role="status" tabindex="-1" hidden>
  <span class="received">Received</span>
  <h2>Thank you — got it.</h2>
  <p>We read every suggestion and act on it — see what happens next below.</p>
  <button type="button" id="sagain" class="suggest-btn ghost">Send another suggestion</button>
</div>

<noscript><p class="suggest-note">JavaScript is off, so this form can't submit here —
<a href="{SUGGEST_URL}" rel="nofollow">send your suggestion on GitHub instead →</a></p></noscript>

<h2>What happens next</h2>
<ol class="nextsteps">
<li><b>1</b><span>We read every suggestion.</span></li>
<li><b>2</b><span>Film requests join the <a href="{BASE}queue/">waiting list</a>
({backlog_count} titles currently waiting) and get a full part-by-part check before the
page goes live.</span></li>
<li><b>3</b><span>Corrections are fixed and logged on the <a href="{BASE}corrections/">Corrections</a> page.</span></li>
</ol>
<script>{SUGGEST_JS}</script>"""
    return page("Suggestions — RightsAtlas",
                "Suggest a film to research, flag a correction, or pitch a feature for RightsAtlas. "
                "No account needed.",
                body, nav="suggest", path="suggest/")


SONGS = ROOT / "data" / "songs"
SONG_LABEL = {"verified_pd": ("Public domain (US)", "ok"), "not_pd": ("Still protected", "no"),
              "undetermined": ("Not verified", "unk")}


def song_label(s):
    st = s["composition"]["status"]
    if st.startswith("enters_pd_"):
        y = int(st.rsplit("_", 1)[1])
        # an unrenewed song lapsed decades earlier, so the term date is the LATEST it becomes free
        return (f"Public domain since 1 January {y} (at the latest)", "ok") if date.today().year >= y else \
               (f"Public domain from 1 January {y} (at the latest)", "warn")
    return SONG_LABEL.get(st, ("Not verified", "unk"))


_ART = None


def song_art(sid):
    """Public-domain cover for a song (data/song_art.json, Commons sheet-music covers, checked per file 11-21)."""
    global _ART
    if _ART is None:
        p = ROOT / "data" / "song_art.json"
        _ART = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    return _ART.get(sid)


def listen_block(s):
    """2026-11-20 owner: 'play for music like films'. Only recordings that are themselves public domain in the US
    (published before 1926, Music Modernization Act), from Wikimedia Commons, with the year quoted from the file page.
    11-21 owner: 'why music player doesn't have thumbnails?' -> the song's cover sits next to the player."""
    items = [x for x in s.get("listen", []) if int(x.get("year", 9999)) <= YEAR - 101]
    if not items:
        return ""
    a = song_art(s["id"])
    cover = (f'<figure class="listen-art"><img src="{BASE}{e(a["img"])}" alt="{e(a.get("what", s["title"]))}">'
             f'<figcaption class="credit">{e(a.get("what", "Cover"))}, public domain, via '
             f'<a href="{e(a["page"])}" rel="nofollow noopener">Wikimedia Commons</a></figcaption></figure>') if a else ""
    players = cover + "".join(
        f'<figure class="listen"><figcaption>{e(x["performer"])} ({x["year"]})</figcaption>'
        f'<audio controls preload="none" src="{e(x["audio"])}"></audio>'
        f'<p class="credit">Public domain recording, via <a href="{e(x["page"])}" rel="nofollow noopener">Wikimedia Commons</a>.'
        f' US sound recordings published in {YEAR - 101} or earlier are free.</p></figure>' for x in items)
    return f'<section id="listen"><h2>▶ Listen free</h2>{players}</section>'


def mm_block(s):
    """Burmese songs (owner 2026-11-20): Myanmar status (life + 50 under the Copyright Law 2019 / Act 1914) next to
    the US one, which can differ because of the 1996 URAA restoration. English + Burmese, Unicode only."""
    m = s.get("mm")
    if not m:
        return ""
    ev = "".join(f'<li>{e(x["note"])} <a href="{e(x["url"])}" rel="nofollow noopener">{e(x["source"])}</a></li>'
                 for x in m.get("evidence", []))
    return (f'<h2>In Myanmar</h2><div class="verdict"><span class="vhead">Myanmar status:</span> '
            f'<strong>{e(m["label_en"])}</strong></div><p lang="my">{e(m["label_my"])}</p>'
            f'<p>{e(m["note_en"])}</p><p lang="my">{e(m["note_my"])}</p><ul class="evidence">{ev}</ul>')


def song_page(s):
    """2026-11-20 owner 'go music': song (composition) dossiers, same evidence-first idea as films."""
    label, cls = song_label(s)
    ev = "".join(f'<li>{e(x["note"])} <a href="{e(x["url"])}" rel="nofollow noopener">{e(x["source"])}</a></li>'
                 for x in s["composition"].get("evidence", []))
    rec_year = YEAR - 101  # US sound recordings: published 100+ years ago are free (Music Modernization Act)
    body = f"""<article class="dossier">
<p class="backlink"><a href="{BASE}songs/">← All songs</a></p>
<h1>{e(s["title"])}</h1>
{f'<p class="lead" lang="my">{e(s["title_my"])}</p>' if s.get("title_my") else ""}
<p class="lead">Is <em>{e(s["title"])}</em> ({s["year"]}) public domain?</p>
<p class="meta">Written by {e(s.get("writers", "unknown"))} · first published {s["year"]} · last verified {e(s.get("last_verified", "—"))}</p>
<div class="verdict {cls}"><span class="vhead">The song (music and lyrics):</span> <strong>{e(label)}</strong>
<span class="vsub">— this covers the composition only, not any recording of it.</span></div>
{listen_block(s)}
<h2>The evidence</h2><ul class="evidence">{ev}</ul>
<h2>Recordings are a separate right</h2>
<p>A song and a recording of it are two different copyrights. In the US, sound recordings follow the Music
Modernization Act: recordings published in {rec_year} or earlier are public domain, and each later year frees one more
year of recordings. A modern recording of a public domain song is still protected, so to use the song freely, record
or perform it yourself, or use a recording that is itself public domain.</p>
{mm_block(s)}
{f'<h2>Where you have heard it</h2><p>{e(s["famous_use"])} (<a href="{e(s["use_source"])}" rel="nofollow noopener">source</a>)</p>' if s.get("famous_use") else ""}
<p class="tool-note">Research, not legal advice. US status only; other countries differ. Spotted an error?
<a href="{BASE}suggest/">Send a correction</a>.</p>
</article>"""
    return page(f'Is {s["title"]} ({s["year"]}) public domain? — RightsAtlas',
                f'{s["title"]} ({s["year"]}), by {s.get("writers", "")}: US public domain status of the song, with '
                f'sources, and why recordings are separate.', body, nav="songs", path=f'song/{s["id"]}/')


def songs_index(songs):
    """Same table design as /films/ (owner 2026-11-20: 'why songs page design is different from films?')."""
    def badge(s):
        label, cls = song_label(s)
        return f'<span class="badge {cls}">{e(label)}</span>'
    rows = "".join(
        f'<tr><td>' + (f'<img class="songthumb" src="{BASE}{e(song_art(s["id"])["img"])}" alt="" loading="lazy">'
                         if song_art(s["id"]) else "") + f'<a href="{BASE}song/{s["id"]}/">{e(s["title"])}</a>'
        + (f' <span lang="my">{e(s["title_my"])}</span>' if s.get("title_my") and s["title_my"] not in s["title"] else "")
        + (f' <a class="watchtag" href="{BASE}song/{s["id"]}/#listen">▶ Listen</a>' if s.get("listen") else "")
        + f'</td><td>{s["year"]}</td><td>{e(s.get("writers", ""))}</td><td>{badge(s)}</td>'
        f'<td>{e(s["mm"]["label_en"]) if s.get("mm") else "—"}</td></tr>'
        for s in sorted(songs, key=lambda x: (x["year"], x["title"])))
    body = f"""<h1>All songs we have checked</h1>
<p class="lead">Is a song free to use in the US? We check the song itself (music and lyrics), with sources. Every
recording of a song is a separate right, explained on each page. For Burmese songs we also show the Myanmar status.</p>
<p class="sorthint">Click a column heading to sort.</p>
<div class="tablewrap"><table class="listing" id="songtable">
<tr><th data-s="text">Song ↕</th><th data-s="num">Year ↕</th><th data-s="text">Written by ↕</th><th data-s="text">Is the song free? (US) ↕</th><th data-s="text">In Myanmar ↕</th></tr>
{rows}</table></div>
<script>
(function() {{
  var t = document.getElementById('songtable'), asc = {{}};
  t.rows[0].querySelectorAll('th').forEach(function(th, i) {{
    th.style.cursor = 'pointer';
    th.onclick = function() {{
      asc[i] = !asc[i];
      var rows = Array.prototype.slice.call(t.rows, 1);
      rows.sort(function(a, b) {{
        var x = a.cells[i].textContent.trim(), y = b.cells[i].textContent.trim();
        if (th.dataset.s === 'num') {{ x = +x; y = +y; return asc[i] ? x - y : y - x; }}
        return asc[i] ? x.localeCompare(y) : y.localeCompare(x);
      }});
      rows.forEach(function(r) {{ t.appendChild(r); }});
    }};
  }});
}})();
</script>"""
    return page("Public domain songs — RightsAtlas", "Which famous songs are public domain in the US, with sources: "
                "the song and its recordings checked separately.", body, nav="songs", path="songs/")


BLOG = ROOT / "content" / "blog"


def blog_posts(today=None):
    """Published blog posts, newest first. File: content/blog/YYYY-MM-DD-slug.html with
    line 1 = title, line 2 = description, line 3 = "hero.jpg | alt text" (file in
    content/blog/img/, or blank), rest = body HTML ({{BASE}} is replaced). A post dated in the future stays
    hidden until the nightly build on/after that date: that is the scheduler (owner 2026-11-18)."""
    today = today or date.today()
    posts = []
    for src in sorted(BLOG.glob("????-??-??-*.html")):
        day = date.fromisoformat(src.name[:10])
        if day > today:
            continue
        title, desc, hero, body = (src.read_text(encoding="utf-8").split("\n", 3) + ["", "", ""])[:4]
        hero, _, alt = hero.partition("|")
        posts.append({"slug": src.stem[11:], "date": day, "title": title.strip(), "desc": desc.strip(),
                      "hero": hero.strip(), "alt": alt.strip(), "body": body.replace("{{BASE}}", BASE)})
    return sorted(posts, key=lambda p: p["date"], reverse=True)


def blog_post_page(p):
    path = f"blog/{p['slug']}/"
    img = f"{HOST}{BASE}blog/img/{p['hero']}" if p["hero"] else ""
    ld = {"@context": "https://schema.org", "@type": "BlogPosting", "headline": p["title"],
          "description": p["desc"], "datePublished": p["date"].isoformat(),
          "author": {"@type": "Organization", "name": "RightsAtlas"},
          "mainEntityOfPage": f"{HOST}{BASE}{path}", **({"image": img} if img else {})}
    head = (f'<meta property="article:published_time" content="{p["date"].isoformat()}">\n'
            + (f'<meta property="og:image" content="{img}">\n<meta name="twitter:image" content="{img}">\n' if img else "")
            + f'<script type="application/ld+json">{json.dumps(ld)}</script>')
    hero = (f'<img class="blog-hero" src="{BASE}blog/img/{e(p["hero"])}" alt="{e(p["alt"])}" loading="eager">'
            if p["hero"] else "")
    body = (f'<article class="blog"><p class="backlink"><a href="{BASE}blog/">← All posts</a> · '
            f'<time datetime="{p["date"].isoformat()}">{p["date"].strftime("%d %B %Y").lstrip("0")}</time></p>'
            f'<h1>{e(p["title"])}</h1>{hero}{p["body"]}'
            + signup_box("New public-domain finds by e-mail, about once a month") + '</article>')
    return page(f'{p["title"]} — RightsAtlas', p["desc"], body, extra_head=head, nav="blog", path=path,
                card="summary_large_image" if img else "summary")


def blog_index(posts):
    items = "".join(
        f'<li class="blog-item"><a href="{BASE}blog/{p["slug"]}/">'
        + (f'<img src="{BASE}blog/img/{e(p["hero"])}" alt="" loading="lazy">' if p["hero"] else "")
        + f'<span><strong>{e(p["title"])}</strong><br><small>{p["date"].strftime("%d %B %Y").lstrip("0")}'
        f'</small><br>{e(p["desc"])}</span></a></li>' for p in posts)
    body = ('<h1>Blog</h1><p>Short, sourced notes on classic films and US public domain: what is really '
            f'free, what is a trap, and how to check it yourself.</p><ul class="blog-list">{items}</ul>')
    return page("Blog — RightsAtlas", "Sourced notes on classic films and the US public domain.",
                body, nav="blog", path="blog/")


def build():
    films = []
    errors = []
    for p in sorted((ROOT / "data" / "films").glob("*.json")):
        f = json.loads(p.read_text(encoding="utf-8"))
        if (es_map := es_load(f)) is not None:   # hash the stored text, before engine rules add their notes
            ES[f["id"]] = es_map
        errors += engine.validate(f)
        films.append(engine.apply_term_expiry(engine.apply_auto_rules(f)))
    if errors:
        print("PROVENANCE ERRORS — build refused:")
        for err in errors:
            print("  -", err)
        sys.exit(1)

    # T-02 phase 1 (v4): warn (do not fail) on likely_pd print layers still in data/films.
    # Phase 3 flips this to a hard error once all films are migrated to evidenced statuses.
    likely = [f["id"] for f in films if f["layers"]["print"]["status"] == "likely_pd"]
    if likely:
        print(f"T-02 WARNING: {len(likely)} film(s) still have a likely_pd print layer "
              f"(migrate to evidenced verified_pd or downgrade): {', '.join(likely)}")

    # research backlog = queue rows not yet promoted to a verified dossier (M3, v4 §4.2)
    verified_ids = {f["id"] for f in films}
    queue_file = ROOT / "data" / "queues" / "research_queue_500.json"
    queue = json.loads(queue_file.read_text(encoding="utf-8")) if queue_file.exists() else []
    backlog = [r for r in queue if r["id"] not in verified_ids]

    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "assets").mkdir(parents=True)
    for a in (ROOT / "assets").iterdir():  # 11-21: assets/art/ (song artwork) is a folder
        (shutil.copytree(a, OUT / "assets" / a.name, dirs_exist_ok=True) if a.is_dir()
         else shutil.copy(a, OUT / "assets" / a.name))
    static = ROOT / "static"
    if static.exists():
        for a in static.iterdir():
            shutil.copy(a, OUT / a.name)

    (OUT / "index.html").write_text(index_page(films, len(backlog)), encoding="utf-8")
    (OUT / "queue").mkdir()
    (OUT / "queue" / "index.html").write_text(queue_page(backlog), encoding="utf-8")
    (OUT / "films").mkdir()
    (OUT / "films" / "index.html").write_text(films_index(films), encoding="utf-8")
    # SEO decade hubs (indexed): /films/1930s/ etc.
    decades = {}
    for f in films:
        decades.setdefault((f["year"] // 10) * 10, []).append(f)
    for dec, fs in decades.items():
        d = OUT / "films" / f"{dec}s"
        d.mkdir(parents=True)
        (d / "index.html").write_text(decade_hub(dec, fs), encoding="utf-8")
    # a film spotlight post's hero image is "<film-id>.jpg": only LIVE posts are linked from film pages
    post_by_film = {p["hero"][:-4]: p for p in reversed(blog_posts()) if p["hero"].endswith(".jpg")}
    # 12-23: a reader who finished a dossier had nowhere to go next (no film-to-film links). 6 related films:
    # same collection first, then the closest release years.
    coll_of = {}
    for c in seasons.load():
        for fid in c.get("films", []) + c.get("research", []):   # research ids are members once published
            coll_of.setdefault(fid, set()).add(c["slug"])
    def related(f, n=6):
        mine = coll_of.get(f["id"], set())
        others = [o for o in films if o["id"] != f["id"]]
        return sorted(others, key=lambda o: (not (coll_of.get(o["id"], set()) & mine), abs(o["year"] - f["year"]),
                                             o["title"]))[:n]
    # 12-26: Spanish twins first, so only twins that really render get hreflang links on the English page
    es_pages = {}
    for f in films:
        if f["id"] in ES:
            try:
                es_pages[f["id"]] = film_page(f, None, related(f), lang="es", es_ids=frozenset(ES))
            except KeyError as ex:   # a string the translation lacks: no twin rather than a half-English page
                print(f"ES twin skipped: {f['id']} (untranslated: {ex})")
    es_ids = frozenset(es_pages)
    for fid in list(es_pages):   # re-render: related links may have pointed at a twin that then failed
        f = next(x for x in films if x["id"] == fid)
        es_pages[fid] = film_page(f, None, related(f), lang="es", es_ids=es_ids)
    for fid, html_ in es_pages.items():
        (OUT / "es" / "film" / fid).mkdir(parents=True)
        (OUT / "es" / "film" / fid / "index.html").write_text(html_, encoding="utf-8")
    if es_pages:
        (OUT / "es" / "index.html").write_text(es_index([f for f in films if f["id"] in es_ids]), encoding="utf-8")
    for f in films:
        d = OUT / "film" / f["id"]
        d.mkdir(parents=True)
        (d / "index.html").write_text(film_page(f, post_by_film.get(f["id"]), related(f), es_ids=es_ids),
                                      encoding="utf-8")

    by_id = {f["id"]: f for f in films}
    collections = [c for c in seasons.load() if len(seasons.published(c, set(by_id))) >= seasons.MIN_FILMS]
    (OUT / "collections").mkdir()
    (OUT / "collections" / "index.html").write_text(collections_index(collections, by_id), encoding="utf-8")
    for c in collections:
        (OUT / "collections" / c["slug"]).mkdir()
        (OUT / "collections" / c["slug"] / "index.html").write_text(
            collection_page(c, by_id, collections), encoding="utf-8")

    # 12-25: target of the one-click links in our e-mails (unsubscribe / confirm re-subscribe). The click on the
    # button, not the page load, does it: mail scanners open links, and must not unsubscribe anyone.
    (OUT / "email").mkdir(parents=True)
    (OUT / "email" / "index.html").write_text(page(
        "E-mail settings — RightsAtlas", "Unsubscribe from RightsAtlas e-mails, or confirm you want them again.",
        '<article class="dossier"><h1>E-mail settings</h1><p id="ra-email-msg">This page needs the link from '
        'one of our e-mails.</p><p><button id="ra-email-go" class="btn" hidden></button></p></article>',
        extra_head='<meta name="robots" content="noindex">', path="email/"), encoding="utf-8")
    extras = []
    extra_nav = {"methodology": "how", "about": "about"}
    for extra in ("methodology", "about", "license-data", "privacy", *(f"entering-public-domain-{y}" for y in CLASSES)):
        src = ROOT / "content" / f"{extra}.html"
        if src.exists():
            extras.append(extra)
            nav_key = extra_nav.get(extra, "class2027" if extra.startswith("entering-public-domain-") else None)
            d = OUT / extra
            d.mkdir(parents=True)
            title, _, rest = src.read_text(encoding="utf-8").partition("\n")
            # 11-22: optional 2nd line "DESC: ..." = the Google description (it used to repeat the title)
            desc = title.strip()
            if rest.startswith("DESC:"):
                first, _, rest = rest.partition("\n")
                desc = first[5:].strip()
            if extra.startswith("entering-public-domain-"):
                # 12-03: our most-read page had no sign-up box; offer the New Year list right under the heading
                yr = extra.rsplit("-", 1)[1]
                rest = rest.replace("</h1>", "</h1>" + signup_box(
                    f"Get the full 1 January {yr} list by e-mail, plus what becomes free next", f"pd-day-{yr}"), 1)
            (d / "index.html").write_text(
                page(title.strip(), desc, rest, nav=nav_key, path=f"{extra}/"), encoding="utf-8")
            if extra == "license-data":   # 10 sample rows, same fields as the licensed file
                import csv, io
                buf = io.StringIO()
                w = csv.writer(buf)
                w.writerow(["id", "title", "year", "country", "layer", "status", "evidence_source", "evidence_url",
                            "last_verified", "page"])
                for f in [f for f in films if f["layers"]["print"]["status"] == "verified_pd"][:10]:
                    for name, L in f["layers"].items():
                        ev = (L.get("evidence") or [{}])[0]
                        w.writerow([f["id"], f["title"], f["year"], f.get("country", "US"), name, L.get("status"),
                                    ev.get("source", ""), ev.get("url", ""), f.get("last_verified", ""),
                                    f"{HOST}{BASE}film/{f['id']}/"])
                (d / "sample.csv").write_text(buf.getvalue(), encoding="utf-8")

    songs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(SONGS.glob("*.json"))] if SONGS.exists() else []
    if songs:
        (OUT / "songs").mkdir()
        (OUT / "songs" / "index.html").write_text(songs_index(songs), encoding="utf-8")
        for s in songs:
            (OUT / "song" / s["id"]).mkdir(parents=True)
            (OUT / "song" / s["id"] / "index.html").write_text(song_page(s), encoding="utf-8")

    posts = blog_posts()
    (OUT / "blog").mkdir()
    if (BLOG / "img").exists():
        shutil.copytree(BLOG / "img", OUT / "blog" / "img")
    (OUT / "blog" / "index.html").write_text(blog_index(posts), encoding="utf-8")
    # RSS (2026-11-20): Pinterest business accounts auto-pin from a feed (their API needs weeks of review and
    # browser automation breaks their rules); feed readers and Bing use it too. Image = the post's hero.
    items = "".join(
        f'<item><title>{e(p["title"])}</title><link>{HOST}{BASE}blog/{p["slug"]}/?utm_source=feed</link>'
        f'<guid isPermaLink="true">{HOST}{BASE}blog/{p["slug"]}/</guid>'
        f'<pubDate>{p["date"].strftime("%a, %d %b %Y")} 02:17:00 +0000</pubDate><description>{e(p["desc"])}</description>'
        + (f'<enclosure url="{HOST}{BASE}blog/img/{e(p["hero"])}" type="image/jpeg" length="0"/>'
           f'<media:content url="{HOST}{BASE}blog/img/{e(p["hero"])}" medium="image"/>' if p["hero"] else "")
        + "</item>" for p in posts[:30])
    (OUT / "blog" / "feed.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">'
        f'<channel><title>RightsAtlas blog</title><link>{HOST}{BASE}blog/</link>'
        '<description>Sourced notes on classic films and the US public domain.</description><language>en</language>'
        f'{items}</channel></rss>', encoding="utf-8")
    for p in posts:
        (OUT / "blog" / p["slug"]).mkdir()
        (OUT / "blog" / p["slug"] / "index.html").write_text(blog_post_page(p), encoding="utf-8")

    # research packets (generated by scripts/export_evidence.py --all) — served for download
    packets = ROOT / "packets"
    if packets.exists():
        (OUT / "packets").mkdir(parents=True, exist_ok=True)
        for mdf in packets.glob("*.md"):
            shutil.copy(mdf, OUT / "packets" / mdf.name)

    # corrections page (v4 §6.4) — public trust signal
    corr_file = ROOT / "data" / "corrections.jsonl"
    corrections = [json.loads(ln) for ln in corr_file.read_text(encoding="utf-8").splitlines()
                   if ln.strip()] if corr_file.exists() else []
    (OUT / "corrections").mkdir(parents=True, exist_ok=True)
    (OUT / "corrections" / "index.html").write_text(corrections_page(corrections), encoding="utf-8")

    # on-site Suggestions page (v3 nav feature) — real explanation + the one real
    # submission mechanism the site has (SUGGEST_URL), not a fabricated backend.
    (OUT / "suggest").mkdir(parents=True, exist_ok=True)
    (OUT / "suggest" / "index.html").write_text(suggest_page(len(backlog)), encoding="utf-8")

    # unified search index: verified dossiers + backlog rows (kind tags the section)
    search_idx = ([{"id": f["id"], "title": f["title"], "year": f["year"], "kind": "verified"} for f in films]
                  + [{"id": s["id"], "title": s["title"], "year": s["year"], "kind": "song",
                      "alt": s.get("title_my", "")} for s in songs]
                  + [{"id": r["id"], "title": r["title"], "year": r["year"], "kind": "queue"} for r in backlog])
    # /search/ (2026-11-20 redesign): the header 🔎 button lands here; ?q= comes from the home-page search form
    (OUT / "search").mkdir(parents=True, exist_ok=True)
    (OUT / "search" / "index.html").write_text(page(
        "Search films and songs — RightsAtlas", "Search every film and song RightsAtlas has checked.",
        f'<h1>Search</h1><div class="searchwrap"><label for="q">Search a film or a song</label>'
        f'<div class="searchbox"><input id="q" type="search" placeholder="Type a title…" autocomplete="off" autofocus></div>'
        f'<label class="inclq"><input type="checkbox" id="inclq"> also show films we have not researched yet</label>'
        f'<div id="results"></div><p class="asksuggest">Not here yet? <a href="{BASE}suggest/">Ask us to check it</a>.</p></div>',
        extra_head=f'<script src="{BASE}assets/fuse.min.js"></script><script src="{BASE}assets/search.js" defer></script>',
        path="search/"), encoding="utf-8")
    (OUT / "assets" / "index.json").write_text(json.dumps(search_idx), encoding="utf-8")

    # /tools/ (owner 2026-11-20 "go tools"): calculator, renewal finder, movie picker, by-year lookup.
    # tools.json = our films with their print verdict label and (verified + watchable only) archive id
    def arch_id(f):
        if f["layers"]["print"]["status"] != "verified_pd":
            return None
        return next((w["url"].rsplit("/details/", 1)[1].strip("/") for w in f.get("watch", [])
                     if "archive.org/details/" in w["url"]), None)
    tools_idx = [{"id": f["id"], "t": f["title"], "y": f["year"], "k": "film",
                  "l": engine.public_label(f["layers"]["print"]["status"])[0], "a": arch_id(f)} for f in films]
    tools_idx += [{"id": s["id"], "t": s["title"], "y": s["year"], "k": "song", "l": song_label(s)[0]}
                  for s in (json.loads(p.read_text(encoding="utf-8")) for p in sorted(SONGS.glob("*.json")))]
    (OUT / "assets" / "tools.json").write_text(json.dumps(tools_idx), encoding="utf-8")
    (OUT / "tools").mkdir(parents=True, exist_ok=True)
    (OUT / "tools" / "index.html").write_text(tools_page(), encoding="utf-8")
    (OUT / "public-domain-calendar").mkdir(parents=True, exist_ok=True)
    (OUT / "public-domain-calendar" / "index.html").write_text(calendar_page(films), encoding="utf-8")
    # short theme names for headings: "Public domain Christmas films" -> "Christmas films"
    coll_title = {c["slug"]: (lambda t: t[:1].upper() + t[1:])(re.sub(r"^Public domain ", "", c.get("h1") or c["title"]).strip())
                  for c in seasons.load() if not c["slug"].startswith("class-of-")}
    for slug, html_ in (("already-free", already_free_page(films)),
                        ("free-footage", footage_page(films, coll_of, coll_title))):
        (OUT / slug).mkdir(parents=True, exist_ok=True)
        (OUT / slug / "index.html").write_text(html_, encoding="utf-8")

    sitemap_films = [f"{BASE}film/{f['id']}/" for f in films  # 11-22: thin (noindex) pages stay out of the sitemap
                     if not (f["layers"]["print"]["status"] == "undetermined"
                             and sum(len(L.get("evidence", [])) for L in f["layers"].values()) <= 2)]
    urls = ([f"{BASE}", f"{BASE}films/", f"{BASE}suggest/"]
            + [f"{BASE}films/{d}s/" for d in sorted(decades)]
            + sitemap_films
            + [f"{BASE}{x}/" for x in extras + ["corrections", "collections", "tools", "public-domain-calendar",
                                         "already-free", "free-footage"]]
            + [f"{BASE}collections/{c['slug']}/" for c in collections]
            + [f"{BASE}blog/"] + [f"{BASE}blog/{p['slug']}/" for p in posts]
            + ([f"{BASE}songs/"] + [f"{BASE}song/{s['id']}/" for s in songs] if songs else [])
            + ([f"{BASE}es/"] + [f"{BASE}es/film/{i}/" for i in sorted(es_ids)
                                 if f"{BASE}film/{i}/" in sitemap_films] if es_ids else []))
    (OUT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + "".join(f"<url><loc>{HOST}{u}</loc></url>" for u in urls)
        + "</urlset>", encoding="utf-8")
    # plain-text twin: Search Console has shown the XML one as "Couldn't fetch" since July; a new
    # URL in the simplest format Google accepts forces a fresh fetch
    (OUT / "sitemap.txt").write_text("".join(f"{HOST}{u}\n" for u in urls), encoding="utf-8")
    # 11-25 owner: search + AI answer/training bots stay allowed (we want AIs to cite us); Bytespider takes
    # bulk and sends no readers back
    (OUT / "robots.txt").write_text(f"User-agent: Bytespider\nDisallow: /\n\nUser-agent: *\nAllow: /\nDisallow: /studio/\nDisallow: /suggest/?\n"
                                    f"Sitemap: {HOST}{BASE}sitemap.xml\n", encoding="utf-8")
    if ADSENSE:   # AdSense checks /ads.txt at the domain root; f08c47fec0942fa0 is Google's fixed certification id
        (OUT / "ads.txt").write_text(f"google.com, {ADSENSE}, DIRECT, f08c47fec0942fa0\n", encoding="utf-8")
    # llms.txt (llmstxt.org): a plain map for AI assistants so they quote the dossier page, not a guess
    (OUT / "llms.txt").write_text(
        "# RightsAtlas\n\n> Evidence-backed US public domain checks for old films and songs. Each dossier gives a "
        "conservative verdict per layer (film print, music, story, restorations) with primary-record citations "
        "(Catalog of Copyright Entries, renewal records). Not legal advice. Cite the dossier URL and its "
        "'Last verified' date.\n\n"
        f"## Key pages\n\n- [How we check]({HOST}{BASE}methodology/)\n- [Corrections log]({HOST}{BASE}corrections/)\n"
        f"- [All films]({HOST}{BASE}films/)\n- [Tools]({HOST}{BASE}tools/)\n\n## Film dossiers\n\n"
        + "".join(f"- [{f['title']} ({f['year']})]({HOST}{BASE}film/{f['id']}/): "
                  f"{engine.public_label(f['layers']['print']['status'])[0]}\n" for f in films)
        + ("\n## Song dossiers\n\n" + "".join(f"- [{s['title']} ({s['year']})]({HOST}{BASE}song/{s['id']}/): "
                                              f"{song_label(s)[0]}\n" for s in songs) if songs else ""),
        encoding="utf-8")
    # 11-21 owner: website "studio" (like YouTube Studio). Static shell, no data inside; numbers come from the
    # database only with the owner's key (in the link after #). Not in the sitemap, noindex, disallowed above.
    (OUT / "studio").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "studio" / "index.html", OUT / "studio" / "index.html")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    print(f"built {len(films)} dossiers -> {OUT} (cutoff year: {CUTOFF})")


if __name__ == "__main__":
    build()
