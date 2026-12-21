#!/usr/bin/env python3
"""
Archiradar - fetcher (prototype v0.1)

Downloads new public tenders relevant to architecture, urbanism and landscape
architecture, tags them and writes _podklady/data.js for archiradar.html.

Standard library only - no pip install needed.

Sources (v0.1):
  1. TED Search API v3 (EU journal) - Czech above-threshold notices, keyless.
  2. Contracting-authority profiles - all ~5,800 profiles from ISVZ (profily_isvz.csv),
     queried via the mandatory machine-readable interface <profil>/XMLdataVZ.
  3. ČKA competition database.  (Hlídač státu: archive only, disconnected.)

Run:  python3 archiradar.py            (incremental)
      python3 archiradar.py --days 90  (re-fetch last 90 days)
"""

import html
import json
import os
import re
import ssl
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(HERE, "data.json")
OUT_JS = os.path.join(HERE, "data.js")
LOG = os.path.join(HERE, "log.txt")
PROFILES = os.path.join(HERE, "profily.txt")
UA = "Archiradar/0.1 (non-profit tender radar for architects; contact: archiradar.cz)"
PAGE_DAYS = 365  # data.js holds tenders published within this many days
STORE_VERSION = 5

# --------------------------------------------------------------------------
# CPV codes - deliberately broad ("rather more than fewer")
# --------------------------------------------------------------------------
CPV = {
    "71200000": "Architektonické a související služby",
    "71210000": "Poradenské architektonické služby",
    "71220000": "Architektonické navrhování",
    "71221000": "Architektonické služby pro stavby",
    "71222000": "Architektonické služby pro venkovní prostory",
    "71222100": "Mapování městských oblastí",
    "71222200": "Mapování venkovských oblastí",
    "71223000": "Architektonické služby pro přestavby",
    "71230000": "Organizování architektonických soutěží o návrh",
    "71240000": "Architektonické, technické a plánovací služby",
    "71241000": "Studie proveditelnosti, poradenství, analýzy",
    "71242000": "Příprava projektu a návrhu, odhad nákladů",
    "71243000": "Předběžné plány",
    "71244000": "Kalkulace a sledování nákladů",
    "71245000": "Návrhy ke schválení, prováděcí výkresy a specifikace",
    "71246000": "Stanovení a soupis množství",
    "71247000": "Dozor nad stavebními pracemi",
    "71248000": "Dozor nad plány a dokumentací",
    "71251000": "Architektonické služby a dozor na staveništi",
    "71400000": "Urbanistické a krajinné plánování",
    "71410000": "Územní plánování",
    "71420000": "Krajinářské architektonické služby",
    "71421000": "Zahradnické služby (krajinářské)",
    "71311200": "Poradenství v oblasti dopravních systémů",
    "71311210": "Poradenství v oblasti silnic",
    "71530000": "Poradenské služby ve stavebnictví",
    "79415200": "Konzultační služby v oblasti návrhu (designu)",
    "90712000": "Environmentální plánování",
    "90712100": "Plánování rozvoje městského prostředí",
}

# CPV divisions (first two digits) -> "Oblast" filter in the app
CPV_DIV = {
    "03": "Zemědělství a lesnictví", "09": "Paliva a energie", "14": "Těžba a nerosty", "15": "Potraviny",
    "16": "Zemědělské stroje", "18": "Oděvy a obuv", "19": "Kůže a textil", "22": "Tiskoviny",
    "24": "Chemikálie", "30": "Kancelářská a výpočetní technika", "31": "Elektrická zařízení",
    "32": "Telekomunikační zařízení", "33": "Zdravotnické vybavení", "34": "Dopravní prostředky",
    "35": "Bezpečnost a obrana", "37": "Sport, hry, hudební nástroje", "38": "Laboratorní a měřicí přístroje",
    "39": "Nábytek a vybavení", "41": "Voda", "42": "Průmyslové stroje", "43": "Stavební a těžební stroje",
    "44": "Stavební materiály a konstrukce", "45": "Stavební práce", "48": "Software", "50": "Opravy a údržba",
    "51": "Instalace", "55": "Pohostinství a ubytování", "60": "Doprava (služby)", "63": "Podpůrné dopravní služby",
    "64": "Pošta a telekomunikace", "65": "Energie a voda (veřejné služby)", "66": "Finanční a pojišťovací služby",
    "70": "Realitní služby", "71": "Architektonické a inženýrské služby", "72": "IT služby",
    "73": "Výzkum a vývoj", "75": "Veřejná správa", "76": "Ropný a plynárenský průmysl",
    "77": "Zemědělské, lesnické a zahradnické služby", "79": "Obchodní a poradenské služby", "80": "Vzdělávání",
    "85": "Zdravotnictví a sociální péče", "90": "Odpady a životní prostředí", "92": "Kultura a sport",
    "98": "Ostatní služby",
}

# --------------------------------------------------------------------------
# SOURCE FILTER - deliberately broad (false positives are fine, misses are not).
# A tender is kept if ANY of these matches. Edit here to widen / narrow.
# --------------------------------------------------------------------------
KEEP_CPV_PREFIXES = [
    "71",                         # architecture, engineering, planning, landscape, supervision (whole division)
    "794152", "79932", "79933",   # design consultancy, interior design, design support
    "90711", "90712",             # environmental impact, environmental / urban planning
    "73220",                      # development consultancy (strategies, concepts)
    "92310",                      # artistic creation (art in public space)
]
KEEP_WORDS = (
    r"architekt|urbanis|uzemni\w* (plan|studi)|regulacni\w* plan|masterplan|master plan|krajin|"
    r"verejn\w* prostranstv|namest|\bpark|revitaliz|studi|projektov\w* dokumentac|\bpd\b|\bdur\b|\bdsp\b|"
    r"\bdps\b|\bpdps\b|\bdusp\b|\bdzs\b|autorsk\w* dozor|soutez\w* o navrh|koncepc|generel|"
    r"plan\w* (udrziteln\w* )?mobilit|mobilit|cyklo|interier|mobiliar|design|\bbim\b|"
    r"stavebne.historick|projektuj a postav|navrhni a postav|design.and.build|projekcni|projektant"
)
# rejected tenders whose title sounds like building work are kept in vyrazene.csv for a manual check
AUDIT_WORDS = r"stavb|rekonstrukc|objekt|budov|modernizac|zatepl|pristavb|nastavb|demolic|vystavb|adaptac|sanac|uprav"


def passes_filter(item):
    if item.get("source") == "ČKA":
        return True
    if any(c.startswith(p) for c in item.get("cpv", []) for p in KEEP_CPV_PREFIXES):
        return True
    if item.get("procedure_tag") == "Soutěž o návrh" or "desg" in str(item.get("notice_type", "")):
        return True
    text = norm(" ".join([item.get("title", ""), item.get("description", ""), item.get("category", "")]))
    return bool(re.search(KEEP_WORDS, text))


# NUTS3 -> kraj
NUTS = {
    "CZ010": "Praha", "CZ020": "Středočeský", "CZ031": "Jihočeský",
    "CZ032": "Plzeňský", "CZ041": "Karlovarský", "CZ042": "Ústecký",
    "CZ051": "Liberecký", "CZ052": "Královéhradecký", "CZ053": "Pardubický",
    "CZ063": "Vysočina", "CZ064": "Jihomoravský", "CZ071": "Olomoucký",
    "CZ072": "Zlínský", "CZ080": "Moravskoslezský",
}

# --------------------------------------------------------------------------
# Tagging rules: (group, tag, keyword regexes on de-accented lowercase text,
#                 CPV prefixes)
# --------------------------------------------------------------------------
RULES = [
    # Obor
    ("Obor", "Architektura", [r"architekt"], ["7120", "7121", "7122", "7123", "7125"]),
    ("Obor", "Urbanismus", [r"urbanis", r"uzemni plan", r"regulacni plan", r"uzemni studi", r"masterplan", r"master plan"], ["7140", "7141", "907121"]),
    ("Obor", "Krajinářská architektura", [r"krajin", r"\bpark", r"zelen", r"zahrad", r"arboret", r"stromoradi"], ["7142", "71222"]),
    ("Obor", "Veřejná prostranství", [r"verejn\w* prostranstv", r"namest", r"\bulic", r"nabrez", r"promenad", r"revitaliz", r"pesi zon"], []),
    ("Obor", "Doprava", [r"doprav", r"cyklo", r"komunikac", r"chodnik", r"parkov", r"\bmost", r"lavk", r"krizovat", r"zastavk"], ["713112"]),
    ("Obor", "Památky a přestavby", [r"pamat", r"rekonstrukc", r"\bobnov", r"prestavb", r"konverz"], ["71223"]),
    ("Obor", "Interiér", [r"interier"], []),
    # Výstup
    ("Výstup", "Studie", [r"studi"], ["71241"]),
    ("Výstup", "Projektová dokumentace", [r"projektov\w* dokumentac", r"\bdur\b", r"\bdsp\b", r"\bdps\b", r"\bdusp\b", r"\bpdps\b", r"\bdpz\b"], ["71242", "71245"]),
    ("Výstup", "Územně plánovací dokumentace", [r"uzemni plan", r"regulacni plan", r"uzemni studi", r"zmen\w* .{0,20}uzemniho planu"], ["7141"]),
    ("Výstup", "Dozor (AD / TDS)", [r"autorsk\w* dozor", r"technick\w* dozor", r"\btds\b", r"\btdi\b"], ["71247", "71248", "71251"]),
    ("Výstup", "Poradenství", [r"poraden", r"konzultac", r"analyz"], ["71210", "71241", "71530", "794152"]),
    # Řízení
    ("Řízení", "Soutěž o návrh", [r"soutez\w* o navrh", r"architektonick\w* soutez", r"urbanistick\w* soutez", r"krajinarsk\w* soutez"], ["71230"]),
    ("Řízení", "Soutěžní dialog", [r"soutezni\w* dialog"], []),
    ("Řízení", "Otevřené řízení", [r"otevren\w* rizeni"], []),
    ("Řízení", "Užší řízení", [r"uzsi\w* rizeni"], []),
    ("Řízení", "Jednací řízení", [r"jednaci\w* rizeni"], []),
    ("Řízení", "Zjednodušené podlimitní", [r"zjednodusen\w* podlimitni"], []),
    ("Řízení", "Malého rozsahu (VZMR)", [r"malého rozsahu", r"maleho rozsahu", r"\bvzmr\b"], []),
    # Typ stavby
    ("Stavba", "Školy", [r"\bskol", r"\bzs\b", r"\bms\b", r"materske", r"gymnazi", r"univerzit", r"\bfakult"], []),
    ("Stavba", "Sport", [r"sport", r"telocvic", r"bazen", r"stadion", r"hrist", r"\bhala\b"], []),
    ("Stavba", "Bydlení", [r"\bbyt", r"bydlen", r"pecovatel", r"senior"], []),
    ("Stavba", "Zdravotnictví a sociální", [r"nemocnic", r"zdravot", r"poliklinik", r"socialn", r"domov "], []),
    ("Stavba", "Kultura", [r"kultur", r"divadl", r"muze", r"knihovn", r"galeri", r"kino"], []),
    ("Stavba", "Úřady a radnice", [r"radnic", r"\burad", r"obecni dum"], []),
]

TED_PROCEDURE = {
    "open": "Otevřené řízení", "restricted": "Užší řízení", "restr": "Užší řízení",
    "neg-w-call": "Jednací řízení", "neg-wo-call": "Jednací řízení",
    "comp-dial": "Soutěžní dialog", "innovation": "Inovační partnerství",
}


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
PROGRESS = {"text": ""}


def progress(msg):
    PROGRESS["text"] = msg
    print("  " + msg, flush=True)


def log(msg):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"
    PROGRESS["text"] = msg
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def norm(text):
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def safe_url(url):
    """Percent-encode non-ASCII characters (e.g. '.../úřední-deska.json') so urllib can request them."""
    parts = urllib.parse.urlsplit(url.strip())
    host = parts.netloc
    try:
        host = host.encode("idna").decode("ascii") if not host.isascii() else host
    except UnicodeError:
        pass
    safe = "/%:@!$&'()*+,;=-._~"
    return urllib.parse.urlunsplit((parts.scheme, host, urllib.parse.quote(parts.path, safe=safe),
                                    urllib.parse.quote(parts.query, safe=safe + "?"), parts.fragment))


def http(url, data=None, timeout=60):
    url = safe_url(url)
    headers = {"User-Agent": UA, "Accept": "application/json, application/xml, */*"}
    if data is not None:
        data = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except ssl.SSLError as e:
        log("SSL chyba: " + str(e) + "  -> pokud používáš Python z python.org, spusť 'Install Certificates.command' ve složce Python.")
        raise


def pick(value):
    """TED returns multilingual dicts / lists - pick Czech, else English, else first."""
    if value is None:
        return ""
    if isinstance(value, dict):
        for k in ("ces", "cze", "cs", "CES", "eng", "en", "ENG"):
            if k in value:
                return pick(value[k])
        return pick(next(iter(value.values()), ""))
    if isinstance(value, list):
        return pick(value[0]) if value else ""
    return str(value)


def as_list(value):
    if value is None:
        return []
    if isinstance(value, dict):
        out = []
        for v in value.values():
            out += as_list(v)
        return out
    if isinstance(value, list):
        out = []
        for v in value:
            out += as_list(v)
        return out
    return [str(value)]


def iso_date(text):
    if not text:
        return ""
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if m:
        return m.group(0)
    m = re.search(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})", text)
    if m:
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    m = re.search(r"\b(\d{4})(\d{2})(\d{2})\b", text)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return ""


def tag(item):
    text = norm(" ".join([item.get("title", ""), item.get("description", ""), item.get("procedure", "")]))
    cpvs = item.get("cpv", [])
    tags = set()
    for group, name, kws, prefixes in RULES:
        if any(re.search(k, text) for k in kws) or any(c.startswith(p) for c in cpvs for p in prefixes):
            tags.add(f"{group}:{name}")
    if item.get("source") == "ČKA" and "priprav" in norm(item.get("notice_type", "")):
        item["procedure_tag"] = "Připravovaná soutěž"  # ČKA state "V přípravě": announced to come, not open yet
    if item.get("procedure_tag"):
        tags.add("Řízení:" + item["procedure_tag"])
    if item.get("notice_type") == "can-modif":  # TED: change of an already awarded contract
        tags.add("Stav:Změna smlouvy")
    if item.get("kind") == "předběžné":
        tags.add("Řízení:Předběžné oznámení")
    if item.get("region"):
        tags.add("Kraj:" + item["region"])
    for c in cpvs:
        if c[:2] in CPV_DIV:
            tags.add("Oblast:" + CPV_DIV[c[:2]])
    # design work is often filed under a construction or empty CPV - tag it by its wording too
    if re.search(r"architekt|urbanis|uzemni (plan|studi)|regulacni plan|krajinar|soutez\w* o navrh|projektov\w* dokumentac"
                 r"|\bpd\b|\bdsp\b|\bdps\b|\bdusp?\b|\bdpz\b|zpracovani (studie|dokumentace|projektu)|\bstudie\b|autorsk\w* dozor"
                 r"|technick\w* dozor|\btds\b|projektant", norm(item.get("title", ""))):
        tags.add("Oblast:Architektonické a inženýrské služby")
    if not any(t.startswith("Oblast:") for t in tags):
        tags.add("Oblast:Neuvedeno")
    tags.update(item.get("extra_tags", []))
    item["tags"] = sorted(tags)
    return item


NOISE = r"geodet|zememeric|pozemkov\w* uprav|\bkopu\b|mapovani|katastr"


def is_noise(item):
    """Surveying / land consolidation etc. - dropped unless it is clearly about architecture."""
    text = norm(item.get("title", "") + " " + item.get("category", ""))
    return bool(re.search(NOISE, text)) and not re.search(r"architekt|urbanis|krajinar", norm(item.get("title", "")))


def relevant(item):
    """Keep items with a target CPV, or (for sources without CPV) a strong keyword."""
    if any(c[:8] in CPV for c in item.get("cpv", [])):
        return True
    text = norm(item.get("title", "") + " " + item.get("description", ""))
    return bool(re.search(r"architekt|urbanis|uzemni (plan|studi)|regulacni plan|krajinar|soutez\w* o navrh|projektov\w* dokumentac|verejn\w* prostranstv", text))


# --------------------------------------------------------------------------
# Source 1: TED
# --------------------------------------------------------------------------
TED_URL = "https://api.ted.europa.eu/v3/notices/search"
TED_FIELDS_FULL = [
    "publication-number", "notice-title", "buyer-name", "buyer-city",
    "classification-cpv", "publication-date", "deadline-receipt-tender-date-lot",
    "place-of-performance", "notice-type", "procedure-type", "description-lot",
    "estimated-value-lot", "estimated-value-cur-lot", "award-criterion-type-lot",
]
TED_FIELDS_MIN = ["publication-number", "notice-title", "buyer-name", "classification-cpv", "publication-date"]
TED_FIELDS_LINKS = TED_FIELDS_FULL + ["document-url-lot", "buyer-profile"]


def fetch_ted(since):
    """All Czech notices (any field, incl. results). Only corrigenda are skipped - they repeat the original."""
    query = f"buyer-country=CZE AND publication-date>={since:%Y%m%d}"
    field_sets = [TED_FIELDS_LINKS, TED_FIELDS_FULL, TED_FIELDS_MIN]
    fields = field_sets.pop(0)
    items, page, corr = [], 1, 0
    while page <= 150:  # API limit: 15 000 results per query
        body = {"query": query, "fields": fields, "limit": 100, "page": page,
                "scope": "ALL", "paginationMode": "PAGE_NUMBER"}
        status, raw = http(TED_URL, body)
        if status == 400 and field_sets:
            log(f"TED: sada polí odmítnuta, zkouším menší. Odpověď: {raw[:400]!r}")
            fields = field_sets.pop(0)
            continue
        if status != 200:
            log(f"TED: HTTP {status}: {raw[:600]!r}")
            break
        data = json.loads(raw)
        notices = data.get("notices", [])
        if page == 1:
            log(f"TED: celkem {data.get('totalNoticeCount', '?')} oznámení od {since}")
        progress(f"TED: stránka {page} z {-(-int(data.get('totalNoticeCount', 0) or 0) // 100)}")
        for n in notices:
            it = ted_item(n)
            if it["kind"] == "oprava":
                corr += 1
                continue
            items.append(it)
        if len(notices) < 100:
            break
        page += 1
        time.sleep(1)
    log(f"TED: vynecháno {corr} opravných oznámení")
    return items


def split_ted_title(raw):
    """'Česko – Architektonické služby – Název zakázky' -> ('Název zakázky', 'Architektonické služby')."""
    parts = [p.strip() for p in re.split(r"\s+[–—-]\s+", raw or "")]
    if len(parts) >= 3 and norm(parts[0]) in ("cesko", "ceska republika", "czechia"):
        return " – ".join(parts[2:]), parts[1]
    if len(parts) == 2 and norm(parts[0]) in ("cesko", "ceska republika", "czechia"):
        return parts[1], ""
    return raw, ""


def notice_kind(ntype):
    t = (ntype or "").lower()
    if t.startswith("can") or t.startswith("veat") or "award" in t or "result" in t:
        return "výsledek"
    if t.startswith("pin") or "prior" in t:
        return "předběžné"
    if t.startswith("corr"):
        return "oprava"
    return "výzva"


def ted_item(n):
    pub = pick(n.get("publication-number"))
    nuts = [c for c in as_list(n.get("place-of-performance")) if c.startswith("CZ")]
    region = ""
    for c in nuts:
        if c[:5] in NUTS:
            region = NUTS[c[:5]]
            break
    if not region and any(c.startswith("CZ01") for c in nuts):
        region = "Praha"
    if not region and norm(pick(n.get("buyer-city"))).startswith("praha"):
        region = "Praha"
    if not region and nuts and all(c in ("CZ", "CZE", "CZZ", "CZZZ", "CZZZZ") for c in nuts):
        region = "Celá ČR"
    proc_raw = pick(n.get("procedure-type"))
    ntype = pick(n.get("notice-type"))
    proc_tag = TED_PROCEDURE.get(proc_raw, "")
    if "desg" in ntype or "design" in ntype:
        proc_tag = "Soutěž o návrh"
    crit = " ".join(as_list(n.get("award-criterion-type-lot")))
    value = pick(n.get("estimated-value-lot"))
    title, category = split_ted_title(pick(n.get("notice-title")))
    kind = notice_kind(ntype)
    return {
        "id": "ted-" + pub,
        "source": "TED",
        "kind": kind,
        "notice_type": ntype,
        "category": category,
        "title": title,
        "description": pick(n.get("description-lot"))[:600],
        "buyer": pick(n.get("buyer-name")),
        "place": pick(n.get("buyer-city")),
        "region": region,
        "cpv": sorted(set(as_list(n.get("classification-cpv")))),
        "published": iso_date(pick(n.get("publication-date"))),
        "deadline": iso_date(pick(n.get("deadline-receipt-tender-date-lot"))),
        "value": value,
        "currency": pick(n.get("estimated-value-cur-lot")),
        "procedure": proc_raw,
        "procedure_tag": proc_tag,
        "criteria": ("kvalita" if "quality" in crit else ("cena" if "price" in crit or "cost" in crit else "")),
        "url": f"https://ted.europa.eu/cs/notice/-/detail/{pub}",
        "direct_url": first_url(n.get("document-url-lot")) or first_url(n.get("buyer-profile")),
    }


def first_url(value):
    for v in as_list(value):
        if str(v).startswith("http"):
            return str(v)
    return ""


# --------------------------------------------------------------------------
# Source 3: Hlídač státu API (experimental, needs token in hlidac_token.txt)
# --------------------------------------------------------------------------
HLIDAC_TOKEN_FILE = os.path.join(HERE, "hlidac_token.txt")
HLIDAC_OPENAPI = os.path.join(HERE, "hlidac_openapi.json")
HLIDAC_SEARCH = "https://api.hlidacstatu.cz/api/v2/vz/hledat"
HLIDAC_SAMPLE = os.path.join(HERE, "hlidac_ukazka.json")
HLIDAC_CPV_PREFIXES = ["7120", "7121", "7122", "7123", "7124", "71251", "714", "907121", "713112", "71530", "794152"]


def http_hlidac(url, token):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Authorization": "Token " + token, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def g(d, *path, default=None):
    """Safe nested get: g(r, "souhrn", "cpvKody")."""
    for k in path:
        if isinstance(d, dict):
            d = d.get(k)
        elif isinstance(d, list) and isinstance(k, int) and len(d) > k:
            d = d[k]
        else:
            return default
    return default if d in (None, "", []) else d


HLIDAC_WORDS = [  # fulltext candidates (final decision is passes_filter); one query per word
    "architekt*", "urbanis*", "územní", "regulační", "masterplan*", "krajin*", "prostranství", "náměstí",
    "park*", "revitaliz*", "studie", "projektov*", "DUR", "DSP", "DPS", "PDPS", "DUSP", "dozor*",
    "soutěž*", "koncepc*", "generel*", "mobilit*", "cyklo*", "interiér*", "mobiliář*", "design*", "BIM",
    "projektant*", "průzkum*",
]


def hlidac_token():
    """Token from the HLIDAC_TOKEN environment variable (GitHub secret) or from hlidac_token.txt (local)."""
    if os.environ.get("HLIDAC_TOKEN"):
        return os.environ["HLIDAC_TOKEN"].strip()
    if not os.path.exists(HLIDAC_TOKEN_FILE):
        return ""
    return open(HLIDAC_TOKEN_FILE, encoding="utf-8").read().strip()


class HlidacQuota(Exception):
    """Hlídač státu API quota exhausted (HTTP 429)."""


def hlidac_query(token, base, start, end, label):
    """All results of one query in [start, end]; splits the date range when it exceeds the 5 000 cap."""
    params = dict(base, zverejnenoOd=start.isoformat(), zverejnenoDo=end.isoformat(), razeni=1)
    out = []
    for page in range(1, 201):
        params["strana"] = page
        st, raw = http_hlidac(HLIDAC_SEARCH + "?" + urllib.parse.urlencode(params), token)
        time.sleep(0.55)  # API limit: 2 requests / s
        if st == 429:
            raise HlidacQuota(raw.decode("utf-8", "replace")[:200])
        if st != 200:
            log(f"Hlídač {label}: HTTP {st}: {raw[:300]!r}")
            return out
        data = json.loads(raw)
        total = data.get("total") or 0
        if page == 1 and isinstance(total, int) and total > 5000 and end > start:
            mid = start + (end - start) / 2
            return (hlidac_query(token, base, start, mid, label)
                    + hlidac_query(token, base, mid + timedelta(days=1), end, label))
        results = data.get("results") or []
        out += results
        progress(f"Hlídač {label}: {len(out)} / {total}")
        if len(results) < 25:
            break
    return out


def fetch_hlidac(since, first_run=False):
    """Candidates via server-side CPV filter + one fulltext query per keyword; passes_filter decides."""
    token = hlidac_token()
    if not token:
        return []
    today = date.today()
    raw_items = {}
    queries = [({"cpv": ",".join(KEEP_CPV_PREFIXES)}, "CPV")] + [({"dotaz": w}, w) for w in HLIDAC_WORDS]
    try:
        for base, label in queries:
            for r in hlidac_query(token, base, since, today, label):
                raw_items[str(g(r, "id", default=""))] = r
    except HlidacQuota as e:
        log(f"Hlídač: vyčerpaný limit API, končím - {e}")
        return [hlidac_item(r) for r in raw_items.values()]
    # status changes (results, cancellations) of tenders we already know
    if not first_run:
        params = {"zmenaOd": (today - timedelta(days=2)).isoformat(), "razeni": 10,
                  "cpv": ",".join(KEEP_CPV_PREFIXES)}
        for page in range(1, 201):
            params["strana"] = page
            st, raw = http_hlidac(HLIDAC_SEARCH + "?" + urllib.parse.urlencode(params), token)
            time.sleep(0.55)
            if st != 200:
                break
            results = json.loads(raw).get("results") or []
            for r in results:
                raw_items.setdefault(str(g(r, "id", default="")), r)
            progress(f"Hlídač změny: stránka {page}")
            if len(results) < 25:
                break
    if raw_items and not os.path.exists(HLIDAC_SAMPLE):
        with open(HLIDAC_SAMPLE, "w", encoding="utf-8") as f:
            json.dump(next(iter(raw_items.values())), f, ensure_ascii=False, indent=1)
    items = [hlidac_item(r) for r in raw_items.values()]
    log(f"Hlídač: {len(items)} kandidátů")
    if first_run:
        hlidac_control(token, {it["id"] for it in items})
    return items


def hlidac_control(token, got_ids):
    """One-off check: download ONE full day unfiltered and see whether the candidate queries missed anything."""
    day = date.today() - timedelta(days=2)
    full = hlidac_query(token, {}, day, day, "kontrola")
    missed = [hlidac_item(r) for r in full if passes_filter(hlidac_item(r)) and "hs-" + str(g(r, "id", default="")) not in got_ids]
    kept = sum(1 for r in full if passes_filter(hlidac_item(r)))
    log(f"Hlídač kontrola {day}: celkem {len(full)}, filtrem prošlo {kept}, z toho kandidátní dotazy minuly {len(missed)}")
    for it in missed[:15]:
        log(f"  MINULO: {it['title'][:100]}")


HLIDAC_POSTUP = {
    0: "Malého rozsahu (VZMR)", 1: "Malého rozsahu (VZMR)", 6: "Malého rozsahu (VZMR)",
    2: "Otevřené řízení", 3: "Zjednodušené podlimitní", 5: "Užší řízení",
    7: "Zjednodušený režim", 8: "Jednací řízení", 10: "Jednací řízení",
    11: "Dynamický nákupní systém", 12: "Soutěžní dialog", 15: "Inovační partnerství",
}
HLIDAC_FINISHED = {2, 5}   # zadán, ukončeno plnění
HLIDAC_CANCELLED = {3, 4}  # zrušen, neúspěšný


def hlidac_postupy(r):
    """All 'zadavaciPostupProCast' blocks (per lot + summary)."""
    out = [g(c, "zadavaciPostupProCast") for c in (g(r, "castiVerejneZakazky", default=[]) or [])]
    out.append(g(r, "souhrnneUdaje", "zadavaciPostupProCast"))
    return [p for p in out if isinstance(p, dict)]


def hlidac_item(r):
    souhrn = g(r, "souhrn", default={})
    predmet = g(r, "predmet", default={})
    cpvs = set()
    for c in (g(souhrn, "cpvKody", default=[]) + [g(predmet, "hlavniKodCPV", default="")] + (g(predmet, "vedlejsiKodCPV", default=[]) or [])):
        cpvs.update(re.findall(r"\d{8}", str(c)))
    region = ""
    for m in g(predmet, "mistaPlneni", default=[]) or []:
        code = str(g(m, "nuts", default=""))
        if code[:5] in NUTS:
            region = NUTS[code[:5]]
            break
        if code.startswith("CZ01"):
            region = "Praha"
            break
    rezim = str(g(r, "rezimVerejneZakazkyOriginal", default="") or "")
    postupy = hlidac_postupy(r)
    proc_tag = ""
    for pp in postupy:
        d = g(pp, "druhZadavacihoPostupu")
        if isinstance(d, int) and d in HLIDAC_POSTUP:
            proc_tag = HLIDAC_POSTUP[d]
            break
    kinds = []
    for pp in postupy:
        for k in g(pp, "pravidlaProHodnoceni", "kriteriaProHodnoceniNabidekNeboNavrhu", default=[]) or []:
            kinds.append(norm(str(g(k, "druhKriteria", default="")) + " " + str(g(k, "nazevKriteria", default=""))))
    criteria = ""
    if kinds:
        if any(re.search(r"kval|quality|zkusen|reference|navrh|koncep|technick", k) for k in kinds):
            criteria = "kvalita"
        elif all(re.search(r"cen|nakl|price|cost", k) for k in kinds):
            criteria = "cena"
    stav = g(souhrn, "stav")
    if isinstance(stav, int) and stav in HLIDAC_CANCELLED:
        kind = "zrušeno"
    elif (isinstance(stav, int) and stav in HLIDAC_FINISHED) or g(souhrn, "datumUzavreniSmlouvy"):
        kind = "výsledek"
    else:
        kind = "výzva"
    value = g(souhrn, "predpokladanaHodnotaBezDPH") or g(r, "predpokladanaHodnotaBezDPH") or ""
    return {
        "id": "hs-" + str(g(r, "id", default=g(r, "nazevVerejneZakazky", default=""))),
        "source": "Hlídač státu",
        "kind": kind,
        "notice_type": str(stav),
        "category": rezim,
        "title": str(g(r, "nazevVerejneZakazky", default="")),
        "description": str(g(predmet, "popisPredmetu", default=""))[:600],
        "buyer": str(g(souhrn, "nazevZadavatele", default="")),
        "ico": str(g(souhrn, "icoZadavatele", default="")),
        "place": "",
        "region": region,
        "cpv": sorted(cpvs),
        "published": iso_date(str(g(souhrn, "datumUverejneni", default=""))),
        "deadline": iso_date(str(g(souhrn, "lhutaDoruceni", default="") or g(souhrn, "lhutaPrihlaseni", default=""))),
        "value": str(value),
        "currency": str(g(souhrn, "mena", default="CZK")),
        "procedure": rezim,
        "procedure_tag": proc_tag,
        "criteria": criteria,
        "url": str(g(r, "source_Url", default="https://www.hlidacstatu.cz/verejnezakazky")),
        "direct_url": hlidac_direct(r),
    }


def hlidac_direct(r):
    """Link to the tender on the buyer's own profile / e-tool (E-ZAK, NEN, Tender arena...)."""
    best = ""
    for o in g(r, "originaly", default=[]) or []:
        u = str(g(o, "zakazkaUrl", default="") or "")
        if not u.startswith("http"):
            continue
        if "vestnikverejnychzakazek" in u or "vvz.nipez" in u or "ted.europa" in u:
            best = best or u  # journal page only as a fallback
            continue
        return u
    return best


# --------------------------------------------------------------------------
# Region from the buyer's seat (ARES, by IČO) - cached in ico_kraje.json
# --------------------------------------------------------------------------
ARES = "https://ares.gov.cz/ekonomicke-subjekty-v-be/rest/ekonomicke-subjekty/"
ICO_CACHE = os.path.join(HERE, "ico_kraje.json")
KRAJ_NAMES = {norm(v): v for v in NUTS.values()}


def kraj_name(raw):
    n = norm(raw).replace("hlavni mesto ", "").replace(" kraj", "").replace("kraj ", "").strip()
    return KRAJ_NAMES.get(n, "")


def fill_regions(items):
    cache = {}
    if os.path.exists(ICO_CACHE):
        cache = json.load(open(ICO_CACHE, encoding="utf-8"))
    todo = sorted({i["ico"] for i in items if (not i.get("region") or not i.get("buyer")) and i.get("ico")
                   and (i["ico"] not in cache or "nazev" not in cache[i["ico"]])})
    errors = 0
    for ico in todo:
        st, raw = http(ARES + urllib.parse.quote(ico.zfill(8)), timeout=20)
        time.sleep(0.3)
        if st == 200:
            sidlo = json.loads(raw).get("sidlo") or {}
            cache[ico] = {"kraj": kraj_name(sidlo.get("nazevKraje", "")), "obec": sidlo.get("nazevObce", ""),
                          "nazev": json.loads(raw).get("obchodniJmeno", "")}
        else:
            errors += 1
            cache[ico] = {"kraj": "", "obec": ""} if st == 404 else cache.get(ico, None)
            if cache[ico] is None:
                del cache[ico]
    with open(ICO_CACHE, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=1)
    filled = 0
    for i in items:
        c = cache.get(i.get("ico", ""))
        if c:
            if not i.get("buyer") and c.get("nazev"):
                i["buyer"] = c["nazev"]
            if not i.get("place"):
                i["place"] = c.get("obec", "")
            if not i.get("region") and c.get("kraj"):
                i["region"] = c["kraj"]
                filled += 1
    if todo or filled:
        log(f"ARES: dohledáno {len(todo) - errors} zadavatelů, doplněn kraj u {filled} zakázek")


# --------------------------------------------------------------------------
# Source 4: ČKA competition database (cka.cz, Plone REST API)
# --------------------------------------------------------------------------
CKA_SEARCH = "https://www.cka.cz/++api++/@search"
CKA_SAMPLE = os.path.join(HERE, "cka_ukazka.json")
CKA_STATES = {"2": "Připravovaná soutěž", "3": "Soutěž o návrh"}  # 2 = připravovaná, 3 = probíhající


def fetch_cka(since, first_run=False):
    """All competitions modified since the cutoff (first run: last 365 days), any state."""
    cutoff = (date.today() - timedelta(days=365) if first_run else since).isoformat()
    items, sample_saved = [], False
    for start in range(0, 2000, 100):
        params = {"portal_type": "cka.competition", "sort_on": "modified", "sort_order": "descending",
                  "b_size": 100, "b_start": start, "fullobjects": 1}
        st, raw = http(CKA_SEARCH + "?" + urllib.parse.urlencode(params), timeout=120)
        if st != 200:
            log(f"ČKA: HTTP {st}: {raw[:300]!r}")
            break
        batch = json.loads(raw).get("items", [])
        older = False
        for c in batch:
            if str(g(c, "modified", default=""))[:10] < cutoff:
                older = True
                break
            if g(c, "is_foreign"):
                continue
            if not sample_saved:
                with open(CKA_SAMPLE, "w", encoding="utf-8") as f:
                    json.dump(c, f, ensure_ascii=False, indent=1)
                sample_saved = True
            items.append(cka_item(c))
        if older or len(batch) < 100:
            break
        time.sleep(1)
    return items


PSC_KRAJ = [  # approximate: first two digits of the postcode -> kraj
    ("10-19", "Praha"), ("25-29", "Středočeský"), ("20-24", "Praha"), ("30-34", "Plzeňský"), ("35-36", "Karlovarský"),
    ("37-39", "Jihočeský"), ("40-45", "Ústecký"), ("46-47", "Liberecký"), ("50-52", "Královéhradecký"),
    ("54-55", "Královéhradecký"), ("53-53", "Pardubický"), ("56-57", "Pardubický"), ("58-59", "Vysočina"),
    ("60-69", "Jihomoravský"), ("70-74", "Moravskoslezský"), ("75-76", "Zlínský"), ("77-79", "Olomoucký"),
]


def psc_kraj(address):
    m = re.search(r"\b(\d{3})\s?(\d{2})\b", address)
    if not m:
        return ""
    two = int(m.group(1)[:2])
    for rng, kraj in PSC_KRAJ:
        lo, hi = map(int, rng.split("-"))
        if lo <= two <= hi:
            return kraj
    return ""


def cka_item(c):
    state = str(g(c, "competition_state", "token", default="") or "")
    state_name = str(g(c, "competition_state", "title", default="") or "")
    text = re.sub(r"<[^>]+>", " ", str(g(c, "text", "data", default="") or g(c, "text", default="") or ""))
    text = re.sub(r"\s+", " ", text).strip()
    deadline = (g(c, "competing_designs_date") or g(c, "submission_deadline")
                or g(c, "participation_requests_date") or "")
    reg = str(g(c, "competition_regularity", "title", default="") or "")
    price = g(c, "estimated_price") or g(c, "price_total") or ""
    it = {
        "id": "cka-" + str(g(c, "@id", default="")).rstrip("/").split("/")[-1],
        "source": "ČKA",
        "kind": "výzva" if state in CKA_STATES else ("zrušeno" if "zrus" in norm(state_name) else "výsledek"),
        "notice_type": state_name,
        "category": "Architektonická soutěž" + (f" · {reg}" if reg else ""),
        "title": str(g(c, "title", default="")),
        "description": (str(g(c, "description", default="") or "") or text)[:600],
        "buyer": str(g(c, "announcer_name", default="") or ""),
        "place": str(g(c, "announcer_description", default="") or ""),
        "region": psc_kraj(str(g(c, "announcer_description", default="") or "")),
        "cpv": ["71230000"],
        "published": iso_date(str(g(c, "announcement_date", default="") or g(c, "created", default=""))),
        "deadline": iso_date(str(deadline)),
        "value": str(price),
        "currency": "CZK",
        "procedure": state_name,
        "procedure_tag": "Připravovaná soutěž" if "priprav" in norm(state_name) else "Soutěž o návrh",
        "criteria": "kvalita",
        "url": str(g(c, "@id", default="https://www.cka.cz/souteze")),
        "direct_url": str(g(c, "more_info_url", default="") or ""),
    }
    if reg:
        it["extra_tags"] = ["Řízení:" + ("Regulérní (ČKA)" if "regul" in norm(reg) and "neregul" not in norm(reg) else "Neregulérní (ČKA)")]
    return it


# --------------------------------------------------------------------------
# Source 5: municipal official boards (úřední desky) via NKOD open data
# --------------------------------------------------------------------------
NKOD_SPARQL = "https://data.gov.cz/sparql"
BOARDS_FILE = os.path.join(HERE, "desky_seznam.json")
BOARDS_SAMPLE = os.path.join(HERE, "deska_ukazka.json")
BOARDS_QUERY = """
PREFIX dcat: <http://www.w3.org/ns/dcat#>
PREFIX dct: <http://purl.org/dc/terms/>
SELECT DISTINCT ?ds ?url WHERE {
  ?ds a dcat:Dataset ; dct:conformsTo ?spec ; dcat:distribution ?d .
  { ?d dcat:downloadURL ?url } UNION { ?d dcat:accessURL ?url }
  FILTER(CONTAINS(LCASE(STR(?spec)), "desky") || CONTAINS(LCASE(STR(?spec)), "%c3%ba%c5%99edn%c3%ad-desky"))
}
"""
TENDER_WORDS = (r"verejn\w* zakazk|zakazk\w* malého rozsahu|zakazk\w* maleho rozsahu|vyzv\w* k podani|"
                r"vyzv\w* k predlozeni|poptavkov\w* rizeni|zadavaci\w* rizeni|soutez\w* o navrh|architektonick\w* soutez")
FIELD_WORDS = (r"architekt|projektov\w* dokumentac|\bpd\b|\bdusp\b|\bdps\b|studi|urbanis|krajinar|"
               r"verejn\w* prostranstv|revitaliz|regulacni plan|uzemni studi|autorsk\w* dozor|soutez\w* o navrh")
BOARD_EXCLUDE = (r"obsazeni|pracovni\w* mist|referent|vedouci\w* odboru|rozpoctov\w* opatreni|usneseni|"
                 r"verejn\w* vyhlask|opatreni obecne povahy|rozhodnuti o vyber|oznameni o vysledku|zruseni")


def board_list():
    """List of board JSON URLs from NKOD, cached for 7 days."""
    if os.path.exists(BOARDS_FILE):
        cached = json.load(open(BOARDS_FILE, encoding="utf-8"))
        if cached.get("date", "") >= (date.today() - timedelta(days=7)).isoformat() and cached.get("urls"):
            return cached["urls"]
    url = NKOD_SPARQL + "?" + urllib.parse.urlencode({"query": BOARDS_QUERY})
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/sparql-results+json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        data = json.loads(r.read())
    urls = sorted({b["url"]["value"] for b in data["results"]["bindings"]})
    with open(BOARDS_FILE, "w", encoding="utf-8") as f:
        json.dump({"date": date.today().isoformat(), "urls": urls}, f, ensure_ascii=False, indent=1)
    log(f"Úřední desky: z NKOD načteno {len(urls)} adres desek")
    return urls


def fetch_board(url):
    try:
        st, raw = http(url, timeout=25)
        if st != 200:
            return url, None
        return url, json.loads(raw.decode("utf-8-sig"))
    except Exception:  # noqa: BLE001
        return url, None


def fetch_boards(since):
    from concurrent.futures import ThreadPoolExecutor
    urls = board_list()
    items, ok, failed, sample = [], 0, 0, False
    with ThreadPoolExecutor(max_workers=8) as pool:
        for url, board in pool.map(fetch_board, urls):
            if not isinstance(board, dict):
                failed += 1
                continue
            ok += 1
            ico = str(g(board, "provozovatel", "ičo", default="") or "")
            page = str(g(board, "stránka", default="") or url)
            for inf in board.get("informace", []) or []:
                title = pick(g(inf, "název", default=""))
                desc = pick(g(inf, "popis", default=""))
                text = norm(title + " " + desc)
                if not (re.search(TENDER_WORDS, text) and re.search(FIELD_WORDS, text)) or re.search(BOARD_EXCLUDE, text):
                    continue
                posted = iso_date(str(g(inf, "vyvěšení", "datum", default="") or g(inf, "vyvěšení", "datum_a_čas", default="")))
                if posted and posted < since.isoformat():
                    continue
                docs = g(inf, "dokument", default=[]) or []
                link = str(g(inf, "url", default="") or (g(docs, 0, "url", default="") if docs else "") or page)
                if not sample:
                    with open(BOARDS_SAMPLE, "w", encoding="utf-8") as f:
                        json.dump(inf, f, ensure_ascii=False, indent=1)
                    sample = True
                it = {
                    "id": "ud-" + norm(str(g(inf, "iri", default="") or link or title))[-150:],
                    "source": "Úřední deska",
                    "kind": "výzva", "notice_type": "", "category": "Úřední deska",
                    "title": title, "description": desc[:600],
                    "buyer": "", "ico": ico, "place": "", "region": "",
                    "cpv": [], "published": posted,
                    "deadline": iso_date(str(g(inf, "relevantní_do", "datum", default=""))),
                    "value": "", "currency": "CZK", "procedure": "", "procedure_tag": "",
                    "criteria": "", "url": link,
                }
                if not is_noise(it):
                    items.append(it)
    log(f"Úřední desky: přečteno {ok} desek, nedostupných {failed}, nalezeno {len(items)} zakázek")
    return items


# --------------------------------------------------------------------------
# Source 2: contracting-authority profiles - XMLdataVZ (vyhláška 345/2023 Sb.)
# Every profile (E-ZAK, NEN, Tender arena / eGORDION, eVEZA, ...) must answer
# <profil>/XMLdataVZ?od=DDMMYYYY&do=DDMMYYYY with tenders changed in that window.
# The list of profiles comes from ISVZ open data (profily_isvz.csv).
# Profiles that ever had a tender in our field are read daily, the rest weekly.
# --------------------------------------------------------------------------
PROFILES_CSV = os.path.join(HERE, "profily_isvz.csv")
PROFILE_BUDGET_S = 80 * 60          # stop starting new requests after this
PROFILE_BACKFILL_DAYS = 14
PROFILE_MAX_AGE_DAYS = 400          # tenders first published earlier are ignored
HOST_LIMITS = {"nen.nipez.cz": 6, "tenderarena": 1}  # Tender arena + eGORDION share one backend and rate-limit (429)
TA_PACE = {"delay": 2.0}  # seconds between Tender arena requests; grows on 429, shrinks on success
PROFILE_PROCEDURE = [  # (regex on de-accented 'druh_zadavaciho_postupu', tag)
    (r"soutez o navrh", "Soutěž o návrh"), (r"soutezni dialog", "Soutěžní dialog"),
    (r"otevren", "Otevřené řízení"), (r"uzsi", "Užší řízení"), (r"jednaci", "Jednací řízení"),
    (r"zjednodusen\w* podlimit", "Zjednodušené podlimitní"), (r"maleho rozsahu|vzmr", "Malého rozsahu (VZMR)"),
    (r"inovacni", "Inovační partnerství"),
]


def profile_list():
    rows = []
    with open(PROFILES_CSV, encoding="utf-8-sig") as f:
        lines = f.read().splitlines()[1:]
    for line in lines:
        fl = line.split(";")  # names may contain ';' - profile from the left, counts from the right
        if len(fl) < 8 or not fl[0].startswith("http"):
            continue
        url = fl[0].strip()
        m = re.search(r"nen\.nipez\.cz/(?:.*/)?([A-Za-z0-9_.-]+)/?$", url)
        if m and "nen.nipez.cz" in url:  # NEN profile pages come in several spellings
            url = "https://nen.nipez.cz/profil/" + m.group(1)
        rows.append({"profil": url, "zadavatel": ";".join(fl[1:-6]).strip(), "ico": fl[-6].strip(),
                     "v_oboru": int(fl[-2]) if fl[-2].isdigit() else 0})
    best = {}
    for r in rows:  # one row per profile URL (case-insensitive), keep the most relevant counts
        k = r["profil"].lower().rstrip("/")
        if k not in best or r["v_oboru"] > best[k]["v_oboru"]:
            best[k] = r
    return list(best.values())


def profile_xml_url(base, od, do):
    return base.rstrip("/") + f"/XMLdataVZ?od={od:%d%m%Y}&do={do:%d%m%Y}"


def fetch_profile(row, od, do, sems, dead_hosts):
    import threading
    host = urllib.parse.urlsplit(row["profil"]).netloc.replace("www.", "")
    if re.search(r"tenderarena|egordion", host):
        host = "tenderarena"
    if dead_hosts.get(host, 0) >= 15:
        return row, "host", []
    if host == "nen.nipez.cz" and (do - od).days > 10:
        # big NEN profiles (e.g. Ministry of Defence) time out on long windows - read them in 10-day slices
        got, cur = [], od
        while cur < do:
            nxt = min(cur + timedelta(days=10), do)
            _, status, part = fetch_profile(row, cur, nxt, sems, dead_hosts)
            if status != "ok":
                return row, status, got
            got += part
            cur = nxt
        seen = {}
        for it in got:  # a tender can appear in several slices; keep the last (newest) record
            seen[it["id"]] = it
        return row, "ok", list(seen.values())
    url = profile_xml_url(row["profil"], od, do)
    sem = sems.setdefault(host, threading.BoundedSemaphore(HOST_LIMITS.get(host, 3)))
    err = ""
    for attempt in range(1, 5):
        with sem:
            try:
                st, raw = http(url, timeout=180 if host == "nen.nipez.cz" else 90)
            except Exception as e:  # noqa: BLE001
                st, raw, err = 0, b"", type(e).__name__
            if host == "tenderarena":
                if st == 429:
                    TA_PACE["delay"] = min(TA_PACE["delay"] * 1.5, 30)
                elif 200 <= st < 300:
                    TA_PACE["delay"] = max(TA_PACE["delay"] * 0.97, 1.0)
                time.sleep(TA_PACE["delay"])  # one request at a time, adaptive pace
        if 200 <= st < 300:
            dead_hosts[host] = 0
            try:
                return row, "ok", parse_profile_xml(raw, row)
            except ET.ParseError:
                # E-ZAK answers 212 + a note when the buyer has no VVZ profile number: read its HTML list instead
                got = ezak_html(row) if host != "tenderarena" and "nen.nipez" not in host else None
                return (row, "ok", got) if got is not None else (row, "xml", [])
        err = f"HTTP {st}" if st else err
        if st == 400 and host != "tenderarena" and "nen.nipez" not in host and "profile_display" not in row["profil"]:
            got = ezak_subprofiles(row, od, do)  # E-ZAK with several profiles answers 400 on its root
            if got is not None:
                dead_hosts[host] = 0
                return row, "ok", got
        if st == 429:  # rate limited - back off, but it is not a dead server
            if host != "tenderarena":
                time.sleep(20 * attempt)
            continue
        if st in (400, 401, 403, 404, 410) or attempt >= 2:
            break
        time.sleep(5)
    if st != 429 and st not in (400, 401, 403, 404, 410):
        dead_hosts[host] = dead_hosts.get(host, 0) + 1
    return row, err, []


def ezak_html(row):
    """Fallback for E-ZAK profiles without XMLdataVZ: newest 15 tenders from the profile's HTML page."""
    parts = urllib.parse.urlsplit(row["profil"])
    host = parts.scheme + "://" + parts.netloc
    page = row["profil"] if "profile_display" in row["profil"] else host + "/contract_index.html"
    st, raw = http(page + ("&" if "?" in page else "?") + "orderby=date_start&direction=desc", timeout=60)
    if st != 200:
        return None
    text = raw.decode("utf-8", "replace")
    if "contract_display_" not in text:
        return None
    cut = (date.today() - timedelta(days=PROFILE_MAX_AGE_DAYS)).isoformat()
    out = []
    for chunk in text.split("row-separator-top")[1:]:
        m = re.search(r'contract_display_(\d+)\.html"[^>]*>\s*(.*?)\s*</a>', chunk, re.S)
        if not m:
            continue
        cid, title = m.group(1), html.unescape(re.sub(r"<[^>]+>|\s+", " ", m.group(2))).strip()
        bm = re.search(r'class="sub-name".*?<a[^>]*>(.*?)</a>', chunk, re.S)
        buyer = html.unescape(bm.group(1)).strip() if bm else row.get("zadavatel", "")
        tds = [html.unescape(re.sub(r"<[^>]+>|\s+", " ", t)).strip()
               for t in re.findall(r"<td(?![^>]*colspan)[^>]*>(.*?)</td>", chunk, re.S)][:4]
        rezim, faze, start, lhuta = (tds + ["", "", "", ""])[:4]
        def d(x):
            mm = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", x)
            return f"{mm.group(3)}-{mm.group(2)}-{mm.group(1)}" if mm else ""
        published = d(start)
        if published and published < cut:
            continue
        f = norm(faze)
        kind = "zrušeno" if "zrus" in f else "výsledek" if re.search(r"zadan|ukoncen|uzavren|vyhodnocen", f) else "výzva"
        out.append({
            "id": "prof-" + norm(parts.netloc + "|" + (row.get("ico") or row["profil"]) + "|VZ-" + cid)[-160:],
            "source": "Profil zadavatele", "kind": kind, "notice_type": faze, "category": rezim,
            "title": title, "description": "", "buyer": buyer, "ico": row.get("ico", ""),
            "place": "", "region": "", "cpv": [], "published": published, "deadline": d(lhuta),
            "value": "", "currency": "CZK", "procedure": "", "procedure_tag": "", "criteria": "",
            "url": row["profil"], "direct_url": f"{host}/contract_display_{cid}.html", "oid": "VZ-" + cid,
        })
    return out


def ezak_subprofiles(row, od, do):
    """E-ZAK root with several buyer profiles: list them on profile_index.html and read each."""
    parts = urllib.parse.urlsplit(row["profil"])
    host = parts.scheme + "://" + parts.netloc
    st, raw = http(host + "/profile_index.html", timeout=60)
    if st != 200:
        return None
    ids = list(dict.fromkeys(re.findall(r"profile_display_(\d+)\.html", raw.decode("utf-8", "replace"))))[:60]
    if not ids:
        return None
    out = []
    for i in ids:
        sub = dict(row, profil=f"{host}/profile_display_{i}.html", zadavatel="", ico="")
        st, raw = http(profile_xml_url(sub["profil"], od, do), timeout=90)
        if st == 200:
            try:
                out += parse_profile_xml(raw, sub)
            except ET.ParseError:
                pass
        time.sleep(0.5)
    return out


def fetch_profiles(since):
    from concurrent.futures import ThreadPoolExecutor, as_completed
    if not os.path.exists(PROFILES_CSV):
        log("Profily: chybí profily_isvz.csv")
        return []
    state = PROFILE_STATE["runs"]
    today = date.today()
    due = []
    for row in profile_list():
        last = state.get(row["profil"])
        is_ta = re.search(r"tenderarena|egordion", row["profil"])
        if row["v_oboru"] > 0:  # Tender arena is rate-limited (~400 reads/run): its profiles every 5 days (open tenders come via its search)
            ok = last is None or last <= (today - timedelta(days=5 if is_ta else 1)).isoformat()
        else:  # weekly, first pass spread over the week by a stable hash
            ok = (last <= (today - timedelta(days=7)).isoformat()) if last else \
                 (sum(row["profil"].encode()) % 7 == today.weekday())
        if ok:
            due.append(row)
    due.sort(key=lambda r: (r["profil"] in state, -r["v_oboru"]))  # never-read profiles first, then the most relevant  # most productive profiles first (matters if the budget runs out)
    log(f"Profily: ke stažení {len(due)} profilů ({sum(1 for r in due if r['v_oboru'])} denních)")
    sems, dead, stats, items = {}, {}, {}, []
    t0 = time.time()

    def lane_key(row):
        h = urllib.parse.urlsplit(row["profil"]).netloc.replace("www.", "")
        return "tenderarena" if re.search(r"tenderarena|egordion", h) else h

    def one(row):
        if time.time() - t0 > PROFILE_BUDGET_S:
            return row, "budget", []
        last = state.get(row["profil"])
        od = (date.fromisoformat(last) - timedelta(days=2)) if last else today - timedelta(days=PROFILE_BACKFILL_DAYS)
        return fetch_profile(row, od, today, sems, dead)

    def lane(rows):  # big hosts get dedicated sequential lanes, so they never block the shared pool
        return [one(r) for r in rows]

    lanes, shared = [], []
    for key in ("nen.nipez.cz", "tenderarena"):
        rows = [r for r in due if lane_key(r) == key]
        k = HOST_LIMITS[key]
        lanes += [rows[i::k] for i in range(k) if rows[i::k]]
    shared = [r for r in due if lane_key(r) not in HOST_LIMITS]
    done = 0

    def collect(results):
        nonlocal done
        for row, status, got in results:
            done += 1
            stats[status] = stats.get(status, 0) + 1
            if status == "ok":
                state[row["profil"]] = today.isoformat()
                items.extend(got)
            if done % 250 == 0:
                progress(f"Profily: {done}/{len(due)}, {len(items)} zakázek, {time.time() - t0:.0f} s")

    with ThreadPoolExecutor(max_workers=len(lanes) + 20) as pool:
        lane_futs = [pool.submit(lane, rows) for rows in lanes]
        for fut in as_completed([pool.submit(one, r) for r in shared]):
            collect([fut.result()])
        for fut in as_completed(lane_futs):
            collect(fut.result())
    log("Profily: " + ", ".join(f"{k} {v}" for k, v in sorted(stats.items(), key=lambda x: -x[1]))
        + f"; nedostupné servery: {', '.join(h for h, c in dead.items() if c >= 15) or '-'}"
        + f"; tempo Tender arena {TA_PACE['delay']:.1f} s")
    return items


PROFILE_STATE = {"runs": {}}

# --------------------------------------------------------------------------
# Source 2b: Tender arena "chytré vyhledávání" - open tenders across all Tender arena /
# eGORDION profiles. Semantic search, top 100 per query, no paging. Cheap (one request per
# query), so it catches open tenders on the day even when the rate-limited profile lane lags.
# It also maps the buyer's tender id (VZ0265382) to the public detail page.
# --------------------------------------------------------------------------
TA_SEARCH = "https://api.tenderarena.cz/ta/profil/ai/seznam-zakazek/vyhledat"
TA_DETAIL = "https://tenderarena.cz/dodavatel/zakazka/"
TA_IDS = {}  # idProZadavatele -> detail URL (persisted in data.json)
TA_QUERIES = [
    "architektura", "architektonická studie", "projektová dokumentace", "zpracování projektové dokumentace stavby",
    "dokumentace pro povolení stavby", "dokumentace pro provádění stavby", "územní plán", "územní studie",
    "urbanistická studie", "regulační plán", "masterplan", "krajinářská architektura", "park a zeleň",
    "veřejné prostranství", "revitalizace náměstí", "autorský dozor", "technický dozor stavebníka",
    "soutěž o návrh", "architektonická soutěž", "design and build", "návrh interiéru", "studie proveditelnosti",
    "plán udržitelné mobility", "cyklostezka projekt", "rekonstrukce památky projekt", "přístavba školy projekt",
    "projekt chodníků a komunikací", "BIM projektant",
]


def fetch_ta_search(since):
    found = {}
    for q in TA_QUERIES:
        body = {"strankovani": {"pocetZaznamu": 100, "stranka": 1}, "filtr": {"dotaz": q}}
        for attempt in range(3):
            st, raw = http(TA_SEARCH, data=body, timeout=60)
            if st != 429:
                break
            time.sleep(30 * (attempt + 1))
        time.sleep(3)
        if st != 200:
            log(f"Tender arena hledání '{q}': HTTP {st}")
            continue
        for r in json.loads(raw).get("polozky", []) or []:
            found[str(r.get("id"))] = r
    items = []
    for tid, r in found.items():
        url = TA_DETAIL + tid
        if r.get("idProZadavatele"):
            TA_IDS[str(r["idProZadavatele"])] = url
        summ = r.get("manazerskeShrnutiZadavaciDokumentace") or {}
        items.append({
            "id": "ta-" + tid, "source": "Tender arena", "kind": "výzva", "notice_type": "", "category": "",
            "title": html.unescape(str(r.get("nazev") or "")).strip(),
            "description": str(summ.get("predmetZakazky") or "")[:600],
            "buyer": str(r.get("nazevZadavatele") or ""), "ico": str(r.get("idZadavatele") or ""),
            "place": "", "region": "", "cpv": [],
            "published": "", "deadline": iso_date(str(r.get("lhutaProPodaniNabidek") or r.get("lhutaProDoruceniZadostiOUcast") or "")),
            "value": "", "currency": "CZK", "procedure": "", "procedure_tag": "", "criteria": "",
            "url": url, "direct_url": url, "oid": str(r.get("idProZadavatele") or ""),
        })
    return items




def parse_profile_xml(raw, row):
    root = ET.fromstring(raw)
    for el in root.iter():  # drop namespaces
        if "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    base = row["profil"]
    buyer = (root.findtext("zadavatel/nazev_zadavatele") or row.get("zadavatel") or "").strip()
    ico = (root.findtext("zadavatel/ico_zadavatele") or row.get("ico") or "").strip()
    parts = urllib.parse.urlsplit(base)
    host = parts.scheme + "://" + parts.netloc
    cut = (date.today() - timedelta(days=PROFILE_MAX_AGE_DAYS)).isoformat()
    out = []
    for z in root.iter("zakazka"):
        def t(path):
            return html.unescape(z.findtext(path) or "").strip()
        title = t("nazev_vz")
        oid = t("id_objektu")
        if not title or not oid:
            continue
        postupy = z.findall("casti_vz/cast_zakazky/zadavaci_postup_casti") + z.findall("zadavaci_postupy/zadavaci_postup")
        published, deadline, states, druh, cpvs, docs = "", "", [], "", set(), []
        for pp in postupy:
            d = iso_date(pp.findtext("datum_uverejneni") or "")
            published = min(filter(None, [published, d])) if (published or d) else ""
            for l in pp.findall("lhuty_zadavaciho_postupu/lhuta"):
                if re.search(r"podani|nabid|zadost|navrh", norm(l.findtext("druh_lhuty") or "")):
                    deadline = max(deadline, iso_date(l.findtext("datum_konce_lhuty") or ""))
            s = norm(pp.findtext("stav_zadavaciho_postupu") or "")
            if s:
                states.append(s)
            if pp.findtext("datum_zruseni_rizeni"):
                states.append("zrusen")
            druh = druh or (pp.findtext("druh_zadavaciho_postupu") or "").strip()
            docs += [iso_date(x.text or "") for x in pp.iter("cas_vlozeni_na_profil") if x.text]
        if not published and docs:
            published = min(d for d in docs if d)
        if published and published < cut:
            continue
        for c in [t("hlavni_cpv")] + [x.text or "" for x in z.iter() if "cpv" in x.tag]:
            cpvs.update(c2 for c2 in re.findall(r"\d{8}", c) if c2 != "00000000")
        if states and all("zrus" in s for s in states):
            kind = "zrušeno"
        elif states and all(re.search(r"dokoncen|zadan|ukoncen|uzavren|zrus", s) for s in states):
            kind = "výsledek"
        else:
            kind = "výzva"
        proc_tag = next((tg for rx, tg in PROFILE_PROCEDURE if re.search(rx, norm(druh))), "")
        # direct link to the tender detail
        direct = base
        m = re.fullmatch(r"VZ-?(\d+)", oid)
        if re.search(r"tenderarena|egordion", host):
            direct = TA_IDS.get(oid, "")
        elif "nen.nipez.cz" in host:
            direct = "https://nen.nipez.cz/verejne-zakazky/detail-zakazky/" + oid.replace("/", "-")
        elif m and not re.search(r"tenderarena|egordion", host):
            direct = f"{host}/contract_display_{m.group(1)}.html"  # E-ZAK
        out.append({
            "id": "prof-" + norm(parts.netloc + "|" + (ico or base) + "|" + oid)[-160:],
            "source": "Profil zadavatele",
            "kind": kind,
            "notice_type": ", ".join(sorted(set(states))),
            "category": t("rezim_vz"),
            "title": title,
            "description": t("predmet_vz")[:600],
            "buyer": buyer, "ico": ico, "place": "", "region": "",
            "cpv": sorted(cpvs),
            "published": published, "deadline": deadline,
            "value": t("predpokladana_hodnota") or t("predpokladana_hodnota_bez_dph"),
            "currency": "CZK",
            "procedure": druh, "procedure_tag": proc_tag, "criteria": "",
            "url": base, "direct_url": direct, "oid": oid,
        })
    return out


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
AUDIT_FILE = os.path.join(HERE, "vyrazene.csv")


def main():
    if "--server" in sys.argv:
        return serve()
    days = None
    if "--offline" in sys.argv:  # no downloads: re-tag and re-export the stored data (after rule changes)
        OFFLINE[0] = True
    if "--days" in sys.argv:
        days = int(sys.argv[sys.argv.index("--days") + 1])
    run(days)


OFFLINE = [False]


def run(days=None):
    store = {"items": {}, "last_run": None, "version": STORE_VERSION}
    if os.path.exists(STORE):
        with open(STORE, encoding="utf-8") as f:
            loaded = json.load(f)
        if loaded.get("version") == STORE_VERSION:
            store = loaded
        else:
            log("Databáze ze starší verze skriptu - zakládám znovu.")
    if days is None:
        if store.get("last_run"):
            since = datetime.fromisoformat(store["last_run"]).date() - timedelta(days=1)
        else:
            days = 45
    if days is not None:
        since = date.today() - timedelta(days=days)

    log(f"=== Start, stahuji od {since} ===")
    new = []
    runs = store.setdefault("source_runs", {})
    # re-apply the current board filter to already stored board items
    for k in [k for k, v in store["items"].items() if v["source"] == "Úřední deska"]:
        t = norm(store["items"][k]["title"] + " " + store["items"][k].get("description", ""))
        if not (re.search(TENDER_WORDS, t) and re.search(FIELD_WORDS, t)) or re.search(BOARD_EXCLUDE, t):
            del store["items"][k]
    # "Úřední desky" (fetch_boards) disabled 2026-11-19: diagnostics over 529 boards / 90 days found
    # no tenders in our field. Add ("Úřední desky", fetch_boards) back here to re-enable.
    # Hlídač státu disconnected 2026-12-07: free API quota exhausted; profiles (XMLdataVZ) cover the same
    # tenders directly. Stored Hlídač records stay in the database. Re-add ("Hlídač státu", fetch_hlidac) to use it.
    PROFILE_STATE["runs"] = store.setdefault("profile_runs", {})
    TA_IDS.update(store.setdefault("ta_ids", {}))
    sources = (("TED", fetch_ted), ("ČKA", fetch_cka), ("Tender arena", fetch_ta_search), ("Profily", fetch_profiles))
    if OFFLINE[0]:
        sources = ()
    for name, fn in sources:
        # a source that never succeeded starts with a 45-day backfill
        src_since = since if (name in runs or days is not None) else date.today() - timedelta(days=45)
        if name == "Úřední desky" and days is None and runs.get(name, "")[:10] == date.today().isoformat():
            log("Úřední desky: dnes už staženy, přeskakuji (nejpomalejší zdroj, stačí 1x denně)")
            continue
        t0 = time.time()
        try:
            if name in ("Hlídač státu", "ČKA"):
                got = fn(src_since, first_run=name not in runs)
            else:
                got = fn(src_since)
            log(f"{name}: staženo {len(got)} ({time.time() - t0:.0f} s)")
            new += got
            if got or name == "Úřední desky":
                runs[name] = datetime.now().isoformat(timespec="seconds")
        except Exception as e:  # noqa: BLE001
            log(f"{name}: SELHALO - {type(e).__name__}: {e}")

    store["ta_ids"] = TA_IDS
    for it in list(store["items"].values()) + new:
        if it.get("source") == "Profil zadavatele" and it.get("oid") in TA_IDS \
                and (not it.get("direct_url") or it["direct_url"] == it.get("url")):
            it["direct_url"] = TA_IDS[it["oid"]]
    try:
        fill_regions(new)
    except Exception as e:  # noqa: BLE001
        log(f"ARES: SELHALO - {type(e).__name__}: {e}")
    # source filter: applied to new items and re-applied to stored ones (so edits of the lists take effect)
    audit = store.setdefault("rejected", {})
    kept_new, rejected = [], 0
    for it in new:
        if passes_filter(it):
            kept_new.append(it)
        else:
            rejected += 1
            if re.search(AUDIT_WORDS, norm(it.get("title", ""))):
                audit[it["id"]] = {k: it.get(k, "") for k in ("published", "source", "title", "buyer", "url")}
                audit[it["id"]]["cpv"] = " ".join(it.get("cpv", [])[:3])
    for k in [k for k, v in store["items"].items() if not passes_filter(v)]:
        del store["items"][k]
    new = kept_new
    log(f"Filtr: ponecháno {len(new)}, vyřazeno {rejected} (z toho {len(audit)} stavebně znějících je ve vyrazene.csv)")
    cut = (date.today() - timedelta(days=60)).isoformat()
    store["rejected"] = {k: v for k, v in audit.items() if (v.get("published") or "9999") >= cut}
    import csv
    with open(AUDIT_FILE, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["zveřejněno", "zdroj", "název", "zadavatel", "CPV", "odkaz"])
        for v in sorted(store["rejected"].values(), key=lambda v: v.get("published", ""), reverse=True):
            w.writerow([v.get("published"), v.get("source"), v.get("title"), v.get("buyer"), v.get("cpv"), v.get("url")])
    added = 0
    today = date.today().isoformat()
    for it in new:
        tag(it)
        old = store["items"].get(it["id"])
        it["first_seen"] = old["first_seen"] if old else today
        if not old:
            added += 1
        store["items"][it["id"]] = it
    for it in store["items"].values():  # re-tag everything, so rule changes apply to older records too
        tag(it)
    if not OFFLINE[0]:
        store["last_run"] = datetime.now().astimezone().isoformat(timespec="seconds")  # with UTC offset

    with open(STORE, "w", encoding="utf-8") as f:
        json.dump(store, f, ensure_ascii=False, separators=(",", ":"))

    # the same tender can come from several sources (and TED has both the call and the result
    # notice) - merge them: richest record first, latest status, every source link, best direct link
    prio = {"ČKA": 0, "TED": 1, "Profil zadavatele": 2, "Tender arena": 3, "Hlídač státu": 4}
    status_rank = {"výzva": 0, "předběžné": 0, "výsledek": 1, "zrušeno": 2}
    groups, order = {}, []
    for i in sorted(store["items"].values(), key=lambda x: (prio.get(x["source"], 9), status_rank.get(x["kind"], 0))):
        t = norm(i["title"])
        keys = [t + "|" + norm(i.get("buyer", ""))[:15]]
        if len(t) >= 40:  # long titles are unique enough even if the buyer name differs between sources
            keys.append(t)
        gid = next((groups[k] for k in keys if k in groups), None)
        if gid is None:
            gid = len(order)
            order.append([])
        for k in keys:
            groups[k] = gid
        order[gid].append(i)
    cutoff = (date.today() - timedelta(days=PAGE_DAYS)).isoformat()
    out = []
    for grp in order:
        m = dict(grp[0])
        links, direct, direct_own = [], "", False
        for i in grp:
            if i.get("url") and all(l["url"] != i["url"] for l in links):
                label = i["source"] + {"výsledek": " · výsledek", "zrušeno": " · zrušení"}.get(i["kind"], "")
                links.append({"label": label, "url": i["url"]})
            if i["source"] in ("Profil zadavatele", "Tender arena") and i.get("direct_url"):
                if not direct_own:
                    direct, direct_own = i["direct_url"], True  # the tender page in the buyer's e-tool wins
            elif not direct_own:
                direct = direct or i.get("direct_url", "")
            if status_rank.get(i["kind"], 0) > status_rank.get(m["kind"], 0):
                m["kind"] = i["kind"]
            m["deadline"] = m.get("deadline") or i.get("deadline", "")
            m["region"] = m.get("region") or i.get("region", "")
            m["tags"] = sorted(set(m.get("tags", [])) | {t for t in i.get("tags", []) if t.startswith("Kraj:")})
        if (m.get("published") or m["first_seen"]) < cutoff:
            continue
        out.append({  # only what the page needs - keeps data.js small
            "id": m["id"], "source": m["source"], "kind": m["kind"], "category": m.get("category", ""),
            "title": m["title"], "description": m.get("description", "")[:280], "buyer": m.get("buyer", ""),
            "place": m.get("place", "")[:60], "region": m.get("region", ""), "published": m.get("published", ""),
            "deadline": m.get("deadline", ""), "value": m.get("value", ""), "criteria": m.get("criteria", ""),
            "tags": m["tags"], "first_seen": m["first_seen"], "links": links,
            "href": direct or m.get("url", ""),
        })
    items = sorted(out, key=lambda x: (x.get("published") or x["first_seen"]), reverse=True)
    payload = {"updated": store["last_run"], "demo": False, "count": len(items), "items": items}
    with open(OUT_JS, "w", encoding="utf-8") as f:
        f.write("window.ARCHIRADAR_DATA = ")
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
        f.write(";\n")
    log(f"data.js: {len(items)} zakázek, {os.path.getsize(OUT_JS) / 1e6:.1f} MB")
    log(f"=== Hotovo: {added} nových, celkem {len(store['items'])} záznamů v databázi ===")
    trim_log()


def trim_log(keep=3000):
    """Keep the log file short (it is committed to the repository every day)."""
    try:
        with open(LOG, encoding="utf-8") as f:
            lines = f.readlines()
        if len(lines) > keep:
            with open(LOG, "w", encoding="utf-8") as f:
                f.writelines(lines[-keep:])
    except OSError:
        pass


# --------------------------------------------------------------------------
# Local web server: serves archiradar.html and lets its "Obnovit" button run the fetcher
# --------------------------------------------------------------------------
PORT = 8765


def serve(port=PORT):
    import http.server
    import threading
    import webbrowser
    root = os.path.dirname(HERE)
    job = {"running": False, "started": None, "finished": None, "error": ""}
    lock = threading.Lock()

    def work():
        try:
            run(None)
        except Exception as e:  # noqa: BLE001
            job["error"] = f"{type(e).__name__}: {e}"
            log("SELHALO: " + job["error"])
        finally:
            job["running"] = False
            job["finished"] = datetime.now().isoformat(timespec="seconds")

    def status():
        return dict(job, progress=PROGRESS["text"])

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=root, **kwargs)

        def log_message(self, *args):
            pass

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def send_json(self, obj):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.startswith("/api/status"):
                return self.send_json(status())
            if self.path in ("/", ""):
                self.path = "/archiradar.html"
            return super().do_GET()

        def do_POST(self):
            origin = self.headers.get("Origin", "")
            if origin and not re.match(r"^http://(localhost|127\.0\.0\.1):%d$" % port, origin):
                return self.send_error(403)
            if self.path.startswith("/api/refresh"):
                with lock:
                    if not job["running"]:
                        job.update(running=True, started=datetime.now().isoformat(timespec="seconds"), error="")
                        threading.Thread(target=work, daemon=True).start()
                return self.send_json(status())
            return self.send_error(404)

    url = f"http://localhost:{port}/"
    try:
        server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        print(f"Archiradar už běží - otevírám {url}")
        webbrowser.open(url)
        return
    print(f"Archiradar běží na {url}  (okno Terminálu nech otevřené, zavřením se aplikace vypne)")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
