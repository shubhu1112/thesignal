"""signal_pipeline.py — unified high-volume news ingestion engine.  [EXTENDED]

All sources live in THIS single file. No sibling modules needed.

Pull passes:
  Pass 1 — FAST   : RSS + Google News + lightweight open APIs (48 workers)
  Pass 2 — POLITE : PubMed, arXiv, OpenAlex, Semantic Scholar, CrossRef,
                    Congress.gov, Federal Register, NASA APOD
                    (6 workers, 0.15s stagger — respects fair-use)
  Pass 3 — GDELT  : focus-region core + domain queries, TIME-SLICED for volume
                    (8 workers, 0.6s stagger)

De-dup layers (applied per article):
  LAYER 0 — CACHE    : in-run hash cache (short-circuits before DB)
  LAYER 1 — HASH     : exact title/url/description hash (instant)
  LAYER 2 — SEMANTIC : TF-IDF + cosine similarity (NLP/ML, catches rewrites)

═══════════════════════════════════════════════════════════════════════════════
EXTENSION NOTES (freshness-maximizing build)
  • RSS expansion packs V10/V11/V12 appended below (real publisher feeds).
  • GNews: KEYWORD SEARCH is now OFF by default (set GNEWS_KEYWORD_SEARCH=1 to
    restore). RSS + GNews Top/Topic + GDELT carry the volume. This removes the
    ~12k-job time sink that dominated run time.
  • GDELT: time-sliced pagination (_fetch_gdelt_sliced) carves the lookback into
    windows so each (country,category) pair can return up to ~3000 records
    instead of the hard 250/call cap — the only real way to raise GDELT volume.
    Defaults are now deepened (72h back, 24h fine-sliced) for max volume.
  • Freshness windows: run_all accepts mode-driven windows so "latest" pulls
    bias toward the last few hours.
═══════════════════════════════════════════════════════════════════════════════
"""
import re
import time
import json
import base64
from unittest import result
import urllib.parse as up
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta

import feedparser
import requests
from sqlmodel import Session

from . import config
from .news_service import _upsert, _parse_dt
from .semantic_dedup import SemanticDeduper
from .models import RunMeta
from .nlp_utils import extract_nlp

UA     = {"User-Agent": "Mozilla/5.0 (compatible; SignalPipeline/4.0)"}
UA_GOV = {"User-Agent": "SignalPipeline contact@example.com"}
HTTP_TIMEOUT = 25


# ── Global Google News rate limiter ──────────────────────────────────────────
# Google News aggressively rate-limits (HTTP 429). With thousands of concurrent
# search requests the old code spent most of a run sleeping on 429 backoffs —
# the dominant reason a pull took 5-6 hours. A shared token bucket paces ALL
# google-news requests across every worker thread to a steady, polite rate so we
# stay under the limit instead of tripping it and retry-storming. Tune with
# GNEWS_RATE_PER_SEC in .env.
import os as _os_rl
import threading as _threading


class _RateLimiter:
    """Simple thread-safe token bucket: at most `rate` acquisitions per second
    on average, shared across all worker threads."""
    def __init__(self, rate_per_sec: float):
        self.min_interval = 1.0 / rate_per_sec if rate_per_sec > 0 else 0.0
        self._lock = _threading.Lock()
        self._next_at = 0.0

    def acquire(self):
        if self.min_interval <= 0:
            return
        with self._lock:
            now = time.monotonic()
            wait = self._next_at - now
            if wait > 0:
                time.sleep(wait)
                self._next_at += self.min_interval
            else:
                self._next_at = now + self.min_interval


def _gnews_rate() -> float:
    try:
        return float(_os_rl.getenv("GNEWS_RATE_PER_SEC", "12"))
    except ValueError:
        return 12.0


_GNEWS_LIMITER = _RateLimiter(_gnews_rate())

# ── GDELT rate limiter ───────────────────────────────────────────────────────
# Time-slicing multiplies GDELT request count ~12x. GDELT throttles aggressive
# callers, so pace ALL gdelt requests through a shared bucket too. Default is a
# conservative ~1 req/sec; overnight runs don't care about wall-clock.
def _gdelt_rate() -> float:
    try:
        return float(_os_rl.getenv("GDELT_RATE_PER_SEC", "1.0"))
    except ValueError:
        return 1.0


_GDELT_LIMITER = _RateLimiter(_gdelt_rate())


# ═══════════════════════════════════════════════════════════════════════════════
# SHARED HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def _fix_mojibake(s):
    if not s:
        return s
    if not any(ch in s for ch in ("Ã", "ì", "ë", "í", "â", "ê", "ð", "Â")):
        return s
    try:
        return s.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s


_CATEGORY_RULES = [
    ("environment", [r"\bclimate\b", r"\bemission", r"\bcarbon\b", r"\brenewable\b",
        r"\bwildfire\b", r"\bpollution\b", r"\bsolar\b", r"\bgreenhouse\b",
        r"\benvironment", r"\bsustainab", r"\bflood", r"\bdrought\b"]),
    ("science",     [r"\bnasa\b", r"\bastronom", r"\bphysics\b", r"\bbiology\b",
        r"\bchemistry\b", r"\bquantum\b", r"\bgenome\b", r"\btelescope\b",
        r"\bexoplanet\b", r"\bfossil\b", r"\bspecies\b", r"\bgalaxy\b"]),
    ("health",      [r"\bhealth\b", r"\bvaccine\b", r"\bdisease\b", r"\bhospital\b",
        r"\bcovid\b", r"\bcancer\b", r"\bmedical\b", r"\bdoctor", r"\bpandemic\b"]),
    ("technology",  [r"\bai\b", r"\bartificial intelligence\b", r"\bsoftware\b",
        r"\bchip\b", r"\bsemiconductor\b", r"\bsmartphone\b", r"\bstartup\b",
        r"\bcrypto\b", r"\bcybersecurit", r"\btech(nology)?\b", r"\brobot"]),
    ("sports",      [r"\bmatch\b", r"\btournament\b", r"\bleague\b", r"\bcricket\b",
        r"\bfootball\b", r"\bnba\b", r"\bolympic", r"\bworld cup\b", r"\bipl\b"]),
    ("entertainment",[r"\bmovie\b", r"\bfilm\b", r"\bbollywood\b", r"\bhollywood\b",
        r"\bcelebrit", r"\bmusic\b", r"\bnetflix\b", r"\bbox office\b"]),
    ("business",    [r"\bmarket\b", r"\bstocks?\b", r"\bsensex\b", r"\bnifty\b",
        r"\bipo\b", r"\bearnings\b", r"\beconom", r"\binflation\b", r"\bbank\b",
        r"\bbusiness\b", r"\bnasdaq\b"]),
    ("politics",    [r"\belection\b", r"\bparliament\b", r"\bsenate\b", r"\bpresident\b",
        r"\bgovernment\b", r"\bpolitic", r"\bminister\b", r"\bpolicy\b"]),
    ("world",       [r"\bworld\b", r"\binternational\b", r"\bglobal\b", r"\bnation",
        r"\bborder\b", r"\bwar\b", r"\bconflict\b", r"\bsummit\b"]),
]
_compiled = [(c, [re.compile(p, re.I) for p in pats]) for c, pats in _CATEGORY_RULES]


def _classify(title, description, force=None):
    if force:
        return force
    blob = f"{title} {description}".lower()
    for cat, regexes in _compiled:
        if any(rx.search(blob) for rx in regexes):
            return cat
    return "general"


_INDIA_TERMS = [
    r"\bindia\b", r"\bindian\b", r"\bdelhi\b", r"\bmumbai\b", r"\bbengaluru\b",
    r"\bbangalore\b", r"\bchennai\b", r"\bkolkata\b", r"\bhyderabad\b",
    r"\bpune\b", r"\bahmedabad\b", r"\bgujarat\b", r"\bkerala\b",
    r"\bmaharashtra\b", r"\bkarnataka\b", r"\btamil nadu\b", r"\buttar pradesh\b",
    r"\bmodi\b", r"\bbjp\b", r"\brbi\b", r"\bsebi\b", r"\bsensex\b", r"\bnifty\b",
    r"\bbse\b", r"\bnse\b", r"\brupee\b", r"\b₹", r"\blok sabha\b",
    r"\brajya sabha\b", r"\bbollywood\b", r"\bipl\b", r"\breliance\b", r"\btata\b",
    r"\badani\b", r"\binfosys\b", r"\bwipro\b", r"\bhdfc\b", r"\bicici\b",
    r"\bzomato\b", r"\bpaytm\b", r"\bnew delhi\b", r"\bgst\b", r"\bcrore\b",
    r"\blakh\b",
]
_INDIA_RX = [re.compile(p, re.I) for p in _INDIA_TERMS]
_INDIA_DOMAINS = (
    "indiatimes", "hindustantimes", "thehindu", "ndtv", "moneycontrol",
    "economictimes", "livemint", "business-standard", "indianexpress",
    "inc42", "yourstory", "gadgets360", "firstpost", "news18", "dnaindia",
    "deccanherald", "scroll.in",
)

_REGION_TERMS = {
    "Middle East": [
        r"\bdubai\b", r"\babu dhabi\b", r"\buae\b", r"\bsaudi\b", r"\briyadh\b",
        r"\bqatar\b", r"\bdoha\b", r"\bkuwait\b", r"\bbahrain\b", r"\boman\b",
        r"\bisrael\b", r"\bjerusalem\b", r"\btel aviv\b", r"\bgaza\b",
        r"\biran\b", r"\btehran\b", r"\biraq\b", r"\bbaghdad\b", r"\bsyria\b",
        r"\blebanon\b", r"\bemirates\b",
    ],
    "Asia": [
        r"\bchina\b", r"\bbeijing\b", r"\bshanghai\b", r"\bjapan\b", r"\btokyo\b",
        r"\bkorea\b", r"\bseoul\b", r"\bsingapore\b", r"\bmalaysia\b",
        r"\bindonesia\b", r"\bjakarta\b", r"\bthailand\b", r"\bbangkok\b",
        r"\bvietnam\b", r"\bhanoi\b", r"\bphilippines\b", r"\bmanila\b",
        r"\bpakistan\b", r"\bbangladesh\b", r"\bsri lanka\b", r"\bnepal\b",
        r"\btaiwan\b", r"\btaipei\b", r"\bhong kong\b", r"\byuan\b", r"\byen\b",
        r"\bkuala lumpur\b", r"\bmyanmar\b", r"\bcambodia\b", r"\blaos\b",
        r"\bkazakhstan\b", r"\bastana\b", r"\buzbekistan\b", r"\btashkent\b",
        r"\bkyrgyzstan\b", r"\btajikistan\b", r"\bturkmenistan\b",
        r"\bcentral asia\b",
    ],
    "North America": [
        r"\bunited states\b", r"\bu\.s\.\b", r"\bus\b", r"\bamerica\b",
        r"\bwashington\b", r"\bnew york\b", r"\bcalifornia\b", r"\btexas\b",
        r"\bcanada\b", r"\bottawa\b", r"\btoronto\b", r"\bmexico\b",
        r"\bwhite house\b", r"\bbiden\b", r"\btrump\b", r"\bnasdaq\b",
        r"\bwall street\b", r"\bfederal reserve\b", r"\bdollar\b",
    ],
    "South America": [
        r"\bbrazil\b", r"\bbrasil\b", r"\bsao paulo\b", r"\brio de janeiro\b",
        r"\bargentina\b", r"\bbuenos aires\b", r"\bchile\b", r"\bsantiago\b",
        r"\bcolombia\b", r"\bbogota\b", r"\bperu\b", r"\blima\b",
        r"\bvenezuela\b", r"\bcaracas\b", r"\bbolivia\b", r"\becuador\b",
        r"\buruguay\b", r"\bmontevideo\b", r"\bparaguay\b",
        r"\bmercosur\b", r"\blatin america\b",
    ],
    "Europe": [
        r"\beurope\b", r"\beuropean\b", r"\beu\b", r"\bbritain\b", r"\buk\b",
        r"\blondon\b", r"\bengland\b", r"\bfrance\b", r"\bparis\b",
        r"\bgermany\b", r"\bberlin\b", r"\bmunich\b", r"\bspain\b", r"\bmadrid\b",
        r"\bbarcelona\b", r"\bitaly\b", r"\brome\b", r"\bmilan\b",
        r"\bnetherlands\b", r"\bamsterdam\b", r"\bbelgium\b", r"\bbrussels\b",
        r"\bswitzerland\b", r"\bzurich\b", r"\bgeneva\b", r"\bportugal\b",
        r"\blisbon\b", r"\bgreece\b", r"\bathens\b", r"\baustria\b", r"\bvienna\b",
        r"\brussia\b", r"\bmoscow\b", r"\bkremlin\b", r"\bputin\b",
        r"\bukraine\b", r"\bkyiv\b", r"\bkiev\b", r"\bpoland\b", r"\bwarsaw\b",
        r"\bsweden\b", r"\bnorway\b", r"\bdenmark\b", r"\bfinland\b",
        r"\bhungary\b", r"\bczech\b", r"\bromania\b", r"\beuro\b", r"\bbrexit\b",
    ],
    "Africa": [
        r"\bafrica\b", r"\bafrican\b", r"\bnigeria\b", r"\blagos\b",
        r"\bkenya\b", r"\bnairobi\b", r"\bsouth africa\b", r"\bjohannesburg\b",
        r"\bcape town\b", r"\begypt\b", r"\bcairo\b", r"\bghana\b",
        r"\bethiopia\b", r"\bmorocco\b", r"\btanzania\b", r"\buganda\b",
    ],
    "Oceania": [
        r"\baustralia\b", r"\baustralian\b", r"\bsydney\b", r"\bmelbourne\b",
        r"\bcanberra\b", r"\bnew zealand\b", r"\bauckland\b", r"\bwellington\b",
        r"\bfiji\b",
    ],
}
_REGION_RX = {k: [re.compile(p, re.I) for p in v] for k, v in _REGION_TERMS.items()}

_LOCALE_REGION = {
    "IN": "India",         "US": "North America", "CA": "North America",
    "MX": "North America", "GB": "Europe",        "IE": "Europe",
    "DE": "Europe",        "FR": "Europe",        "IT": "Europe",
    "ES": "Europe",        "NL": "Europe",        "BE": "Europe",
    "CH": "Europe",        "PT": "Europe",        "GR": "Europe",
    "AT": "Europe",        "PL": "Europe",        "SE": "Europe",
    "NO": "Europe",        "FI": "Europe",        "UA": "Europe",
    "RU": "Europe",        "AU": "Oceania",       "NZ": "Oceania",
    "SG": "Asia",          "PH": "Asia",          "JP": "Asia",
    "CN": "Asia",          "KR": "Asia",          "TW": "Asia",
    "HK": "Asia",          "ID": "Asia",          "TH": "Asia",
    "VN": "Asia",          "MY": "Asia",          "PK": "Asia",
    "KZ": "Asia",          "UZ": "Asia",
    "BD": "Asia",          "LK": "Asia",          "NP": "Asia",
    "MM": "Asia",
    "ZA": "Africa",        "NG": "Africa",        "KE": "Africa",
    "GH": "Africa",        "UG": "Africa",        "TZ": "Africa",
    "ZW": "Africa",        "EG": "Africa",        "MA": "Africa",
    "BR": "South America", "AR": "South America", "CL": "South America",
    "CO": "South America", "PE": "South America", "UY": "South America",
    "VE": "South America",
    "AE": "Middle East",   "SA": "Middle East",   "QA": "Middle East",
    "KW": "Middle East",   "BH": "Middle East",   "IL": "Middle East",
    "CZ": "Europe",        "DK": "Europe",        "HU": "Europe",
    "RO": "Europe",        "TR": "Europe",
}

ALL_REGIONS = ["India", "Asia", "North America", "South America",
               "Europe", "Africa", "Oceania", "Middle East"]


def _classify_region(title, description, source, region_hint=None):
    blob = f"{title} {description}".lower()
    src  = (source or "").lower()
    if any(rx.search(blob) for rx in _INDIA_RX) or any(d in src for d in _INDIA_DOMAINS):
        return "India"
    for region, rxs in _REGION_RX.items():
        if any(rx.search(blob) for rx in rxs):
            return region
    return region_hint or "Unknown"


_SCRIPT_RANGES = [
    ("hi", 0x0900, 0x097F), ("bn", 0x0980, 0x09FF), ("ta", 0x0B80, 0x0BFF),
    ("te", 0x0C00, 0x0C7F), ("gu", 0x0A80, 0x0AFF), ("kn", 0x0C80, 0x0CFF),
    ("ml", 0x0D00, 0x0D7F), ("pa", 0x0A00, 0x0A7F), ("ar", 0x0600, 0x06FF),
    ("zh", 0x4E00, 0x9FFF), ("ja", 0x3040, 0x30FF), ("ko", 0xAC00, 0xD7AF),
    ("ru", 0x0400, 0x04FF), ("th", 0x0E00, 0x0E7F),
]


def _detect_language(text, feed_lang=None, locale_country=None):
    detected = None
    if text:
        counts = {}
        for ch in text:
            cp = ord(ch)
            for code, lo, hi in _SCRIPT_RANGES:
                if lo <= cp <= hi:
                    counts[code] = counts.get(code, 0) + 1
                    break
        if counts:
            detected = max(counts, key=counts.get)
    if detected is None and feed_lang:
        detected = str(feed_lang).split("-")[0].lower()
    if detected is None:
        detected = "en"
    if detected == "hi" and feed_lang:
        fl = str(feed_lang).split("-")[0].lower()
        if fl in ("hi", "mr"):
            detected = fl
    if detected == "ru":
        if feed_lang:
            fl = str(feed_lang).split("-")[0].lower()
            if fl in ("ru", "uk"):
                detected = fl
        if detected == "ru" and text and any(ch in text for ch in "іїєґІЇЄҐ"):
            detected = "uk"
    if detected == "en":
        cc = None
        if feed_lang and "-" in str(feed_lang):
            cc = str(feed_lang).split("-")[1].upper()
        elif locale_country:
            cc = locale_country.upper()
        if cc:
            return f"en-{cc}"
    return detected


def _get_json(url, params=None, headers=None):
    try:
        r = requests.get(url, params=params,
                         headers=headers or UA, timeout=HTTP_TIMEOUT)
        if r.status_code != 200:
            return None
        return r.json()
    except (requests.RequestException, ValueError):
        return None


# ── Google News provenance recovery ──────────────────────────────────────────
# Google News RSS hides the REAL publisher and the REAL article URL:
#   • entry.link      -> a news.google.com/rss/... redirect (NOT the publisher)
#   • entry.title     -> "Headline - Publisher"          (publisher appended)
#   • entry.source    -> {"title": "Publisher", ...}     (the real outlet name)
#   • entry.summary   -> HTML containing <a href="REAL_PUBLISHER_URL">
# These helpers recover the true source name + URL so the `source` column and the
# story link point at the real outlet (Reuters/The Verge/…), never "GoogleNews".

_GN_HOST = "news.google.com"
_HREF_RE = re.compile(r'href="(https?://[^"]+)"', re.I)
_FONT_RE = re.compile(r"<font[^>]*>([^<]+)</font>", re.I)


def _is_gnews_url(url: str) -> bool:
    return bool(url) and _GN_HOST in url


def _split_title_publisher(title: str):
    """Google News appends ' - Publisher' to every headline. Return
    (clean_title, publisher|None). Only splits on the LAST ' - ' and only when
    the trailing chunk is short enough to plausibly be an outlet name."""
    if not title:
        return title, None
    parts = title.rsplit(" - ", 1)
    if len(parts) == 2:
        head, pub = parts[0].strip(), parts[1].strip()
        if head and pub and len(pub) <= 50:
            return head, pub
    return title, None


def _decode_gnews_redirect(gn_url: str):
    """Try to recover the real URL from a news.google.com/rss/articles/<token>
    redirect WITHOUT a network request."""
    if not gn_url or "/articles/" not in gn_url:
        return None
    try:
        token = gn_url.split("/articles/")[1].split("?")[0]
        token += "=" * (-len(token) % 4)               # pad to a multiple of 4
        raw = base64.urlsafe_b64decode(token)
        text = raw.decode("latin-1", errors="ignore")
        m = re.search(r'https?://[^\x00-\x1f"\\<>]+', text)
        if not m:
            return None
        url = m.group(0)
        url = re.split(r'[\x00-\x1f]', url)[0]
        return url if not _is_gnews_url(url) else None
    except Exception:
        return None


def _gnews_decode_params(article_url: str, timeout: int):
    """Step 1 of the batchexecute decode: fetch the Google News article page and
    scrape the per-article signature + timestamp."""
    resp = requests.get(article_url, headers=UA, timeout=timeout)
    resp.raise_for_status()
    html = resp.text
    sig = re.search(r'data-n-a-sg="([^"]+)"', html)
    ts  = re.search(r'data-n-a-ts="([^"]+)"', html)
    aid = re.search(r'data-n-a-id="([^"]+)"', html)
    if not (sig and ts):
        return None
    token = article_url.split("/articles/")[-1].split("?")[0] if "/articles/" in article_url else None
    if aid:
        token = aid.group(1)
    if not token:
        return None
    return {"signature": sig.group(1), "timestamp": ts.group(1), "base64": token}


def _gnews_batchexecute(params: dict, timeout: int):
    """Step 2: POST the scraped params to Google's batchexecute endpoint."""
    payload = [
        "Fbv4je",
        f'["garturlreq",[["X","X",["X","X"],null,null,1,1,"US:en",null,1,null,null,null,null,null,0,1],'
        f'"X","X",1,[1,1,1],1,1,null,0,0,null,0],"{params["base64"]}",{params["timestamp"]},"{params["signature"]}"]',
    ]
    body = "f.req=" + up.quote(json.dumps([[payload]]))
    headers = {**UA, "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"}
    resp = requests.post(
        "https://news.google.com/_/DotsSplashUi/data/batchexecute",
        data=body, headers=headers, timeout=timeout,
    )
    resp.raise_for_status()
    for line in resp.text.split("\n"):
        line = line.strip()
        if line.startswith("[") and "garturlres" in line:
            arr = json.loads(line)
            inner = json.loads(arr[0][2])
            return inner[1]
    return None


def resolve_gnews_url(gn_url: str, timeout: int = 10):
    """Resolve a news.google.com redirect to the real publisher URL. LAZY only."""
    if not _is_gnews_url(gn_url):
        return gn_url
    decoded = _decode_gnews_redirect(gn_url)
    if decoded:
        return decoded
    try:
        from googlenewsdecoder import gnewsdecoder
        out = gnewsdecoder(gn_url, interval=1)
        if isinstance(out, dict) and out.get("status") and out.get("decoded_url"):
            real = out["decoded_url"]
            if real.startswith("http") and not _is_gnews_url(real):
                return real
    except Exception:
        pass
    try:
        params = _gnews_decode_params(gn_url, timeout)
        if params:
            real = _gnews_batchexecute(params, timeout)
            if real and real.startswith("http") and not _is_gnews_url(real):
                return real
    except (requests.RequestException, ValueError, KeyError, IndexError, json.JSONDecodeError):
        pass
    return gn_url


def _gnews_real_url(entry, raw_summary: str):
    """Recover the publisher's real article URL, network-free, in priority order."""
    if raw_summary:
        m = _HREF_RE.search(raw_summary)
        if m and not _is_gnews_url(m.group(1)):
            return m.group(1)
    for cand in (entry.get("id"), *(l.get("href") for l in entry.get("links", []) or [])):
        if cand and cand.startswith("http") and not _is_gnews_url(cand):
            return cand
    decoded = _decode_gnews_redirect(entry.get("link", ""))
    if decoded:
        return decoded
    return None


def _gnews_publisher(entry, raw_summary: str, title: str):
    """Recover the real outlet name."""
    src = entry.get("source")
    if isinstance(src, dict):
        name = (src.get("title") or "").strip()
        if name:
            return name
    _, pub = _split_title_publisher(title)
    if pub:
        return pub
    if raw_summary:
        m = _FONT_RE.search(raw_summary)
        if m and m.group(1).strip():
            return m.group(1).strip()
    return None


def _domain_to_name(url: str) -> str:
    """Last-resort source label: the registrable-ish domain of a real URL."""
    try:
        host = up.urlsplit(url).hostname or ""
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def _norm(entry, source, force_cat=None, region_hint=None,
          feed_lang=None, locale_country=None):
    link = entry.get("link", "")
    if not link:
        return None
    raw_summary = entry.get("summary", "") or ""
    desc  = re.sub(r"<[^>]+>", "", raw_summary).strip()
    title = _fix_mojibake(entry.get("title", "").strip())
    desc  = _fix_mojibake(desc)

    is_gnews = (isinstance(source, str)
                and (source.startswith(("GoogleNews/", "GNewsSearch/", "Reuters/"))))
    if is_gnews or _is_gnews_url(link):
        real_url = _gnews_real_url(entry, raw_summary)
        publisher = _gnews_publisher(entry, raw_summary, title)
        clean_title, _ = _split_title_publisher(title)
        if clean_title:
            title = clean_title
        if real_url:
            link = real_url
        source = publisher or _domain_to_name(real_url or "") or "Google News"
        if not desc or desc == title:
            desc = ""
    nlp_data = extract_nlp(title, desc, language=result.get("language","en"))
    result["key_topics"] = nlp_data["topics"]
    result["companies"] = nlp_data["companies"]
    return {
        "url":          link,
        "title":        title,
        "source":       source,
        "description":  desc,
        "published_at": entry.get("published", entry.get("updated")),
        "category":     _classify(title, desc, force_cat),
        "news_region":  _classify_region(title, desc, source, region_hint),
        "language":     _detect_language(f"{title} {desc}", feed_lang, locale_country),
    }


def _pack(url, title, description, source, published_at,
          force_cat=None, region_hint=None):
    if not url:
        return None
    title = _fix_mojibake((title or "").strip())
    desc  = _fix_mojibake(re.sub(r"<[^>]+>", "", description or "").strip())
    blob  = f"{title} {desc}"
    return {
        "url":          url,
        "title":        title,
        "source":       source,
        "description":  desc,
        "published_at": published_at,
        "category":     _classify(title, desc, force_cat),
        "news_region":  _classify_region(title, desc, source, region_hint),
        "language":     _detect_language(blob),
    }


# ═══════════════════════════════════════════════════════════════════════════════
# FETCHERS — PASS 1 : FAST
# ═══════════════════════════════════════════════════════════════════════════════

def _fetch_rss(url, source, force_cat=None, region_hint=None,
               locale_country=None, retries=2):
    """Fetch + parse one RSS/Atom feed with retry + 429 backoff."""
    is_gnews = _is_gnews_url(url)
    raw = None
    for attempt in range(retries + 1):
        if is_gnews:
            _GNEWS_LIMITER.acquire()
        try:
            resp = requests.get(url, headers=UA, timeout=20)
            if resp.status_code == 429:
                if attempt < retries:
                    time.sleep(0.8 + attempt * 0.8)
                    continue
                return []
            raw = resp.content
            break
        except requests.RequestException:
            if attempt < retries:
                time.sleep(0.3 + attempt * 0.5)
                continue
            return []
    if raw is None:
        return []
    feed      = feedparser.parse(raw)
    feed_lang = feed.feed.get("language") if hasattr(feed, "feed") else None
    return [n for e in feed.entries
            for n in [_norm(e, source, force_cat, region_hint, feed_lang, locale_country)]
            if n]


def _fetch_gdelt(query, timespan="1d", maxrecords=250):
    """Original single-call GDELT fetch (timespan-based). Kept for compatibility;
    paced through the shared GDELT limiter."""
    maxrecords = min(maxrecords, 250)
    _GDELT_LIMITER.acquire()
    q = up.urlencode({"query": query, "mode": "artlist", "maxrecords": maxrecords,
                      "format": "json", "timespan": timespan, "sort": "datedesc"})
    try:
        j = requests.get(f"https://api.gdeltproject.org/api/v2/doc/doc?{q}",
                         headers=UA, timeout=30).json()
    except (requests.RequestException, ValueError):
        return []
    return _gdelt_rows(j)


def _gdelt_rows(j):
    """Shared GDELT JSON -> normalized rows."""
    out = []
    for a in (j or {}).get("articles", []):
        title  = _fix_mojibake(a.get("title", ""))
        domain = a.get("domain", "")
        out.append({
            "url":          a.get("url", ""),
            "title":        title,
            "source":       domain,
            "description":  "",
            "published_at": a.get("seendate"),
            "category":     _classify(title, ""),
            "news_region":  _classify_region(title, "", domain),
            "language":     _detect_language(title),
        })
    return [x for x in out if x["url"]]


# ── EXTENSION: GDELT time-sliced pagination (the real 250-cap workaround) ─────
# GDELT hard-caps at 250 records PER CALL. To pull more recent articles we slice
# the lookback window into many sub-windows via startdatetime/enddatetime bounds;
# each slice returns up to 250 DIFFERENT articles for that interval. Slices are
# fine-grained near 'now' (where fresh news concentrates) and coarser further
# back. This turns each (country,category) pair from a 250 ceiling into roughly
# len(windows)*250. Tune slice granularity via GDELT_SLICE_HOURS / GDELT_FINE_HOURS.
def _fmt_gdelt_dt(dt):
    return dt.strftime("%Y%m%d%H%M%S")


def _gdelt_time_windows(hours_back=24, fine_hours=6, coarse_step=3):
    """Carve the lookback into (start_dt, end_dt) UTC slices.
    First `fine_hours` hours are 1-hour slices; the rest are `coarse_step`-hour."""
    now = datetime.now(timezone.utc)
    windows = []
    fine_hours = max(0, min(fine_hours, hours_back))
    for h in range(0, fine_hours):
        windows.append((now - timedelta(hours=h + 1), now - timedelta(hours=h)))
    h = fine_hours
    while h < hours_back:
        end   = now - timedelta(hours=h)
        start = now - timedelta(hours=min(h + coarse_step, hours_back))
        windows.append((start, end))
        h += coarse_step
    return windows


def _gdelt_slice_cfg():
    """Read slice config from env (overnight defaults favor more slices)."""
    def _ival(name, default):
        try:
            return int(_os_rl.getenv(name, str(default)))
        except ValueError:
            return default
    return (_ival("GDELT_HOURS_BACK", 24),
            _ival("GDELT_FINE_HOURS", 6),
            _ival("GDELT_COARSE_STEP", 3))


def _fetch_gdelt_sliced(query, hours_back=None, fine_hours=None, coarse_step=None,
                        force_cat=None):
    """Time-sliced GDELT fetch: issue the query across many windows and merge.
    De-dups by URL within the call so overlapping slice boundaries don't double
    up. Returns up to ~len(windows)*250 rows."""
    hb, fh, cs = _gdelt_slice_cfg()
    hours_back = hours_back if hours_back is not None else hb
    fine_hours = fine_hours if fine_hours is not None else fh
    coarse_step = coarse_step if coarse_step is not None else cs
    windows = _gdelt_time_windows(hours_back, fine_hours, coarse_step)
    seen = set()
    merged = []
    for start_dt, end_dt in windows:
        _GDELT_LIMITER.acquire()
        q = up.urlencode({
            "query": query, "mode": "artlist", "maxrecords": 250,
            "format": "json", "sort": "datedesc",
            "startdatetime": _fmt_gdelt_dt(start_dt),
            "enddatetime":   _fmt_gdelt_dt(end_dt),
        })
        try:
            j = requests.get(f"https://api.gdeltproject.org/api/v2/doc/doc?{q}",
                             headers=UA, timeout=30).json()
        except (requests.RequestException, ValueError):
            continue
        for row in _gdelt_rows(j):
            u = row["url"]
            if u in seen:
                continue
            seen.add(u)
            if force_cat:
                row["category"] = force_cat
            merged.append(row)
    return merged


def _fetch_wikipedia_news():
    today = datetime.now(timezone.utc)
    j = _get_json(
        f"https://api.wikimedia.org/feed/v1/wikipedia/en/featured/{today.strftime('%Y/%m/%d')}",
        headers={**UA, "Accept": "application/json"})
    if not j:
        return []
    out = []
    for n in (j.get("news") or []):
        story    = re.sub(r"<[^>]+>", "", n.get("story", "")).strip()
        links    = n.get("links") or []
        link_url = ""
        if links and isinstance(links[0], dict):
            link_url = (links[0].get("content_urls", {})
                        .get("desktop", {}).get("page", "")
                        or links[0].get("titles", {}).get("canonical", ""))
        row = _pack(link_url or "https://en.wikipedia.org/wiki/Portal:Current_events",
                    story[:160] or "Wikipedia current event", story,
                    "Wikipedia", today.isoformat(), force_cat="world")
        if row:
            out.append(row)
    return out


def _fetch_eu_un_rss():
    feeds = [
        ("EU Commission Press", "https://ec.europa.eu/commission/presscorner/api/rss?language=en", "politics", "Europe"),
        ("UNHCR News",          "https://www.unhcr.org/rss/news.xml",                              "world",    None),
        ("UN News Global",      "https://news.un.org/feed/subscribe/en/news/all/rss.xml",           "world",    None),
    ]
    out = []
    for name, url, cat, hint in feeds:
        out.extend(_fetch_rss(url, name, cat, hint))
    return out


# ═══════════════════════════════════════════════════════════════════════════════
# FETCHERS — PASS 2 : POLITE (scholarly / gov JSON APIs)
# ═══════════════════════════════════════════════════════════════════════════════

_ENTREZ       = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
_PUBMED_TERMS = ["cancer", "vaccine", "clinical trial", "public health",
                 "infectious disease", "mental health", "cardiology",
                 "diabetes", "alzheimer", "genomics",
                 # EXTENSION: more recency-rich biomedical terms
                 "covid", "influenza", "obesity", "hypertension", "stroke",
                 "immunotherapy", "antibiotic resistance", "neuroscience",
                 "stem cells", "gene therapy", "epidemiology", "nutrition"]


def _fetch_pubmed(term, retmax=40):
    key         = getattr(config, "NCBI_API_KEY", "") or ""
    base_params = {"db": "pubmed", "retmode": "json"}
    if key:
        base_params["api_key"] = key
    search = _get_json(f"{_ENTREZ}/esearch.fcgi",
                       params={**base_params, "term": term, "retmax": retmax, "sort": "date"})
    if not search:
        return []
    ids = (search.get("esearchresult", {}) or {}).get("idlist", []) or []
    if not ids:
        return []
    summ = _get_json(f"{_ENTREZ}/esummary.fcgi",
                     params={**base_params, "id": ",".join(ids)})
    if not summ:
        return []
    result = summ.get("result", {}) or {}
    out = []
    for pmid in result.get("uids", []):
        item    = result.get(pmid, {}) or {}
        title   = item.get("title", "")
        if not title:
            continue
        journal = item.get("fulljournalname") or item.get("source") or "PubMed"
        row     = _pack(f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                        title, "", f"PubMed/{journal}",
                        item.get("pubdate") or item.get("epubdate") or "",
                        force_cat="health")
        if row:
            out.append(row)
    return out


_ARXIV      = "http://export.arxiv.org/api/query"
_ARXIV_CATS = ["cs.AI", "cs.LG", "cs.CL", "cs.CR", "cs.CV",
               "astro-ph", "physics.gen-ph", "q-bio", "stat.ML", "eess.SY",
               # EXTENSION: more arXiv categories for breadth
               "cs.RO", "cs.NE", "cs.DC", "cs.SE", "math.OC",
               "cond-mat", "hep-ph", "quant-ph", "physics.app-ph",
               "econ.GN", "q-fin.GN", "eess.IV"]


def _fetch_arxiv(cat, max_results=40):
    q = up.urlencode({"search_query": f"cat:{cat}", "max_results": max_results,
                      "sortBy": "submittedDate", "sortOrder": "descending"})
    try:
        raw = requests.get(f"{_ARXIV}?{q}", headers=UA, timeout=HTTP_TIMEOUT).content
    except requests.RequestException:
        return []
    feed = feedparser.parse(raw)
    return [r for e in feed.entries
            for r in [_pack(e.get("link",""), e.get("title",""), e.get("summary",""),
                            "arXiv", e.get("published", e.get("updated")),
                            force_cat="science")]
            if r]


def _fetch_nasa_apod():
    key   = getattr(config, "NASA_API_KEY", "") or "DEMO_KEY"
    items = _get_json("https://api.nasa.gov/planetary/apod",
                      params={"api_key": key, "count": 5})
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list):
        return []
    return [r for item in items if isinstance(item, dict)
            for r in [_pack(item.get("hdurl") or item.get("url") or "https://apod.nasa.gov/apod/",
                            item.get("title",""), item.get("explanation",""),
                            "NASA/APOD", item.get("date",""), force_cat="science")]
            if r]


def _fetch_federal_register(per_page=50):
    j = _get_json("https://www.federalregister.gov/api/v1/documents.json",
                  params={"per_page": per_page, "order": "newest"})
    if not j:
        return []
    out = []
    for d in j.get("results", []) or []:
        agencies = d.get("agencies") or []
        agency   = (agencies[0].get("name")
                    if agencies and isinstance(agencies[0], dict)
                    else "Federal Register")
        row = _pack(d.get("html_url") or d.get("pdf_url") or "",
                    d.get("title",""), d.get("abstract","") or "",
                    f"FederalRegister/{agency}", d.get("publication_date",""),
                    force_cat="politics", region_hint="North America")
        if row:
            out.append(row)
    return out


def _fetch_congress(limit=40):
    key = getattr(config, "CONGRESS_API_KEY", "") or ""
    if not key:
        return []
    j = _get_json("https://api.congress.gov/v3/bill",
                  params={"api_key": key, "limit": limit,
                          "sort": "updateDate+desc", "format": "json"})
    if not j:
        return []
    out = []
    for b in j.get("bills", []) or []:
        title = b.get("title") or f"{b.get('type','')} {b.get('number','')}".strip()
        pub   = b.get("updateDate") or (b.get("latestAction") or {}).get("actionDate","")
        row   = _pack(b.get("url","") or "https://www.congress.gov/",
                      title, "", "Congress.gov", pub,
                      force_cat="politics", region_hint="North America")
        if row:
            out.append(row)
    return out


_OPENALEX_CONCEPTS = ["artificial intelligence", "climate change", "cancer",
                      "renewable energy", "quantum",
                      # EXTENSION
                      "machine learning", "vaccine", "semiconductor",
                      "genomics", "neuroscience", "battery", "robotics"]


def _fetch_openalex(concept, per_page=40):
    mailto = getattr(config, "OPENALEX_MAILTO", "") or ""
    j = _get_json("https://api.openalex.org/works",
                  params={"search": concept, "sort": "publication_date:desc",
                          "per-page": per_page, "mailto": mailto})
    if not j:
        return []
    out = []
    for w in j.get("results", []) or []:
        title = w.get("title") or w.get("display_name") or ""
        if not title:
            continue
        venue = ((w.get("primary_location") or {})
                 .get("source") or {}).get("display_name","") or "work"
        row = _pack(w.get("doi") or w.get("id") or "",
                    title, "", f"OpenAlex/{venue}",
                    w.get("publication_date",""), force_cat="science")
        if row:
            out.append(row)
    return out


_S2_QUERIES = ["machine learning", "genomics", "astrophysics", "vaccine", "neuroscience",
               # EXTENSION
               "artificial intelligence", "climate", "robotics", "cryptography",
               "quantum computing", "cancer", "renewable energy"]


def _fetch_semantic_scholar(query, limit=40):
    j = _get_json("https://api.semanticscholar.org/graph/v1/paper/search",
                  params={"query": query, "limit": limit,
                          "fields": "title,abstract,year,venue,url,publicationDate"})
    if not j:
        return []
    out = []
    for p in j.get("data", []) or []:
        title = p.get("title","")
        if not title:
            continue
        pub   = p.get("publicationDate") or (str(p["year"]) if p.get("year") else "")
        venue = p.get("venue") or "Semantic Scholar"
        row   = _pack(p.get("url","") or "", title, p.get("abstract","") or "",
                      f"SemanticScholar/{venue}", pub, force_cat="science")
        if row:
            out.append(row)
    return out


def _fetch_crossref(rows=50):
    j = _get_json("https://api.crossref.org/works",
                  params={"sort": "published", "order": "desc",
                          "rows": rows, "filter": "type:journal-article"})
    if not j:
        return []
    out = []
    for it in (j.get("message", {}) or {}).get("items", []) or []:
        titles = it.get("title") or []
        title  = titles[0] if titles else ""
        if not title:
            continue
        container = it.get("container-title") or []
        venue     = container[0] if container else "CrossRef"
        parts     = ((it.get("published") or {}).get("date-parts") or [[None]])[0]
        pub = "-".join(str(p) for p in parts if p) if parts and parts[0] else ""
        row = _pack(it.get("URL","") or "", title, "",
                    f"CrossRef/{venue}", pub, force_cat="science")
        if row:
            out.append(row)
    return out


# ═══════════════════════════════════════════════════════════════════════════════
# RSS CATALOGS
# ═══════════════════════════════════════════════════════════════════════════════
# NOTE: The base _RSS_FEEDS list and supplementals V8/V9 are IDENTICAL to your
# original file (kept verbatim). The new freshness/breadth packs V10/V11/V12 are
# appended after them and merged via the same URL-dedup loop at the bottom.

# (name, url, forced_category_or_None)
_RSS_FEEDS = [
    ("BBC World",           "https://feeds.bbci.co.uk/news/world/rss.xml",                  None),
    ("Al Jazeera",          "https://www.aljazeera.com/xml/rss/all.xml",                    None),
    ("NPR World",           "https://feeds.npr.org/1004/rss.xml",                           None),
    ("Sky News",            "https://feeds.skynews.com/feeds/rss/world.xml",                None),
    ("Sky News Home",       "https://feeds.skynews.com/feeds/rss/home.xml",                 None),
    ("Guardian World",      "https://www.theguardian.com/world/rss",                        None),
    ("NYT World",           "https://rss.nytimes.com/services/xml/rss/nyt/World.xml",       None),
    ("NYT Home",            "https://rss.nytimes.com/services/xml/rss/nyt/HomePage.xml",    None),
    ("CNN World",           "http://rss.cnn.com/rss/cnn_world.rss",                         "world"),
    ("DW World",            "https://rss.dw.com/rdf/rss-en-world",                          "world"),
    ("France24",            "https://www.france24.com/en/rss",                              "world"),
    ("ABC AU",              "https://www.abc.net.au/news/feed/51120/rss.xml",               None),
    ("USA Today",           "https://rssfeeds.usatoday.com/usatoday-newstopstories",        None),
    ("USA Today World",     "https://rssfeeds.usatoday.com/usatodaycomworld-topstories",    None),
    ("Reuters Top",         "https://feeds.reuters.com/reuters/topNews",                    None),
    ("Reuters World",       "https://feeds.reuters.com/Reuters/worldNews",                  None),
    ("Reuters Business",    "https://feeds.reuters.com/reuters/businessNews",               "business"),
    ("Reuters Technology",  "https://feeds.reuters.com/reuters/technologyNews",             "technology"),
    ("Reuters Science",     "https://feeds.reuters.com/reuters/scienceNews",                "science"),
    ("Reuters Sports",      "https://feeds.reuters.com/reuters/sportsNews",                 "sports"),
    ("Times of India",      "https://timesofindia.indiatimes.com/rssfeedstopstories.cms",   None),
    ("ToI India",           "https://timesofindia.indiatimes.com/rssfeeds/-2128936835.cms", None),
    ("ToI World",           "https://timesofindia.indiatimes.com/rssfeeds/296589292.cms",   None),
    ("Hindustan Times",     "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml", None),
    ("HT World",            "https://www.hindustantimes.com/feeds/rss/world-news/rssfeed.xml", None),
    ("NDTV",                "https://feeds.feedburner.com/ndtvnews-top-stories",            None),
    ("The Hindu",           "https://www.thehindu.com/feeder/default.rss",                  None),
    ("Indian Express",      "https://indianexpress.com/feed/",                              None),
    ("NDTV Business",       "https://feeds.feedburner.com/NdtvNews-BusinessNews",           "business"),
    ("Moneycontrol",        "https://www.moneycontrol.com/rss/latestnews.xml",              "business"),
    ("Moneycontrol Business","https://www.moneycontrol.com/rss/business.xml",               "business"),
    ("Moneycontrol Markets", "https://www.moneycontrol.com/rss/marketreports.xml",          "business"),
    ("Economic Times",      "https://economictimes.indiatimes.com/rssfeedstopstories.cms",  "business"),
    ("Livemint",            "https://www.livemint.com/rss/news",                            "business"),
    ("Business Standard",   "https://www.business-standard.com/rss/home_page_top_stories.rss", "business"),
    ("Inc42",               "https://inc42.com/feed/",                                      "business"),
    ("YourStory",           "https://yourstory.com/feed",                                   "business"),
    ("ToI Tech",            "https://timesofindia.indiatimes.com/rssfeeds/66949542.cms",    "technology"),
    ("Gadgets360",          "https://www.gadgets360.com/rss/news",                          "technology"),
    ("Firstpost",           "https://www.firstpost.com/rss",                                None),
    ("News18",              "https://www.news18.com/commonfeeds/v1/eng/rss/home.xml",       None),
    ("Dawn",                "https://www.dawn.com/feeds/home",                              None),
    ("The News International","https://www.thenews.com.pk/rss/1/10",                       None),
    ("Express Tribune",     "https://tribune.com.pk/feed",                                  None),
    ("Pakistan Today",      "https://www.pakistantoday.com.pk/feed/",                       None),
    ("Business Recorder",   "https://www.brecorder.com/feeds/latest-news",                  None),
    ("Profit Pakistan",     "https://profit.pakistantoday.com.pk/feed/",                    "business"),
    ("Gulf News",           "https://gulfnews.com/rss",                                     None),
    ("Khaleej Times",       "https://www.khaleejtimes.com/rss",                             None),
    ("The National",        "https://www.thenationalnews.com/rss",                          None),
    ("Arab News",           "https://www.arabnews.com/rss.xml",                             None),
    ("Gulf Business",       "https://gulfbusiness.com/feed/",                               "business"),
    ("Arabian Business",    "https://www.arabianbusiness.com/feed",                         "business"),
    ("Middle East Eye",     "https://www.middleeasteye.net/rss",                            None),
    ("Times of Israel",     "https://www.timesofisrael.com/feed/",                          None),
    ("Jerusalem Post",      "https://www.jpost.com/rss/rssfeedsheadlines.aspx",             None),
    ("Asharq Al-Awsat",     "https://english.aawsat.com/home/rss.xml",                      None),
    ("South China Morning Post","https://www.scmp.com/rss/91/feed",                         None),
    ("SCMP China",          "https://www.scmp.com/rss/4/feed",                              None),
    ("Channel NewsAsia",    "https://www.channelnewsasia.com/api/v1/rss-outbound-feed?_format=xml", None),
    ("Straits Times",       "https://www.straitstimes.com/news/world/rss.xml",              None),
    ("Straits Times Asia",  "https://www.straitstimes.com/news/asia/rss.xml",               None),
    ("The Jakarta Post",    "https://www.thejakartapost.com/rss",                           None),
    ("Bangkok Post",        "https://www.bangkokpost.com/rss/data/topstories.xml",          None),
    ("The Star Malaysia",   "https://www.thestar.com.my/rss/News",                          None),
    ("Nikkei Asia",         "https://asia.nikkei.com/rss/feed/nar",                        None),
    ("Japan Times",         "https://www.japantimes.co.jp/feed/",                           None),
    ("Korea Herald",        "http://www.koreaherald.com/rss/020000000000.xml",              None),
    ("Korea Times",         "https://www.koreatimes.co.kr/www/rss/world.xml",               None),
    ("VnExpress International","https://e.vnexpress.net/rss/news.rss",                      None),
    ("Inquirer Philippines","https://www.inquirer.net/fullfeed",                            None),
    ("Taipei Times",        "https://www.taipeitimes.com/xml/index.rss",                    None),
    ("Yonhap",              "https://en.yna.co.kr/RSS/news.xml",                            None),
    ("MercoPress",          "https://en.mercopress.com/rss/",                               None),
    ("Buenos Aires Times",  "https://www.batimes.com.ar/feed",                              None),
    ("The Rio Times",       "https://www.riotimesonline.com/feed/",                         None),
    ("Euronews",            "https://www.euronews.com/rss",                                 None),
    ("Politico Europe",     "https://www.politico.eu/feed/",                                "politics"),
    ("Kyiv Independent",    "https://kyivindependent.com/feed/",                            None),
    ("The Local Europe",    "https://www.thelocal.com/feeds/rss.php",                       None),
    ("Swissinfo",           "https://www.swissinfo.ch/eng/rss",                             None),
    ("Der Spiegel Intl",    "https://www.spiegel.de/international/index.rss",               None),
    ("ANSA Italy",          "https://www.ansa.it/sito/ansait_rss.xml",                      None),
    ("The Moscow Times",    "https://www.themoscowtimes.com/rss/news",                      None),
    ("Meduza EN",           "https://meduza.io/rss2/en",                                    None),
    ("TASS",                "https://tass.com/rss/v2.xml",                                  None),
    ("Eurasianet",          "https://eurasianet.org/rss.xml",                              None),
    ("Astana Times",        "https://astanatimes.com/feed/",                                None),
    ("TechCrunch",          "https://techcrunch.com/feed/",                                 "technology"),
    ("The Verge",           "https://www.theverge.com/rss/index.xml",                       "technology"),
    ("Ars Technica",        "https://feeds.arstechnica.com/arstechnica/index/",             "technology"),
    ("Wired",               "https://www.wired.com/feed/rss",                               "technology"),
    ("Engadget",            "https://www.engadget.com/rss.xml",                             "technology"),
    ("VentureBeat",         "https://venturebeat.com/feed/",                                "technology"),
    ("ZDNet",               "https://www.zdnet.com/news/rss.xml",                           "technology"),
    ("InfoWorld",           "https://www.infoworld.com/index.rss",                          "technology"),
    ("MIT Tech Review",     "https://www.technologyreview.com/feed/",                       "technology"),
    ("AnandTech",           "https://www.anandtech.com/rss/",                               "technology"),
    ("Tom's Hardware",      "https://www.tomshardware.com/feeds/all",                       "technology"),
    ("SemiEngineering",     "https://semiengineering.com/feed/",                            "technology"),
    ("EE Times",            "https://www.eetimes.com/feed/",                                "technology"),
    ("ServeTheHome",        "https://www.servethehome.com/feed/",                           "technology"),
    ("Tech.eu",             "https://tech.eu/feed/",                                        "technology"),
    ("Sifted",              "https://sifted.eu/feed",                                       "technology"),
    ("EU Startups",         "https://www.eu-startups.com/feed/",                            "technology"),
    ("OpenAI Blog",         "https://openai.com/blog/rss.xml",                              "technology"),
    ("Anthropic Blog",      "https://www.anthropic.com/news/rss.xml",                       "technology"),
    ("Google AI Blog",      "https://blog.google/technology/ai/rss/",                       "technology"),
    ("DeepMind Blog",       "https://deepmind.google/blog/rss.xml",                         "technology"),
    ("HuggingFace Blog",    "https://huggingface.co/blog/feed.xml",                         "technology"),
    ("Towards Data Science","https://towardsdatascience.com/feed",                          "technology"),
    ("NVIDIA Blog",         "https://blogs.nvidia.com/feed/",                               "technology"),
    ("AWS Blog",            "https://aws.amazon.com/blogs/aws/feed/",                       "technology"),
    ("AWS ML Blog",         "https://aws.amazon.com/blogs/machine-learning/feed/",          "technology"),
    ("Google Cloud Blog",   "https://cloud.google.com/blog/rss/",                           "technology"),
    ("Azure Blog",          "https://azure.microsoft.com/en-us/blog/feed/",                 "technology"),
    ("Cloudflare Blog",     "https://blog.cloudflare.com/rss/",                             "technology"),
    ("Databricks Blog",     "https://www.databricks.com/blog/feed",                         "technology"),
    ("Snowflake Blog",      "https://www.snowflake.com/blog/feed/",                         "technology"),
    ("Netflix Tech Blog",   "https://netflixtechblog.com/feed",                             "technology"),
    ("Uber Engineering",    "https://www.uber.com/blog/engineering/rss/",                   "technology"),
    ("Spotify Engineering", "https://engineering.atspotify.com/feed/",                      "technology"),
    ("Dropbox Tech",        "https://dropbox.tech/feed",                                    "technology"),
    ("LinkedIn Engineering","https://engineering.linkedin.com/blog.rss",                    "technology"),
    ("Meta Newsroom",       "https://about.fb.com/feed/",                                   "technology"),
    ("Google Blog",         "https://blog.google/rss/",                                     "technology"),
    ("Microsoft Blog",      "https://blogs.microsoft.com/feed/",                            "technology"),
    ("IBM Blog",            "https://www.ibm.com/blog/feed/",                               "technology"),
    ("Cisco Blog",          "https://blogs.cisco.com/feed",                                 "technology"),
    ("CNBC Business",       "https://www.cnbc.com/id/10001147/device/rss/rss.html",         "business"),
    ("CNBC Markets",        "https://www.cnbc.com/id/20910258/device/rss/rss.html",         "business"),
    ("Forbes Business",     "https://www.forbes.com/business/feed/",                        "business"),
    ("MarketWatch",         "https://feeds.content.dowjones.io/public/rss/mw_topstories",   "business"),
    ("Investing.com",       "https://www.investing.com/rss/news.rss",                       "business"),
    ("SeekingAlpha",        "https://seekingalpha.com/feed.xml",                            "business"),
    ("Yahoo Finance",       "https://finance.yahoo.com/news/rssindex",                      "business"),
    ("Benzinga",            "https://www.benzinga.com/feed",                                "business"),
    ("TheStreet",           "https://www.thestreet.com/.rss/full/",                         "business"),
    ("InvestorPlace",       "https://investorplace.com/feed/",                              "business"),
    ("ForexLive",           "https://www.forexlive.com/feed/",                              "business"),
    ("Zacks",               "https://www.zacks.com/stock/news/rss.php",                     "business"),
    ("Crunchbase News",     "https://news.crunchbase.com/feed/",                            "business"),
    ("Y Combinator",        "https://www.ycombinator.com/blog/feed",                        "business"),
    ("a16z",                "https://a16z.com/feed/",                                       "business"),
    ("Sequoia Capital",     "https://www.sequoiacap.com/feed/",                             "business"),
    ("Bessemer VP",         "https://www.bvp.com/feed",                                     "business"),
    ("CoinDesk",            "https://www.coindesk.com/arc/outboundfeeds/rss/",              "business"),
    ("CoinTelegraph",       "https://cointelegraph.com/rss",                                "business"),
    ("Decrypt",             "https://decrypt.co/feed",                                      "business"),
    ("CryptoSlate",         "https://cryptoslate.com/feed/",                                "business"),
    ("Bitcoin Magazine",    "https://bitcoinmagazine.com/.rss/full/",                       "business"),
    ("ScienceDaily",        "https://www.sciencedaily.com/rss/all.xml",                     "science"),
    ("Phys.org",            "https://phys.org/rss-feed/",                                   "science"),
    ("Nature News",         "https://www.nature.com/nature.rss",                            "science"),
    ("Live Science",        "https://www.livescience.com/feeds/all",                        "science"),
    ("Space.com",           "https://www.space.com/feeds/all",                              "science"),
    ("NASA Breaking News",  "https://www.nasa.gov/rss/dyn/breaking_news.rss",               "science"),
    ("NASA Image of Day",   "https://www.nasa.gov/rss/dyn/image_of_the_day.rss",            "science"),
    ("ESA News",            "https://www.esa.int/rssfeed/Our_Activities/Space_Science",     "science"),
    ("Universe Today",      "https://www.universetoday.com/feed/",                          "science"),
    ("EarthSky",            "https://earthsky.org/feed/",                                   "science"),
    ("Medical Xpress",      "https://medicalxpress.com/rss-feed/",                          "science"),
    ("ScienceDaily Tech",   "https://www.sciencedaily.com/rss/computers_math.xml",          "science"),
    ("Internet Archive",    "https://archive.org/services/collection-rss.php?collection=news", "world"),
    ("WebMD",               "https://rssfeeds.webmd.com/rss/rss.aspx?RSSSource=RSS_PUBLIC", "health"),
    ("Medical News Today",  "https://www.medicalnewstoday.com/rss",                         "health"),
    ("STAT News",           "https://www.statnews.com/feed/",                               "health"),
    ("ESPN Top",            "https://www.espn.com/espn/rss/news",                           "sports"),
    ("Sky Sports",          "https://www.skysports.com/rss/12040",                          "sports"),
    ("BBC Sport",           "https://feeds.bbci.co.uk/sport/rss.xml",                       "sports"),
    ("ESPNCricinfo",        "https://www.espncricinfo.com/rss/content/story/feeds/0.xml",   "sports"),
    ("Goal.com",            "https://www.goal.com/feeds/en/news",                           "sports"),
    ("Variety",             "https://variety.com/feed/",                                    "entertainment"),
    ("Hollywood Reporter",  "https://www.hollywoodreporter.com/feed/",                      "entertainment"),
    ("Rolling Stone",       "https://www.rollingstone.com/feed/",                           "entertainment"),
    ("Pitchfork",           "https://pitchfork.com/feed/feed-news/rss",                     "entertainment"),
    ("Bollywood Hungama",   "https://www.bollywoodhungama.com/rss/news.xml",                "entertainment"),
    ("Deadline Hollywood",  "https://deadline.com/feed/",                                   "entertainment"),
    ("Guardian Environment","https://www.theguardian.com/environment/rss",                  "environment"),
    ("Mongabay",            "https://news.mongabay.com/feed/",                              "environment"),
    ("Inside Climate News", "https://insideclimatenews.org/feed/",                          "environment"),
    ("Carbon Brief",        "https://www.carbonbrief.org/feed/",                            "environment"),
    ("CleanTechnica",       "https://cleantechnica.com/feed/",                              "environment"),
    ("Food52",              "https://food52.com/blog.rss",                                  "food"),
    ("Eater",               "https://www.eater.com/rss/index.xml",                          "food"),
    ("Bon Appétit",         "https://www.bonappetit.com/feed/rss",                          "food"),
    ("EU Commission Press", "https://ec.europa.eu/commission/presscorner/api/rss?language=en", "politics"),
    ("UNHCR News",          "https://www.unhcr.org/rss/news.xml",                           "world"),
    ("UN News Global",      "https://news.un.org/feed/subscribe/en/news/all/rss.xml",       "world"),
    ("CBS News",            "https://www.cbsnews.com/latest/rss/main",                      None),
    ("NBC News",            "https://feeds.nbcnews.com/nbcnews/public/news",                None),
    ("ABC News US",         "https://abcnews.go.com/abcnews/topstories",                    None),
    ("LA Times",            "https://www.latimes.com/local/rss2.0.xml",                     None),
    ("The Hill",            "https://thehill.com/news/feed/",                               "politics"),
    ("Politico",            "https://www.politico.com/rss/politicopicks.xml",               "politics"),
    ("Axios",               "https://api.axios.com/feed/",                                  None),
    ("NPR Politics",        "https://feeds.npr.org/1014/rss.xml",                           "politics"),
    ("The Atlantic",        "https://www.theatlantic.com/feed/all/",                        None),
    ("Vox",                 "https://www.vox.com/rss/index.xml",                            None),
    ("PBS NewsHour",        "https://www.pbs.org/newshour/feeds/rss/headlines",             None),
    ("Christian Sci Monitor","https://rss.csmonitor.com/feeds/all",                         None),
    ("ProPublica",          "https://www.propublica.org/feeds/propublica/main",             "politics"),
    ("The Conversation US", "https://theconversation.com/us/articles.atom",                 None),
    ("BBC UK",              "https://feeds.bbci.co.uk/news/uk/rss.xml",                     None),
    ("BBC Business",        "https://feeds.bbci.co.uk/news/business/rss.xml",               "business"),
    ("BBC Technology",      "https://feeds.bbci.co.uk/news/technology/rss.xml",             "technology"),
    ("BBC Science",         "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml","science"),
    ("BBC Politics",        "https://feeds.bbci.co.uk/news/politics/rss.xml",               "politics"),
    ("Guardian UK",         "https://www.theguardian.com/uk-news/rss",                      None),
    ("Guardian Business",   "https://www.theguardian.com/uk/business/rss",                  "business"),
    ("Guardian Tech",       "https://www.theguardian.com/uk/technology/rss",                "technology"),
    ("Guardian Science",    "https://www.theguardian.com/science/rss",                      "science"),
    ("Guardian Politics",   "https://www.theguardian.com/politics/rss",                     "politics"),
    ("Guardian Sport",      "https://www.theguardian.com/uk/sport/rss",                     "sports"),
    ("Telegraph",           "https://www.telegraph.co.uk/rss.xml",                          None),
    ("The Independent",     "https://www.independent.co.uk/news/uk/rss",                    None),
    ("Independent World",   "https://www.independent.co.uk/news/world/rss",                 None),
    ("Evening Standard",    "https://www.standard.co.uk/rss.xml",                           None),
    ("Metro UK",            "https://metro.co.uk/feed/",                                    None),
    ("Mirror",              "https://www.mirror.co.uk/news/?service=rss",                   None),
    ("FT World",            "https://www.ft.com/world?format=rss",                          None),
    ("Economist",           "https://www.economist.com/latest/rss.xml",                     None),
    ("Sky News Business",   "https://feeds.skynews.com/feeds/rss/business.xml",             "business"),
    ("Sky News Tech",       "https://feeds.skynews.com/feeds/rss/technology.xml",           "technology"),
    ("Sky News Politics",   "https://feeds.skynews.com/feeds/rss/politics.xml",             "politics"),
    ("City AM",             "https://www.cityam.com/feed/",                                 "business"),
    ("This is Money",       "https://www.thisismoney.co.uk/money/index.rss",                "business"),
    ("The Register",        "https://www.theregister.com/headlines.atom",                   "technology"),
    ("Computing UK",        "https://www.computing.co.uk/feed",                             "technology"),
    ("ABC AU Business",     "https://www.abc.net.au/news/feed/51892/rss.xml",               "business"),
    ("ABC AU Science",      "https://www.abc.net.au/science/news/topic/enviro/enviro.xml",  "science"),
    ("ABC AU Politics",     "https://www.abc.net.au/news/feed/51120/rss.xml",               "politics"),
    ("Sydney Morning Herald","https://www.smh.com.au/rss/feed.xml",                         None),
    ("SMH Business",        "https://www.smh.com.au/rss/business.xml",                      "business"),
    ("SMH Politics",        "https://www.smh.com.au/rss/politics/federal.xml",              "politics"),
    ("The Age",             "https://www.theage.com.au/rss/feed.xml",                       None),
    ("The Australian",      "https://www.theaustralian.com.au/feed",                        None),
    ("news.com.au",         "https://www.news.com.au/content-feeds/latest-news-national/",  None),
    ("AFR",                 "https://www.afr.com/rss/feed.xml",                             "business"),
    ("The Conversation AU", "https://theconversation.com/au/articles.atom",                 None),
    ("Guardian Australia",  "https://www.theguardian.com/australia-news/rss",               None),
    ("ABC AU Sport",        "https://www.abc.net.au/news/feed/45924/rss.xml",               "sports"),
    ("SBS News",            "https://www.sbs.com.au/news/feed",                             None),
    ("Crikey",              "https://www.crikey.com.au/feed/",                              "politics"),
    ("ITNews Australia",    "https://www.itnews.com.au/rss/feed.aspx",                      "technology"),
    ("ToI Business",        "https://timesofindia.indiatimes.com/rssfeeds/1898055.cms",     "business"),
    ("ToI Sports",          "https://timesofindia.indiatimes.com/rssfeeds/4719148.cms",     "sports"),
    ("ToI Science",         "https://timesofindia.indiatimes.com/rssfeeds/-2128672765.cms", "science"),
    ("ET Markets",          "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms", "business"),
    ("ET Tech",             "https://economictimes.indiatimes.com/tech/rssfeeds/13357270.cms", "technology"),
    ("The Hindu Business",  "https://www.thehindu.com/business/feeder/default.rss",         "business"),
    ("The Hindu Sci-Tech",  "https://www.thehindu.com/sci-tech/feeder/default.rss",         "technology"),
    ("The Hindu Sport",     "https://www.thehindu.com/sport/feeder/default.rss",            "sports"),
    ("LiveMint Markets",    "https://www.livemint.com/rss/markets",                         "business"),
    ("LiveMint Tech",       "https://www.livemint.com/rss/technology",                      "technology"),
    ("Indian Express Tech", "https://indianexpress.com/section/technology/feed/",           "technology"),
    ("Indian Express Sports","https://indianexpress.com/section/sports/feed/",              "sports"),
    ("Indian Express Pol",  "https://indianexpress.com/section/political-pulse/feed/",      "politics"),
    ("Business Today",      "https://www.businesstoday.in/rss/latest",                      "business"),
    ("Financial Express",   "https://www.financialexpress.com/feed/",                       "business"),
    ("The Wire India",      "https://thewire.in/rss",                                       "politics"),
    ("Scroll.in",           "https://scroll.in/feeds/all.rss",                              None),
    ("Deccan Herald",       "https://www.deccanherald.com/rss/national.rss",                None),
    ("The Print",           "https://theprint.in/feed/",                                    "politics"),
    ("ToI Entertainment",   "https://timesofindia.indiatimes.com/rssfeeds/1081479906.cms",  "entertainment"),
    ("Nikkei Asia Business","https://asia.nikkei.com/rss/feed/business",                    "business"),
    ("CNA Business",        "https://www.channelnewsasia.com/api/v1/rss-outbound-feed?_format=xml&category=10416", "business"),
    ("CNA Asia",            "https://www.channelnewsasia.com/api/v1/rss-outbound-feed?_format=xml&category=6511", None),
    ("Kyodo News",          "https://english.kyodonews.net/rss/news.xml",                   None),
    ("The Diplomat",        "https://thediplomat.com/feed/",                                "politics"),
    ("Asia Times",          "https://asiatimes.com/feed/",                                  None),
    ("Nikkei Tech",         "https://asia.nikkei.com/rss/feed/technology",                  "technology"),
    ("KrAsia",              "https://kr-asia.com/feed",                                     "technology"),
    ("Tech in Asia",        "https://www.techinasia.com/feed",                              "technology"),
    ("DealStreetAsia",      "https://www.dealstreetasia.com/feed/",                         "business"),
    ("The Korea Economic",  "https://www.kedglobal.com/rss/main.xml",                       "business"),
    ("Caixin Global",       "https://www.caixinglobal.com/rss/news.xml",                    "business"),
    ("Jakarta Globe",       "https://jakartaglobe.id/feed",                                 None),
    ("Vietnam News",        "https://vietnamnews.vn/rss/news.rss",                          None),
    ("The Edge Malaysia",   "https://theedgemalaysia.com/rss.xml",                          "business"),
    ("Manila Times",        "https://www.manilatimes.net/feed/",                            None),
    ("Phnom Penh Post",     "https://www.phnompenhpost.com/rss.xml",                        None),
    ("TechRadar",           "https://www.techradar.com/rss",                                "technology"),
    ("9to5Mac",             "https://9to5mac.com/feed/",                                    "technology"),
    ("9to5Google",          "https://9to5google.com/feed/",                                 "technology"),
    ("Android Police",      "https://www.androidpolice.com/feed/",                          "technology"),
    ("The Next Web",        "https://thenextweb.com/feed",                                  "technology"),
    ("Gizmodo",             "https://gizmodo.com/rss",                                      "technology"),
    ("Mashable Tech",       "https://mashable.com/feeds/rss/tech",                          "technology"),
    ("Hacker News (front)", "https://hnrss.org/frontpage",                                  "technology"),
    ("Rest of World",       "https://restofworld.org/feed/latest/",                         "technology"),
    ("The Information",     "https://www.theinformation.com/feed",                          "technology"),
    ("Protocol/Tech",       "https://www.bleepingcomputer.com/feed/",                       "technology"),
    ("Krebs on Security",   "https://krebsonsecurity.com/feed/",                            "technology"),
    ("The Hacker News",     "https://feeds.feedburner.com/TheHackersNews",                  "technology"),
    ("Dark Reading",        "https://www.darkreading.com/rss.xml",                          "technology"),
    ("Business Insider",    "https://www.businessinsider.com/rss",                          "business"),
    ("Fortune",             "https://fortune.com/feed/",                                    "business"),
    ("Quartz",              "https://qz.com/rss",                                           "business"),
    ("CNBC Tech",           "https://www.cnbc.com/id/19854910/device/rss/rss.html",         "technology"),
    ("CNBC World",          "https://www.cnbc.com/id/100727362/device/rss/rss.html",        None),
    ("Financial Post",      "https://financialpost.com/feed/",                              "business"),
    ("The Economist Finance","https://www.economist.com/finance-and-economics/rss.xml",     "business"),
    ("Nasdaq News",         "https://www.nasdaq.com/feed/rssoutbound",                      "business"),
    ("PYMNTS",              "https://www.pymnts.com/feed/",                                 "business"),
    ("Finextra",            "https://www.finextra.com/rss/headlines.aspx",                  "business"),
    ("Barron's",            "https://www.barrons.com/feed/rssfeed",                         "business"),
    ("Scientific American", "https://www.scientificamerican.com/feed/rss/",                "science"),
    ("New Scientist",       "https://www.newscientist.com/feed/home/",                      "science"),
    ("Quanta Magazine",     "https://www.quantamagazine.org/feed/",                         "science"),
    ("Science News",        "https://www.sciencenews.org/feed",                            "science"),
    ("Eos (Earth)",         "https://eos.org/feed",                                         "science"),
    ("ScienceAlert",        "https://www.sciencealert.com/rss",                             "science"),
    ("Sky & Telescope",     "https://skyandtelescope.org/feed/",                            "science"),
    ("ESA Top News",        "https://www.esa.int/rssfeed/TopNews",                          "science"),
    ("Spaceflight Now",     "https://spaceflightnow.com/feed/",                             "science"),
    ("Nature Briefing",     "https://www.nature.com/subjects/news.rss",                     "science"),
    ("Sky Sports Football", "https://www.skysports.com/rss/11095",                          "sports"),
    ("Sky Sports Cricket",  "https://www.skysports.com/rss/12123",                          "sports"),
    ("ESPN Soccer",         "https://www.espn.com/espn/rss/soccer/news",                    "sports"),
    ("ESPN NBA",            "https://www.espn.com/espn/rss/nba/news",                        "sports"),
    ("ESPN NFL",            "https://www.espn.com/espn/rss/nfl/news",                        "sports"),
    ("Guardian Football",   "https://www.theguardian.com/football/rss",                     "sports"),
    ("CricBuzz",            "https://www.cricbuzz.com/rss/full",                            "sports"),
    ("BBC Football",        "https://feeds.bbci.co.uk/sport/football/rss.xml",              "sports"),
    ("Sportskeeda",         "https://www.sportskeeda.com/feed",                             "sports"),
    ("Cricket Australia",   "https://www.cricket.com.au/rss",                               "sports"),
    ("AU Sport News",       "https://www.foxsports.com.au/content-feeds/fox-sports-news/",  "sports"),
    ("Foreign Policy",      "https://foreignpolicy.com/feed/",                              "politics"),
    ("Council on Foreign Rel","https://www.cfr.org/rss/feeds/all.xml",                      "politics"),
    ("DW Politics",         "https://rss.dw.com/rdf/rss-en-pol",                            "politics"),
    ("France24 Europe",     "https://www.france24.com/en/europe/rss",                       None),
    ("Al Jazeera Economy",  "https://www.aljazeera.com/xml/rss/economy.xml",                "business"),
]


# ── SUPPLEMENTARY FEEDS (v8) ── (verbatim from original) ──────────────────────
_RSS_FEEDS_SUPPLEMENTAL = [
    ("CNBC Finance",        "https://www.cnbc.com/id/10000664/device/rss/rss.html",         "business"),
    ("CNBC Economy",        "https://www.cnbc.com/id/20910258/device/rss/rss.html",         "business"),
    ("Fortune Finance",     "https://fortune.com/feed/fortune-feeds/?id=3230629",           "business"),
    ("Kiplinger",           "https://www.kiplinger.com/feeds/all.rss",                      "business"),
    ("MarketWatch Top",     "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain",  "business"),
    ("Morningstar",         "https://www.morningstar.com/rss/news",                         "business"),
    ("Motley Fool",         "https://www.fool.com/feeds/index.aspx",                        "business"),
    ("CNET",                "https://www.cnet.com/rss/news/",                               "technology"),
    ("TechCrunch Startups", "https://techcrunch.com/category/startups/feed/",               "technology"),
    ("VentureBeat AI",      "https://venturebeat.com/category/ai/feed/",                    "technology"),
    ("Wired Business",      "https://www.wired.com/feed/category/business/latest/rss",      "technology"),
    ("IEEE Spectrum",       "https://spectrum.ieee.org/feeds/feed.rss",                     "technology"),
    ("Ars Technica AI",     "https://arstechnica.com/ai/feed/",                             "technology"),
    ("Platformer",          "https://www.platformer.news/rss/",                             "technology"),
    ("Smithsonian Science", "https://www.smithsonianmag.com/rss/science-nature/",           "science"),
    ("NIH News",            "https://science.nih.gov/news/feed",                            "science"),
    ("MIT News",            "https://news.mit.edu/rss/feed",                                "science"),
    ("Caltech News",        "https://www.caltech.edu/about/news/rss",                       "science"),
    ("Roll Call",           "https://rollcall.com/feed/",                                   "politics"),
    ("RealClearPolitics",   "https://www.realclearpolitics.com/index.xml",                  "politics"),
    ("The Hill Policy",     "https://thehill.com/policy/feed/",                             "politics"),
    ("Guardian Money",      "https://www.theguardian.com/money/rss",                        "business"),
    ("Sky News UK",         "https://feeds.skynews.com/feeds/rss/uk.xml",                   None),
    ("BBC England",         "https://feeds.bbci.co.uk/news/england/rss.xml",                None),
    ("Telegraph Business",  "https://www.telegraph.co.uk/business/rss.xml",                 "business"),
    ("Telegraph Tech",      "https://www.telegraph.co.uk/technology/rss.xml",               "technology"),
    ("New Scientist News",  "https://www.newscientist.com/feed/home/",                      "science"),
    ("Nature Briefing UK",  "https://www.nature.com/subjects/news.rss",                     "science"),
    ("ComputerWeekly",      "https://www.computerweekly.com/rss/All-Computer-Weekly-content.xml", "technology"),
    ("Guardian Politics UK","https://www.theguardian.com/politics/rss",                     "politics"),
    ("BBC Sport Football",  "https://feeds.bbci.co.uk/sport/football/rss.xml",              "sports"),
    ("BBC Sport Cricket",   "https://feeds.bbci.co.uk/sport/cricket/rss.xml",               "sports"),
    ("ABC AU Top",          "https://www.abc.net.au/news/feed/45910/rss.xml",               None),
    ("AFR Companies",       "https://www.afr.com/rss/companies",                            "business"),
    ("Business News AU",    "https://www.businessnews.com.au/rssfeed/latest.rss",           "business"),
    ("ZDNet Australia",     "https://www.zdnet.com/au/news/rss.xml",                        "technology"),
    ("CSIRO News",          "https://www.csiro.au/en/news/All/News/rss",                    "science"),
    ("Cosmos Magazine",     "https://cosmosmagazine.com/feed/",                             "science"),
    ("The Guardian AU Pol", "https://www.theguardian.com/australia-news/australian-politics/rss", "politics"),
    ("ABC Sport AU",        "https://www.abc.net.au/news/feed/45924/rss.xml",               "sports"),
    ("Fox Sports AU",       "https://www.foxsports.com.au/content-feeds/fs-all/",           "sports"),
    ("Nikkei Markets",      "https://asia.nikkei.com/rss/feed/markets",                     "business"),
    ("SCMP Business",       "https://www.scmp.com/rss/92/feed",                             "business"),
    ("SCMP Tech",           "https://www.scmp.com/rss/36/feed",                             "technology"),
    ("CNA Singapore",       "https://www.channelnewsasia.com/api/v1/rss-outbound-feed?_format=xml&category=10416", None),
    ("Tech in Asia News",   "https://www.techinasia.com/feed",                              "technology"),
    ("KrAsia Latest",       "https://kr-asia.com/feed",                                     "technology"),
    ("Nikkei Politics",     "https://asia.nikkei.com/rss/feed/politics",                    "politics"),
    ("The Diplomat APAC",   "https://thediplomat.com/feed/",                                "politics"),
    ("Japan Times Biz",     "https://www.japantimes.co.jp/feed/business/",                  "business"),
    ("Korea JoongAng",      "https://koreajoongangdaily.joins.com/xmls/joongang.xml",       None),
    ("ETtech",              "https://economictimes.indiatimes.com/tech/rssfeeds/13357270.cms", "technology"),
    ("Mint Markets",        "https://www.livemint.com/rss/markets",                         "business"),
    ("Hindu BusinessLine",  "https://www.thehindubusinessline.com/feeder/default.rss",      "business"),
    ("Business Standard Mkt","https://www.business-standard.com/rss/markets-106.rss",        "business"),
    ("AP Top News",         "https://feeds.apnews.com/rss/apf-topnews",                     None),
    ("Reuters Markets",     "https://www.reutersagency.com/feed/?best-topics=markets&post_type=best", "business"),
    ("Guardian Tech Intl",  "https://www.theguardian.com/technology/rss",                   "technology"),
    ("CNBC International",   "https://www.cnbc.com/id/100727362/device/rss/rss.html",        "business"),
]

# ── SUPPLEMENTAL FEEDS (v9) ── (verbatim from original) ───────────────────────
_RSS_FEEDS_SUPPLEMENTAL_V9 = [
    ("Bloomberg Markets",   "https://feeds.bloomberg.com/markets/news.rss",                 "business"),
    ("Bloomberg Tech",      "https://feeds.bloomberg.com/technology/news.rss",              "technology"),
    ("Bloomberg Politics",  "https://feeds.bloomberg.com/politics/news.rss",                "politics"),
    ("WSJ Markets",         "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain",  "business"),
    ("WSJ Business",        "https://feeds.content.dowjones.io/public/rss/WSJcomUSBusiness", "business"),
    ("WSJ Tech",            "https://feeds.content.dowjones.io/public/rss/RSSWSJD",          "technology"),
    ("NYT Business",        "https://rss.nytimes.com/services/xml/rss/nyt/Business.xml",     "business"),
    ("NYT Tech",            "https://rss.nytimes.com/services/xml/rss/nyt/Technology.xml",   "technology"),
    ("NYT Science",         "https://rss.nytimes.com/services/xml/rss/nyt/Science.xml",      "science"),
    ("NYT Sports",          "https://rss.nytimes.com/services/xml/rss/nyt/Sports.xml",       "sports"),
    ("NYT Politics",        "https://rss.nytimes.com/services/xml/rss/nyt/Politics.xml",     "politics"),
    ("NPR Business",        "https://feeds.npr.org/1006/rss.xml",                            "business"),
    ("NPR Tech",            "https://feeds.npr.org/1019/rss.xml",                            "technology"),
    ("NPR Science",         "https://feeds.npr.org/1007/rss.xml",                            "science"),
    ("Axios Business",      "https://api.axios.com/feed/business",                           "business"),
    ("Axios Tech",          "https://api.axios.com/feed/technology",                         "technology"),
    ("The Verge Tech",      "https://www.theverge.com/tech/rss/index.xml",                   "technology"),
    ("ESPN NBA",            "https://www.espn.com/espn/rss/nba/news",                        "sports"),
    ("ESPN NFL",            "https://www.espn.com/espn/rss/nfl/news",                        "sports"),
    ("ESPN MLB",            "https://www.espn.com/espn/rss/mlb/news",                        "sports"),
    ("Politico US",         "https://rss.politico.com/politics-news.xml",                    "politics"),
    ("The Hill News",       "https://thehill.com/news/feed/",                                "politics"),
    ("Scientific American", "https://www.scientificamerican.com/feed/rss/",                  "science"),
    ("Quanta Magazine",     "https://www.quantamagazine.org/feed/",                          "science"),
    ("Science News Org",    "https://www.sciencenews.org/feed",                             "science"),
    ("Guardian Markets",    "https://www.theguardian.com/business/stock-markets/rss",        "business"),
    ("Guardian Economics",  "https://www.theguardian.com/business/economics/rss",            "business"),
    ("Guardian AI",         "https://www.theguardian.com/technology/artificialintelligenceai/rss", "technology"),
    ("FT Companies",        "https://www.ft.com/companies?format=rss",                       "business"),
    ("FT Markets",          "https://www.ft.com/markets?format=rss",                         "business"),
    ("FT Tech",             "https://www.ft.com/technology?format=rss",                      "technology"),
    ("BBC Business",        "https://feeds.bbci.co.uk/news/business/rss.xml",                "business"),
    ("BBC Tech",            "https://feeds.bbci.co.uk/news/technology/rss.xml",              "technology"),
    ("BBC Science Env",     "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml", "science"),
    ("BBC Politics",        "https://feeds.bbci.co.uk/news/politics/rss.xml",                "politics"),
    ("Independent Biz",     "https://www.independent.co.uk/news/business/rss",               "business"),
    ("Independent Tech",    "https://www.independent.co.uk/life-style/gadgets-and-tech/rss", "technology"),
    ("Sky News Tech UK",    "https://feeds.skynews.com/feeds/rss/technology.xml",            "technology"),
    ("Sky News Business UK","https://feeds.skynews.com/feeds/rss/business.xml",              "business"),
    ("The Guardian Sport",  "https://www.theguardian.com/uk/sport/rss",                      "sports"),
    ("Sky Sports Football", "https://www.skysports.com/rss/11095",                           "sports"),
    ("New Scientist Space", "https://www.newscientist.com/subject/space/feed/",              "science"),
    ("ABC AU Business",     "https://www.abc.net.au/news/feed/51892/rss.xml",                "business"),
    ("ABC AU Tech",         "https://www.abc.net.au/news/feed/2780256/rss.xml",              "technology"),
    ("ABC AU Science",      "https://www.abc.net.au/science/news/topic/enviro/enviro.xml",   "science"),
    ("ABC AU Politics",     "https://www.abc.net.au/news/feed/46182/rss.xml",                "politics"),
    ("The Conversation AU", "https://theconversation.com/au/articles.atom",                  None),
    ("SMH Business AU",     "https://www.smh.com.au/rss/business.xml",                       "business"),
    ("SMH Technology AU",   "https://www.smh.com.au/rss/technology.xml",                     "technology"),
    ("SMH Politics AU",     "https://www.smh.com.au/rss/politics/federal.xml",               "politics"),
    ("The Age Business",    "https://www.theage.com.au/rss/business.xml",                    "business"),
    ("AFR Markets",         "https://www.afr.com/rss/markets",                               "business"),
    ("AFR Technology",      "https://www.afr.com/rss/technology",                            "technology"),
    ("News.com.au Tech",    "https://www.news.com.au/content-feeds/latest-news-technology/", "technology"),
    ("News.com.au Finance", "https://www.news.com.au/content-feeds/latest-news-finance/",    "business"),
    ("Guardian AU Sport",   "https://www.theguardian.com/au/sport/rss",                      "sports"),
    ("ET Markets RSS",      "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms", "business"),
    ("ET Tech RSS",         "https://economictimes.indiatimes.com/tech/rssfeeds/13357270.cms",      "technology"),
    ("Mint Companies",      "https://www.livemint.com/rss/companies",                        "business"),
    ("Mint Tech",           "https://www.livemint.com/rss/technology",                       "technology"),
    ("NDTV Sports",         "https://feeds.feedburner.com/ndtvsports-latest",                "sports"),
    ("The Hindu Business",  "https://www.thehindu.com/business/feeder/default.rss",          "business"),
    ("The Hindu SciTech",   "https://www.thehindu.com/sci-tech/feeder/default.rss",          "technology"),
    ("The Hindu Sport",     "https://www.thehindu.com/sport/feeder/default.rss",             "sports"),
    ("IE Technology",       "https://indianexpress.com/section/technology/feed/",            "technology"),
    ("IE Business",         "https://indianexpress.com/section/business/feed/",              "business"),
    ("IE Sports",           "https://indianexpress.com/section/sports/feed/",                "sports"),
    ("IE Politics",         "https://indianexpress.com/section/political-pulse/feed/",       "politics"),
    ("Business Today IN",   "https://www.businesstoday.in/rss/latest",                       "business"),
    ("Financial Express",   "https://www.financialexpress.com/feed/",                        "business"),
    ("The Print India",     "https://theprint.in/feed/",                                     "politics"),
    ("Nikkei Asia Markets", "https://asia.nikkei.com/rss/feed/markets",                      "business"),
    ("Nikkei Asia Tech",    "https://asia.nikkei.com/rss/feed/business/technology",          "technology"),
    ("Nikkei Asia Politics","https://asia.nikkei.com/rss/feed/politics",                     "politics"),
    ("SCMP Economy",        "https://www.scmp.com/rss/2/feed",                               "business"),
    ("SCMP Sport",          "https://www.scmp.com/rss/95/feed",                              "sports"),
    ("CNA Business SG",     "https://www.channelnewsasia.com/api/v1/rss-outbound-feed?_format=xml&category=10416", "business"),
    ("Tech in Asia",        "https://www.techinasia.com/feed",                               "technology"),
    ("DealStreetAsia",      "https://www.dealstreetasia.com/feed/",                          "business"),
    ("The Diplomat",        "https://thediplomat.com/feed/",                                 "politics"),
    ("Japan Times Biz",     "https://www.japantimes.co.jp/feed/business/",                   "business"),
    ("Korea Herald Biz",    "http://www.koreaherald.com/rss/020100000000.xml",               "business"),
    ("Yonhap Sports",       "https://en.yna.co.kr/RSS/sports.xml",                           "sports"),
    ("Caixin Global",       "https://www.caixinglobal.com/rss/all.xml",                      "business"),
    ("Jakarta Globe",       "https://jakartaglobe.id/feed",                                  None),
    ("Bangkok Post Biz",    "https://www.bangkokpost.com/rss/data/business.xml",             "business"),
    ("The Edge Malaysia",   "https://theedgemalaysia.com/rss.xml",                           "business"),
    ("AP Business",         "https://feeds.apnews.com/rss/apf-business",                     "business"),
    ("AP Technology",       "https://feeds.apnews.com/rss/apf-technology",                   "technology"),
    ("AP Science",          "https://feeds.apnews.com/rss/apf-science",                      "science"),
    ("AP Sports",           "https://feeds.apnews.com/rss/apf-sports",                       "sports"),
    ("AP Politics",         "https://feeds.apnews.com/rss/apf-politics",                     "politics"),
    ("Al Jazeera Sport",    "https://www.aljazeera.com/xml/rss/sport.xml",                   "sports"),
]


# ── RSS EXPANSION PACK (v10) — freshness + breadth (NEW) ──────────────────────
# Real publisher feeds only (real URLs, no GNews decode). High refresh-rate
# wire/breaking outlets + more regions (Canada, Africa, NZ, LatAm) + deeper
# category sub-feeds. Additive; merged via URL-dedup loop below.
_RSS_FEEDS_SUPPLEMENTAL_V10 = [
    # ── USA — wire / breaking (high refresh rate) ─────────────────────────────
    ("AP Top",              "https://feeds.apnews.com/rss/apf-topnews",                     None),
    ("AP US News",          "https://feeds.apnews.com/rss/apf-usnews",                      None),
    ("AP World",            "https://feeds.apnews.com/rss/apf-intlnews",                    None),
    ("Reuters Markets RSS", "https://www.reutersagency.com/feed/?best-topics=markets",      "business"),
    ("NBC Top Stories",     "https://feeds.nbcnews.com/nbcnews/public/news",                None),
    ("CBS US",              "https://www.cbsnews.com/latest/rss/us",                        None),
    ("CBS World",           "https://www.cbsnews.com/latest/rss/world",                     None),
    ("CBS Tech",            "https://www.cbsnews.com/latest/rss/technology",                "technology"),
    ("CBS MoneyWatch",      "https://www.cbsnews.com/latest/rss/moneywatch",                "business"),
    ("USA Today Tech",      "https://rssfeeds.usatoday.com/usatodaycomtech-topstories",     "technology"),
    ("USA Today Money",     "https://rssfeeds.usatoday.com/usatodaycommoney-topstories",    "business"),
    ("USA Today Sports",    "https://rssfeeds.usatoday.com/usatodaycomsports-topstories",   "sports"),
    ("LA Times World",      "https://www.latimes.com/world/rss2.0.xml",                     None),
    ("LA Times Business",   "https://www.latimes.com/business/rss2.0.xml",                  "business"),
    ("WaPo World",          "https://feeds.washingtonpost.com/rss/world",                   None),
    ("WaPo Business",       "https://feeds.washingtonpost.com/rss/business",                "business"),
    ("WaPo Tech",           "https://feeds.washingtonpost.com/rss/business/technology",     "technology"),
    ("Politico Congress",   "https://rss.politico.com/congress.xml",                        "politics"),
    ("Politico Defense",    "https://rss.politico.com/defense.xml",                         "politics"),
    ("Politico Economy",    "https://rss.politico.com/economy.xml",                         "business"),
    ("The Hill Tech",       "https://thehill.com/policy/technology/feed/",                  "technology"),
    ("The Hill Finance",    "https://thehill.com/policy/finance/feed/",                     "business"),
    ("Axios World",         "https://api.axios.com/feed/world",                             None),
    ("Yahoo News",          "https://www.yahoo.com/news/rss",                               None),
    ("Slate",               "https://slate.com/feeds/all.rss",                              None),
    ("Time",                "https://time.com/feed/",                                       None),
    ("Newsweek",            "https://www.newsweek.com/rss",                                 None),
    ("The Daily Beast",     "https://www.thedailybeast.com/arc/outboundfeeds/rss/",         None),
    # ── UK — additional sub-feeds ─────────────────────────────────────────────
    ("Guardian World Edn",  "https://www.theguardian.com/world/rss",                        None),
    ("Guardian US",         "https://www.theguardian.com/us-news/rss",                      None),
    ("BBC Top",             "https://feeds.bbci.co.uk/news/rss.xml",                        None),
    ("BBC World",           "https://feeds.bbci.co.uk/news/world/rss.xml",                  None),
    ("BBC Entertainment",   "https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml", "entertainment"),
    ("Independent UK",      "https://www.independent.co.uk/rss",                            None),
    ("iNews UK",            "https://inews.co.uk/feed",                                     None),
    ("Telegraph World",     "https://www.telegraph.co.uk/world-news/rss.xml",               None),
    ("Telegraph Sport",     "https://www.telegraph.co.uk/sport/rss.xml",                    "sports"),
    ("Sky News World",      "https://feeds.skynews.com/feeds/rss/world.xml",                None),
    ("Sky News Entertainment","https://feeds.skynews.com/feeds/rss/entertainment.xml",      "entertainment"),
    ("FT Home Intl",        "https://www.ft.com/rss/home/international",                     None),
    ("Guardian Media",      "https://www.theguardian.com/media/rss",                        None),
    # ── Canada ────────────────────────────────────────────────────────────────
    ("CBC Top",             "https://www.cbc.ca/webfeed/rss/rss-topstories",                None),
    ("CBC World",           "https://www.cbc.ca/webfeed/rss/rss-world",                     None),
    ("CBC Business",        "https://www.cbc.ca/webfeed/rss/rss-business",                  "business"),
    ("CBC Tech",            "https://www.cbc.ca/webfeed/rss/rss-technology",                "technology"),
    ("CBC Politics",        "https://www.cbc.ca/webfeed/rss/rss-politics",                  "politics"),
    ("Global News CA",      "https://globalnews.ca/feed/",                                  None),
    ("CTV News",            "https://www.ctvnews.ca/rss/ctvnews-ca-top-stories-public-rss-1.822009", None),
    ("Toronto Star",        "https://www.thestar.com/search/?f=rss&t=article&c=news",       None),
    ("National Post",       "https://nationalpost.com/feed/",                               None),
    # ── Australia / NZ — additional ───────────────────────────────────────────
    ("ABC AU World",        "https://www.abc.net.au/news/feed/52278/rss.xml",               None),
    ("9News AU",            "https://www.9news.com.au/rss",                                 None),
    ("The Conversation NZ", "https://theconversation.com/nz/articles.atom",                 None),
    ("NZ Herald",           "https://www.nzherald.co.nz/arc/outboundfeeds/rss/curated/78/", None),
    ("RNZ News",            "https://www.rnz.co.nz/rss/national.xml",                       None),
    ("Stuff NZ",            "https://www.stuff.co.nz/rss",                                  None),
    ("The Guardian AU",     "https://www.theguardian.com/australia-news/rss",               None),
    # ── India — deeper category + regional ────────────────────────────────────
    ("ToI Top",             "https://timesofindia.indiatimes.com/rssfeedstopstories.cms",   None),
    ("NDTV World",          "https://feeds.feedburner.com/ndtvnews-world-news",             None),
    ("NDTV India",          "https://feeds.feedburner.com/ndtvnews-india-news",             None),
    ("The Hindu National",  "https://www.thehindu.com/news/national/feeder/default.rss",    None),
    ("The Hindu Intl",      "https://www.thehindu.com/news/international/feeder/default.rss",None),
    ("IE World",            "https://indianexpress.com/section/world/feed/",                None),
    ("IE India",            "https://indianexpress.com/section/india/feed/",                None),
    ("News18 Business",     "https://www.news18.com/commonfeeds/v1/eng/rss/business.xml",   "business"),
    ("News18 Tech",         "https://www.news18.com/commonfeeds/v1/eng/rss/tech.xml",       "technology"),
    ("News18 Sports",       "https://www.news18.com/commonfeeds/v1/eng/rss/sports.xml",     "sports"),
    ("DNA India",           "https://www.dnaindia.com/feeds/india.xml",                     None),
    ("Outlook India",       "https://www.outlookindia.com/rss/main/magazine",               None),
    ("Mint Economy",        "https://www.livemint.com/rss/economy",                         "business"),
    ("Mint Money",          "https://www.livemint.com/rss/money",                           "business"),
    ("ET Industry",         "https://economictimes.indiatimes.com/industry/rssfeeds/13352306.cms", "business"),
    ("Moneycontrol Econ",   "https://www.moneycontrol.com/rss/economy.xml",                 "business"),
    ("Zee Business",        "https://www.zeebiz.com/rss/india.xml",                         "business"),
    # ── Asia — broader ────────────────────────────────────────────────────────
    ("SCMP World",          "https://www.scmp.com/rss/3/feed",                              None),
    ("SCMP Asia",           "https://www.scmp.com/rss/5/feed",                              None),
    ("CNA World",           "https://www.channelnewsasia.com/api/v1/rss-outbound-feed?_format=xml&category=6311", None),
    ("Japan Times World",   "https://www.japantimes.co.jp/feed/world/",                     None),
    ("Korea Herald National","http://www.koreaherald.com/rss/010000000000.xml",             None),
    ("Mainichi Japan",      "https://mainichi.jp/rss/etc/english_latest.rss",               None),
    ("The Star Asia",       "https://www.thestar.com.my/rss/News/Nation",                   None),
    ("Dawn World",          "https://www.dawn.com/feeds/world",                             None),
    ("Geo News",            "https://www.geo.tv/rss/1/53",                                  None),
    ("Daily Star BD",       "https://www.thedailystar.net/frontpage/rss.xml",               None),
    ("Prothom Alo EN",      "https://en.prothomalo.com/feed/",                              None),
    ("Himalayan Times",     "https://thehimalayantimes.com/feed",                           None),
    ("Colombo Gazette",     "https://colombogazette.com/feed/",                             None),
    ("Arab News World",     "https://www.arabnews.com/cat/1/rss.xml",                       None),
    ("Al Arabiya EN",       "https://english.alarabiya.net/feed/rss2/en.xml",               None),
    # ── Europe (non-UK) — additional ──────────────────────────────────────────
    ("Le Monde EN",         "https://www.lemonde.fr/en/rss/une.xml",                        None),
    ("El Pais EN",          "https://feeds.elpais.com/mrss-s/pages/ep/site/english.elpais.com/portada", None),
    ("DW Europe",           "https://rss.dw.com/rdf/rss-en-eu",                             None),
    ("Politico EU Pro",     "https://www.politico.eu/feed/",                                "politics"),
    ("EUobserver",          "https://euobserver.com/rss.xml",                               "politics"),
    ("Deutsche Welle Biz",  "https://rss.dw.com/rdf/rss-en-bus",                            "business"),
    ("The Local DE",        "https://www.thelocal.de/feeds/rss.php",                        None),
    ("The Local FR",        "https://www.thelocal.fr/feeds/rss.php",                        None),
    ("Dutch News NL",       "https://www.dutchnews.nl/feed/",                               None),
    ("Irish Times",         "https://www.irishtimes.com/cmlink/news-1.1319192",             None),
    ("RTE News IE",         "https://www.rte.ie/feeds/rss/?index=/news/",                   None),
    # ── Africa ──────────────────────────────────────────────────────────────--
    ("AllAfrica",           "https://allafrica.com/tools/headlines/rdf/latest/headlines.rdf", None),
    ("News24 SA",           "https://feeds.news24.com/articles/news24/TopStories/rss",      None),
    ("Daily Maverick",      "https://www.dailymaverick.co.za/dmrss/",                       None),
    ("The East African",    "https://www.theeastafrican.co.ke/feed.rss",                    None),
    ("Premium Times NG",    "https://www.premiumtimesng.com/feed",                          None),
    ("Punch NG",            "https://punchng.com/feed/",                                    None),
    ("Mail & Guardian",     "https://mg.co.za/feed/",                                       None),
    # ── Latin America ─────────────────────────────────────────────────────────
    ("Buenos Aires Herald", "https://buenosairesherald.com/feed",                           None),
    ("Brazil Reports",      "https://brazilreports.com/feed/",                              None),
    ("Colombia Reports",    "https://colombiareports.com/feed/",                            None),
    # ── Sports (additional, global) ───────────────────────────────────────────
    ("Sky Sports News",     "https://www.skysports.com/rss/12040",                          "sports"),
    ("ESPN Top Headlines",  "https://www.espn.com/espn/rss/news",                           "sports"),
    ("ESPN F1",             "https://www.espn.com/espn/rss/rpm/news",                        "sports"),
    ("ESPN Tennis",         "https://www.espn.com/espn/rss/tennis/news",                     "sports"),
    ("BBC Sport Tennis",    "https://feeds.bbci.co.uk/sport/tennis/rss.xml",                "sports"),
    ("BBC Sport F1",        "https://feeds.bbci.co.uk/sport/formula1/rss.xml",              "sports"),
    ("The Athletic",        "https://theathletic.com/rss/",                                 "sports"),
    ("Sporting News",       "https://www.sportingnews.com/us/rss",                          "sports"),
    ("Yahoo Sports",        "https://sports.yahoo.com/rss/",                                "sports"),
    # ── Science / Health (additional) ─────────────────────────────────────────
    ("NASA All",            "https://www.nasa.gov/feed/",                                   "science"),
    ("ScienceDaily Health", "https://www.sciencedaily.com/rss/health_medicine.xml",         "health"),
    ("ScienceDaily Space",  "https://www.sciencedaily.com/rss/space_time.xml",              "science"),
    ("Nature Medicine",     "https://www.nature.com/nm.rss",                                "health"),
    ("The Lancet",          "https://www.thelancet.com/rssfeed/lancet_current.xml",         "health"),
    ("Healthline",          "https://www.healthline.com/rss/health-news",                   "health"),
    ("KFF Health News",     "https://kffhealthnews.org/feed/",                              "health"),
    ("Endpoints News",      "https://endpts.com/feed/",                                     "health"),
    ("Fierce Biotech",      "https://www.fiercebiotech.com/rss/xml",                        "health"),
    # ── Entertainment (additional) ────────────────────────────────────────────
    ("Entertainment Weekly","https://ew.com/feed/",                                         "entertainment"),
    ("IndieWire",           "https://www.indiewire.com/feed/",                              "entertainment"),
    ("Billboard",           "https://www.billboard.com/feed/",                              "entertainment"),
    ("The Wrap",            "https://www.thewrap.com/feed/",                                "entertainment"),
    ("Collider",            "https://collider.com/feed/",                                   "entertainment"),
]

# Merge supplemental feeds, de-duplicating by URL so re-runs/edits never add the
# same feed twice. Rows with a missing/None URL are skipped defensively.
_seen_feed_urls = {u for _, u, _ in _RSS_FEEDS}
for _row in (_RSS_FEEDS_SUPPLEMENTAL
             + _RSS_FEEDS_SUPPLEMENTAL_V9
             + _RSS_FEEDS_SUPPLEMENTAL_V10):
    _name, _url, _cat = _row
    if _url and _url not in _seen_feed_urls:
        _RSS_FEEDS.append(_row)
        _seen_feed_urls.add(_url)


# ═══════════════════════════════════════════════════════════════════════════════
# GOOGLE NEWS CONFIG
# ═══════════════════════════════════════════════════════════════════════════════

_GNEWS_LOCALES = [
    # English markets (original)
    ("US","en"), ("IN","en"), ("GB","en"), ("AU","en"), ("CA","en"),
    ("SG","en"), ("NG","en"), ("ZA","en"), ("IE","en"), ("PH","en"),
    ("NZ","en"), ("PK","en"), ("KE","en"), ("MY","en"), ("AE","en"),
    ("HK","en"), ("ID","en"), ("TH","en"),
    ("DE","en"), ("FR","en"), ("NL","en"), ("IT","en"),
    ("ES","en"), ("CH","en"), ("UA","en"), ("RU","en"),
    # EXTENSION: more English editions (Africa / S.Asia / Europe / ME / LatAm / EAsia)
    ("GH","en"), ("UG","en"), ("TZ","en"), ("ZW","en"),
    ("BD","en"), ("LK","en"), ("NP","en"), ("MM","en"),
    ("BE","en"), ("AT","en"), ("SE","en"), ("NO","en"), ("DK","en"),
    ("FI","en"), ("PL","en"), ("GR","en"), ("PT","en"), ("CZ","en"),
    ("IL","en"), ("SA","en"), ("QA","en"), ("KW","en"), ("BH","en"),
    ("EG","en"), ("MA","en"),
    ("BR","en"), ("AR","en"), ("MX","en"), ("CL","en"), ("CO","en"),
    ("TW","en"), ("KR","en"), ("VN","en"),
]

_GNEWS_TOPICS     = ["WORLD","NATION","BUSINESS","TECHNOLOGY",
                     "ENTERTAINMENT","SPORTS","SCIENCE","HEALTH"]
_GNEWS_TOPIC_CAT  = {
    "WORLD":"world",  "NATION":"politics",       "BUSINESS":"business",
    "TECHNOLOGY":"technology", "ENTERTAINMENT":"entertainment",
    "SPORTS":"sports", "SCIENCE":"science",       "HEALTH":"health",
}

_GNEWS_LANG_LOCALES = [
    # Indian languages (original)
    ("IN","hi"), ("IN","ta"), ("IN","te"), ("IN","bn"), ("IN","mr"),
    ("IN","gu"), ("IN","kn"), ("IN","ml"),
    # Major global languages (original)
    ("ES","es"), ("MX","es"), ("AR","es"), ("CO","es"), ("CL","es"),
    ("PE","es"), ("VE","es"),
    ("FR","fr"), ("DE","de"), ("IT","it"),
    ("BR","pt-BR"), ("PT","pt-PT"),
    ("RU","ru"), ("UA","uk"),
    ("JP","ja"), ("CN","zh"), ("TW","zh-TW"), ("HK","zh-HK"),
    ("KR","ko"), ("SA","ar"), ("AE","ar"),
    ("VN","vi"), ("TH","th"), ("ID","id"),
    ("NL","nl"), ("PL","pl"), ("SE","sv"),
    ("KZ","ru"),
    # EXTENSION: more Indian + European + ME + SE-Asian languages
    ("IN","pa"), ("IN","or"), ("IN","as"), ("IN","ur"),
    ("CA","fr"), ("BE","fr"),
    ("AT","de"), ("CH","de"),
    ("ES","ca"),
    ("TR","tr"), ("GR","el"),
    ("NO","no"), ("DK","da"), ("FI","fi"), ("CZ","cs"), ("HU","hu"),
    ("RO","ro"), ("IL","he"), ("EG","ar"), ("MA","ar"),
    ("MY","ms"), ("PH","tl"),
]

_GNEWS_SEARCHES = {
    "technology": [
        "artificial intelligence", "startup funding", "semiconductor",
        "cybersecurity", "software", "gadgets", "cloud computing",
        "data center", "quantum computing", "openai", "chatgpt",
        "gemini ai", "anthropic", "claude ai", "generative ai",
        "enterprise ai", "ai startup", "ai funding", "machine learning",
        "deep learning", "large language model", "llm", "autonomous agents",
        "nvidia", "amd", "intel", "arm holdings", "tsmc", "broadcom",
        "qualcomm", "micron", "chip industry", "chip manufacturing", "gpu",
        "aws", "azure", "google cloud", "data breach", "ransomware",
        "crowdstrike", "palo alto networks", "zscaler",
        "tesla", "spacex", "robotics", "automation", "electric vehicle",
        "autonomous vehicle", "apple", "iphone", "android",
        "google", "alphabet", "meta", "microsoft", "amazon technology",
        "saas", "developer tools", "venture capital technology",
        "blockchain", "web3", "bitcoin", "ethereum", "crypto",
        "fintech", "satellite", "augmented reality", "virtual reality",
        "wearables", "iot", "5g", "6g", "telecom",
        "open source", "linux", "cyber attack", "privacy",
        "digital transformation", "drone technology", "space technology",
        "edge computing", "artificial general intelligence", "ai policy",
        "deepfake", "supercomputer", "tech jobs", "startup",
    ],
    "business": [
        "stock market", "IPO", "earnings", "venture capital", "cryptocurrency",
        "merger acquisition", "economy", "banking", "Sensex Nifty", "inflation",
        "interest rates", "GDP", "nasdaq", "dow jones", "s&p 500",
        "quarterly earnings", "revenue growth", "profit", "loss",
        "initial public offering", "merger", "acquisition", "private equity",
        "startup funding", "economic growth", "recession",
        "federal reserve", "central bank", "commercial bank", "investment bank",
        "financial market", "bond market", "forex", "currency",
        "oil prices", "crude oil", "gold prices", "commodities",
        "international trade", "trade war", "supply chain", "manufacturing",
        "exports", "imports", "retail", "consumer spending",
        "corporate earnings", "ceo", "executive leadership", "layoffs",
        "job market", "employment", "real estate", "housing market",
        "e commerce", "digital payments", "fintech",
        "adani", "reliance", "tata", "infosys", "wipro", "hcl",
        "google earnings", "microsoft earnings", "apple earnings",
        "amazon earnings", "meta earnings", "tesla earnings",
        "market volatility", "economic policy", "global economy",
        "wealth management", "mutual funds", "hedge funds",
        "equity market", "corporate governance", "cross border trade",
        "automotive industry", "airline industry",
        "market rally", "market crash", "stock upgrade", "stock downgrade",
        "earnings beat", "earnings miss", "analyst upgrade",
        "insider buying", "stock split", "dividend", "share buyback",
        "quarterly results", "operating margin", "cash flow",
        "joint venture", "investment", "rbi", "ecb", "banking sector",
        "commercial real estate", "nifty 50", "nse", "bse", "ipo india",
    ],
    "science": [
        "scientific research", "space mission", "NASA", "climate science",
        "physics breakthrough", "biology discovery", "astronomy", "genetics",
        "mars mission", "moon mission", "space exploration",
        "spacex launch", "rocket launch", "astrophysics", "black hole",
        "galaxy", "planet discovery", "exoplanet", "quantum physics",
        "particle physics", "genome", "dna research", "medical research",
        "scientific breakthrough", "research study", "nature journal",
        "climate research", "global warming", "fusion energy", "nuclear fusion",
        "battery technology", "ocean research", "earth science",
        "geology", "volcano", "earthquake research", "wildlife research",
        "ecology", "biodiversity", "epidemiology", "biotechnology",
        "medical innovation", "drug discovery", "laboratory research",
        "university research", "space telescope", "james webb",
        "artemis mission", "isro", "esa", "research funding",
        "physics research", "chemistry research",
    ],
    "entertainment": [
        "box office", "Hollywood", "Bollywood", "streaming series",
        "music album", "film festival", "celebrity", "netflix original",
        "disney plus", "prime video", "oscar", "grammy", "emmy",
    ],
    "sports": [
        "cricket", "football", "tennis", "Formula 1", "NBA",
        "Olympics", "Premier League", "IPL", "FIFA", "Champions League",
        "Wimbledon", "US Open tennis", "golf", "rugby", "athletics",
        "icc cricket", "bcci", "test match", "t20",
    ],
    "health": [
        "public health", "vaccine", "mental health", "disease outbreak",
        "healthcare", "nutrition", "pandemic", "fda approval",
        "clinical trial", "drug approval", "hospital", "surgery",
        "cancer treatment", "diabetes", "heart disease", "alzheimer",
        "obesity", "antibiotic resistance", "who health", "cdc",
    ],
    "world": [
        "geopolitics", "election", "diplomacy", "breaking news", "world news",
        "international news", "government", "parliament", "policy", "law",
        "supreme court", "foreign policy", "trade agreement",
        "international relations", "conflict", "war", "peace talks",
        "military", "defense", "security", "human rights", "migration",
        "refugees", "climate policy", "public policy", "national security",
        "political crisis", "g20", "united nations", "nato",
        "european union", "middle east", "asia pacific", "africa news",
        "latin america", "diplomatic relations", "border dispute",
        "global trade", "economic sanctions", "energy security",
        "state visit", "global affairs", "summit",
    ],
    "environment": [
        "climate change", "global warming", "renewable energy",
        "pollution", "wildfire", "biodiversity", "deforestation",
        "carbon emissions", "electric vehicle", "solar energy",
        "wind energy", "plastic pollution", "ocean pollution",
        "species extinction", "un climate", "cop climate",
    ],
    "food": [
        "food trends", "restaurant", "recipe", "cuisine", "food safety",
        "agricultural technology", "food supply", "famine",
    ],
}

_GNEWS_SEARCH_MARKETS = [
    ("US","en"), ("IN","en"), ("GB","en"), ("AU","en"),
    ("SG","en"), ("CA","en"), ("PH","en"), ("IE","en"),
    ("ZA","en"), ("NG","en"), ("AE","en"), ("NZ","en"),
    ("HK","en"), ("MY","en"),
    ("ES","es"), ("MX","es"), ("BR","pt-BR"), ("FR","fr"),
    ("DE","de"), ("JP","ja"), ("ID","id"), ("RU","ru"),
    # EXTENSION: more native-language markets (low overlap → unique yield)
    ("KR","ko"), ("CN","zh"), ("TW","zh-TW"), ("VN","vi"),
    ("TH","th"), ("SA","ar"), ("TR","tr"), ("PL","pl"),
    ("NL","nl"), ("SE","sv"), ("AR","es"), ("CO","es"),
]

# PERFORMANCE / FRESHNESS: a single Google News search aggregates across every
# publisher worldwide, so re-running the SAME term across many markets returns
# overlapping stories that the dedup layers throw away. The ORIGINAL build capped
# markets-per-term to 6 to keep runs fast. For overnight FRESHNESS pulls we want
# the WIDEST coverage, so the default cap is now 0 (= ALL markets). Override with
# GNEWS_SEARCH_MARKET_CAP in .env (e.g. set to 6 to restore the fast behavior).
import os as _os
def _search_market_cap() -> int:
    try:
        n = int(_os.getenv("GNEWS_SEARCH_MARKET_CAP", "0"))   # 0 = all markets
    except ValueError:
        n = 0
    return n if n > 0 else len(_GNEWS_SEARCH_MARKETS)


_GNEWS_PRIORITY_MARKETS = [
    ("US", "en"), ("GB", "en"), ("AU", "en"), ("IN", "en"),
    ("SG", "en"), ("HK", "en"), ("JP", "en"), ("PH", "en"),
    # EXTENSION: add more focus markets
    ("CA", "en"), ("NZ", "en"), ("ZA", "en"), ("AE", "en"),
    ("MY", "en"), ("ID", "en"), ("KR", "en"), ("TW", "en"),
]

_GNEWS_PRIORITY_TERMS = {
    "business": [
        "stock market", "economy", "interest rates", "earnings",
        "startup funding", "mergers acquisitions", "central bank", "trade",
        "inflation", "jobs report",
    ],
    "technology": [
        "artificial intelligence", "semiconductors", "cybersecurity",
        "cloud computing", "fintech", "startups", "data center", "5g",
        "electric vehicle", "robotics",
    ],
    "science": [
        "scientific research", "space mission", "climate science",
        "medical research", "physics", "biotechnology",
    ],
    "sports": [
        "cricket", "football", "tennis", "olympics", "rugby", "motorsport",
    ],
    "politics": [
        "election", "parliament", "government policy", "foreign policy",
        "national security", "diplomacy",
    ],
}


# ═══════════════════════════════════════════════════════════════════════════════
# GDELT CONFIG
# NOTE: GDELT uses FIPS country codes (not ISO-2).
# China=CH, Russia=RS, Japan=JA, S.Korea=KS, Ukraine=UP, Spain=SP,
# Germany=GM, Netherlands=NL, Argentina=AR, Chile=CI, Australia=AS,
# Singapore=SN, Vietnam=VM, Philippines=RP.
# ═══════════════════════════════════════════════════════════════════════════════

_GDELT_CORE = [
    # ── Anglosphere — USA / UK / Australia, all focus categories ──────────────
    ("US","business"), ("US","world"), ("US","politics"), ("US","technology"),
    ("US","sports"),   ("US","science"), ("US","health"), ("US","entertainment"),
    ("UK","business"), ("UK","technology"), ("UK","politics"), ("UK","sports"),
    ("UK","science"),  ("UK","world"),      ("UK","health"),
    ("AS","business"), ("AS","technology"), ("AS","politics"), ("AS","sports"),
    ("AS","science"),  ("AS","world"),      ("AS","health"),
    ("CA","news"),     ("CA","business"),   ("CA","technology"), ("CA","politics"),
    ("NZ","world"),    ("NZ","business"),
    # ── India — all focus categories ──────────────────────────────────────────
    ("IN","business"), ("IN","technology"), ("IN","politics"),
    ("IN","sports"),   ("IN","science"),    ("IN","world"), ("IN","health"),
    # ── East / SE Asia ────────────────────────────────────────────────────────
    ("CH","technology"), ("CH","business"),  ("CH","world"), ("CH","science"),
    ("JA","technology"), ("JA","business"),  ("JA","world"), ("JA","science"),
    ("KS","technology"), ("KS","business"),  ("KS","world"),
    ("ID","world"),      ("ID","business"),  ("ID","technology"),
    ("SN","business"),   ("SN","technology"), ("SN","world"),    # SN = Singapore
    ("MY","business"),   ("MY","world"),
    ("VM","world"),      ("VM","business"),                       # VM = Vietnam
    ("TH","world"),      ("TH","business"),
    ("RP","world"),      ("RP","business"),                       # RP = Philippines
    ("TW","technology"), ("TW","world"),                          # TW = Taiwan
    ("PK","world"),      ("BG","world"),                          # BG = Bangladesh
    # ── Latin America ─────────────────────────────────────────────────────────
    ("BR","technology"), ("BR","world"), ("BR","business"), ("BR","politics"),
    ("AR","world"), ("CI","business"), ("CO","world"), ("MX","business"),
    ("MX","world"), ("PE","world"),
    # ── Europe ────────────────────────────────────────────────────────────────
    ("GM","business"), ("GM","technology"), ("GM","world"),
    ("FR","world"), ("FR","business"), ("SP","world"),
    ("IT","business"), ("IT","world"), ("NL","technology"),
    ("PL","world"), ("SW","business"), ("BE","world"),            # SW = Sweden
    # ── Russia / Central Asia ─────────────────────────────────────────────────
    ("RS","world"), ("UP","world"), ("KZ","business"), ("UZ","world"),
    # ── Africa / Middle East ──────────────────────────────────────────────────
    ("SF","world"), ("NI","world"), ("KE","world"),              # SF=S.Africa NI=Nigeria
    ("EG","world"), ("IS","world"), ("SA","business"), ("AE","business"),
]

# Domain-scoped GDELT queries — pull straight from high-quality outlets in the
# focus categories. Each is one cheap JSON request returning real publisher URLs.
_GDELT_TECHBIZ = [
    ("technology", "(domainis:techcrunch.com OR domainis:theverge.com OR "
                   "domainis:wired.com OR domainis:arstechnica.com OR "
                   "domainis:engadget.com OR domainis:zdnet.com OR "
                   "domainis:techradar.com OR domainis:theregister.com)"),
    ("technology", "(domainis:cnet.com OR domainis:gizmodo.com OR "
                   "domainis:thenextweb.com OR domainis:venturebeat.com OR "
                   "domainis:9to5mac.com OR domainis:androidpolice.com OR "
                   "domainis:tomshardware.com OR domainis:bleepingcomputer.com)"),
    ("business",   "(domainis:cnbc.com OR domainis:forbes.com OR "
                   "domainis:bloomberg.com OR domainis:moneycontrol.com OR "
                   "domainis:businessinsider.com OR domainis:ft.com OR "
                   "domainis:wsj.com OR domainis:reuters.com)"),
    ("business",   "(domainis:marketwatch.com OR domainis:fortune.com OR "
                   "domainis:economictimes.indiatimes.com OR domainis:livemint.com OR "
                   "domainis:finance.yahoo.com OR domainis:investing.com OR "
                   "domainis:barrons.com OR domainis:nasdaq.com)"),
    ("science",    "(domainis:nature.com OR domainis:sciencedaily.com OR "
                   "domainis:scientificamerican.com OR domainis:newscientist.com OR "
                   "domainis:space.com OR domainis:phys.org)"),
    ("science",    "(domainis:quantamagazine.org OR domainis:livescience.com OR "
                   "domainis:sciencealert.com OR domainis:universetoday.com OR "
                   "domainis:eos.org OR domainis:sciencenews.org)"),
    ("sports",     "(domainis:espn.com OR domainis:skysports.com OR "
                   "domainis:bbc.co.uk OR domainis:theathletic.com OR "
                   "domainis:cricbuzz.com OR domainis:goal.com)"),
    ("sports",     "(domainis:espncricinfo.com OR domainis:sportskeeda.com OR "
                   "domainis:sportingnews.com OR domainis:sports.yahoo.com OR "
                   "domainis:foxsports.com.au)"),
    ("politics",   "(domainis:politico.com OR domainis:thehill.com OR "
                   "domainis:foreignpolicy.com OR domainis:axios.com OR "
                   "domainis:theguardian.com OR domainis:apnews.com)"),
    ("health",     "(domainis:statnews.com OR domainis:medicalnewstoday.com OR "
                   "domainis:webmd.com OR domainis:healthline.com OR "
                   "domainis:thelancet.com OR domainis:endpts.com)"),
    ("world",      "(domainis:aljazeera.com OR domainis:bbc.com OR "
                   "domainis:dw.com OR domainis:france24.com OR "
                   "domainis:un.org OR domainis:reuters.com)"),
]


# ═══════════════════════════════════════════════════════════════════════════════
# JOB BUILDER
# ═══════════════════════════════════════════════════════════════════════════════
# A "job" is (callable, source_label, pass_name). Passes:
#   "fast"   — RSS + Google News + light JSON APIs (high concurrency)
#   "polite" — scholarly/gov APIs (low concurrency, throttled)
#   "gdelt"  — GDELT queries (low concurrency, throttled; time-sliced)
# Sources that hit the same host (Google News, GDELT) are paced by their shared
# rate limiters regardless of worker count.

_GNEWS_BASE = "https://news.google.com/rss"

# Polite-pass prefixes used purely for nice source labels in the progress log.
_POLITE_PREFIXES = {
    "_fetch_pubmed": "PubMed", "_fetch_arxiv": "arXiv",
    "_fetch_openalex": "OpenAlex", "_fetch_semantic_scholar": "SemanticScholar",
    "_fetch_crossref": "CrossRef", "_fetch_nasa_apod": "NASA",
    "_fetch_federal_register": "FederalRegister", "_fetch_congress": "Congress",
}
_GDELT_PREFIX = "GDELT"


def _gnews_topic_feed(topic, country, lang):
    return (f"{_GNEWS_BASE}/headlines/section/topic/{topic}"
            f"?hl={lang}&gl={country}&ceid={country}:{lang}")


def _gnews_top_feed(country, lang):
    return f"{_GNEWS_BASE}?hl={lang}&gl={country}&ceid={country}:{lang}"


def _gnews_search_feed(query, country, lang, when=None):
    """Build a Google News *search* RSS URL. `when` (e.g. '12h','1d') restricts
    to recent results — the key freshness lever."""
    q = query
    if when:
        q = f"{query} when:{when}"
    return (f"{_GNEWS_BASE}/search?q={up.quote(q)}"
            f"&hl={lang}&gl={country}&ceid={country}:{lang}")


def _build_jobs(since="1d", gnews_when=None):
    """Assemble every fetch job for one run.

    since      — GDELT lookback hint passed through to the sliced fetcher's env
                 default if not overridden by GDELT_HOURS_BACK.
    gnews_when — Google News `when:` freshness window for SEARCH feeds (e.g.
                 '12h','1d'). None = no restriction (broadest).
    """
    jobs = []

    # ── FAST: RSS feeds ───────────────────────────────────────────────────────
    for name, url, cat in _RSS_FEEDS:
        jobs.append((lambda u=url, s=name, c=cat: _fetch_rss(u, s, c),
                     f"RSS/{name}", "fast"))

    # ── FAST: EU/UN curated RSS bundle ────────────────────────────────────────
    jobs.append((_fetch_eu_un_rss, "RSS/EU-UN", "fast"))

    # ── FAST: Wikipedia current events ────────────────────────────────────────
    jobs.append((_fetch_wikipedia_news, "Wikipedia/CurrentEvents", "fast"))

    # ── FAST: Google News — TOP headlines per locale ──────────────────────────
    for country, lang in _GNEWS_LOCALES:
        url  = _gnews_top_feed(country, lang)
        hint = _LOCALE_REGION.get(country)
        jobs.append((lambda u=url, c=country, l=lang, h=hint:
                     _fetch_rss(u, f"GoogleNews/{c}-{l}", None, h, c),
                     f"GoogleNews/Top/{country}-{lang}", "fast"))

    # ── FAST: Google News — TOPIC sections per locale ─────────────────────────
    for country, lang in _GNEWS_LOCALES:
        hint = _LOCALE_REGION.get(country)
        for topic in _GNEWS_TOPICS:
            url = _gnews_topic_feed(topic, country, lang)
            cat = _GNEWS_TOPIC_CAT.get(topic)
            jobs.append((lambda u=url, c=country, l=lang, ct=cat, h=hint, tp=topic:
                         _fetch_rss(u, f"GoogleNews/{c}-{l}/{tp}", ct, h, c),
                         f"GoogleNews/{topic}/{country}-{lang}", "fast"))

    # ── FAST: Google News — TOPIC sections per native-language locale ─────────
    for country, lang in _GNEWS_LANG_LOCALES:
        hint = _LOCALE_REGION.get(country)
        url  = _gnews_top_feed(country, lang)
        jobs.append((lambda u=url, c=country, l=lang, h=hint:
                     _fetch_rss(u, f"GoogleNews/{c}-{l}", None, h, c),
                     f"GoogleNews/Top/{country}-{lang}", "fast"))
        for topic in _GNEWS_TOPICS:
            url = _gnews_topic_feed(topic, country, lang)
            cat = _GNEWS_TOPIC_CAT.get(topic)
            jobs.append((lambda u=url, c=country, l=lang, ct=cat, h=hint, tp=topic:
                         _fetch_rss(u, f"GoogleNews/{c}-{l}/{tp}", ct, h, c),
                         f"GoogleNews/{topic}/{country}-{lang}", "fast"))

    # ── FAST: Google News — KEYWORD SEARCH (DISABLED by default) ──────────────
    # The per-term x per-market keyword search produced ~12k jobs and dominated
    # run time. It is OFF by default now; RSS + GNews Top/Topic + GDELT carry the
    # volume. Set GNEWS_KEYWORD_SEARCH=1 to restore the old keyword-search jobs.
    if _os_rl.getenv("GNEWS_KEYWORD_SEARCH", "0").strip().lower() in ("1", "true", "yes", "on"):
        cap = _search_market_cap()
        markets = _GNEWS_SEARCH_MARKETS[:cap]
        for cat, terms in _GNEWS_SEARCHES.items():
            for term in terms:
                for country, lang in markets:
                    hint = _LOCALE_REGION.get(country)
                    url  = _gnews_search_feed(term, country, lang, gnews_when)
                    jobs.append((lambda u=url, c=country, l=lang, ct=cat, h=hint:
                                 _fetch_rss(u, f"GNewsSearch/{c}-{l}", ct, h, c),
                                 f"GNewsSearch/{cat}/{term}/{country}-{lang}", "fast"))
        for country, lang in _GNEWS_PRIORITY_MARKETS:
            hint = _LOCALE_REGION.get(country)
            for cat, terms in _GNEWS_PRIORITY_TERMS.items():
                for term in terms:
                    url = _gnews_search_feed(term, country, lang, gnews_when)
                    jobs.append((lambda u=url, c=country, l=lang, ct=cat, h=hint:
                                 _fetch_rss(u, f"GNewsSearch/{c}-{l}", ct, h, c),
                                 f"GNewsPriority/{cat}/{term}/{country}-{lang}", "fast"))

    # ── FAST: Reuters via Google News (provenance recovered to real URLs) ─────
    for country, lang in _GNEWS_PRIORITY_MARKETS:
        url = _gnews_search_feed("reuters", country, lang, gnews_when)
        jobs.append((lambda u=url, c=country, l=lang:
                     _fetch_rss(u, f"Reuters/{c}-{l}", None, None, c),
                     f"Reuters/{country}-{lang}", "fast"))

    # ── POLITE: scholarly / government JSON APIs ──────────────────────────────
    for term in _PUBMED_TERMS:
        jobs.append((lambda t=term: _fetch_pubmed(t),
                     f"PubMed/{term}", "polite"))
    for cat in _ARXIV_CATS:
        jobs.append((lambda c=cat: _fetch_arxiv(c),
                     f"arXiv/{cat}", "polite"))
    for concept in _OPENALEX_CONCEPTS:
        jobs.append((lambda c=concept: _fetch_openalex(c),
                     f"OpenAlex/{concept}", "polite"))
    for query in _S2_QUERIES:
        jobs.append((lambda q=query: _fetch_semantic_scholar(q),
                     f"SemanticScholar/{query}", "polite"))
    jobs.append((_fetch_crossref,          "CrossRef/latest",        "polite"))
    jobs.append((_fetch_nasa_apod,         "NASA/APOD",              "polite"))
    jobs.append((_fetch_federal_register,  "FederalRegister/latest", "polite"))
    jobs.append((_fetch_congress,          "Congress/latest",        "polite"))

    # ── GDELT: domain-scoped queries (time-sliced for volume) ─────────────────
    for cat, query in _GDELT_TECHBIZ:
        jobs.append((lambda q=query, ct=cat: _fetch_gdelt_sliced(q, force_cat=ct),
                     f"GDELT/domain/{cat}", "gdelt"))

    # ── GDELT: focus-region core (country × category), time-sliced ────────────
    _GDELT_CAT_KW = {
        "business": "business OR economy OR market OR stocks",
        "technology": "technology OR software OR AI OR startup",
        "politics": "politics OR election OR government OR parliament",
        "sports": "sports OR cricket OR football OR tennis",
        "science": "science OR research OR space OR study",
        "health": "health OR medicine OR disease OR hospital",
        "entertainment": "entertainment OR film OR music OR celebrity",
        "world": "world OR international OR global",
        "news": "news",
    }
    for cc, cat in _GDELT_CORE:
        kw = _GDELT_CAT_KW.get(cat, cat)
        query = f"({kw}) sourcecountry:{cc}"
        force = cat if cat in _GNEWS_TOPIC_CAT.values() or cat in (
            "world", "business", "technology", "politics", "sports",
            "science", "health", "entertainment") else None
        jobs.append((lambda q=query, ct=force: _fetch_gdelt_sliced(q, force_cat=ct),
                     f"GDELT/{cc}/{cat}", "gdelt"))

    return jobs


# ═══════════════════════════════════════════════════════════════════════════════
# RUN ENGINE
# ═══════════════════════════════════════════════════════════════════════════════

# Map _upsert's per-layer return strings to short labels for the live readout.
# _upsert returns a distinct string per de-dup layer (e.g. "inserted",
# "cache"/"hash"/"semantic", or whatever your news_service uses). We tally EVERY
# returned string under its own name so the breakdown is correct regardless of
# the exact spelling — anything that isn't INSERTED_STATUS counts as a duplicate.
INSERTED_STATUS = "inserted"

# Pretty short tags for known layer names; unknown strings pass through as-is.
_LAYER_TAGS = {
    "inserted":  "new",
    "cache":     "L0·cache",
    "hash":      "L1·hash",
    "exact":     "L1·hash",
    "duplicate": "dup",
    "semantic":  "L2·semantic",
}


def _layer_tag(status):
    return _LAYER_TAGS.get(status, status or "unknown")


# How verbose the live per-feed line is. Env SIGNAL_LOG_EVERY:
#   1  -> print a line for EVERY job as it finishes (most detail)
#   N  -> print one line every N jobs (default 1 = every job)
#   0  -> silent per-job; only the periodic 100-job summary + pass total
def _log_every():
    try:
        return int(_os_rl.getenv("SIGNAL_LOG_EVERY", "1"))
    except ValueError:
        return 1


def _run_pass(session, jobs, pass_name, workers, semantic, seen_keys,
              stagger=0.0, commit_every=300):
    """Execute one pass of jobs concurrently.

    Prints a LIVE line as each feed finishes:
        [FAST  1234/14575] RSS/BBC World            ·  31 rows ·  12 new  19 dup
    and accumulates a per-layer de-dup breakdown for the pass summary.

    Returns (inserted, fetched, dup, layer_counts) where layer_counts is a dict
    of {status_string: count} covering every layer _upsert reported.
    """
    from collections import Counter
    inserted = fetched = dup = errors = 0
    pending = 0
    layer_counts = Counter()
    log_every = _log_every()

    def _runner(job):
        fn, label, _ = job
        try:
            return label, fn(), None
        except Exception as exc:                       # never let one feed kill a pass
            return label, [], exc

    total = len(jobs)
    print(f"\n── PASS: {pass_name}  ({total} jobs, {workers} workers) ──", flush=True)
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = []
        for job in jobs:
            futures.append(pool.submit(_runner, job))
            if stagger:
                time.sleep(stagger)
        done = 0
        for fut in as_completed(futures):
            label, rows, exc = fut.result()
            done += 1
            n_rows = len(rows or [])
            row_new = row_dup = 0
            row_layers = Counter()
            if exc is not None:
                errors += 1
            for r in rows or []:
                fetched += 1
                status = _upsert(session, r, r.get("source", label),
                                 semantic=semantic, seen_keys=seen_keys)
                layer_counts[status] += 1
                row_layers[status] += 1
                if status == INSERTED_STATUS:
                    inserted += 1
                    row_new += 1
                    pending += 1
                else:
                    dup += 1
                    row_dup += 1
                if pending >= commit_every:
                    session.commit()
                    pending = 0

            # ── LIVE per-feed line ───────────────────────────────────────────
            if log_every and (done % log_every == 0 or exc is not None):
                if exc is not None:
                    tag = f"ERR {type(exc).__name__}"
                    print(f"  [{pass_name:<6}{done:>5}/{total}] {label:<40} · {tag}",
                          flush=True)
                else:
                    # compact per-layer breakdown for this feed, e.g.
                    #   (L1·hash 14, L2·semantic 5)
                    brk = " ".join(f"{_layer_tag(k)} {v}"
                                   for k, v in row_layers.items()
                                   if k != INSERTED_STATUS)
                    brk = f"  ({brk})" if brk else ""
                    print(f"  [{pass_name:<6}{done:>5}/{total}] {label:<40} · "
                          f"{n_rows:>3} rows · {row_new:>3} new {row_dup:>3} dup{brk}",
                          flush=True)

            # periodic running total (kept even when per-feed logging is on)
            if done % 100 == 0:
                print(f"   ── running: {done}/{total} jobs · "
                      f"{inserted} new / {fetched} fetched · {dup} dup ──", flush=True)
    if pending:
        session.commit()
    dt = time.time() - t0

    # ── per-layer de-dup breakdown for this pass ─────────────────────────────
    layer_line = "  ".join(
        f"{_layer_tag(k)}={v}"
        for k, v in sorted(layer_counts.items(),
                           key=lambda kv: (kv[0] == INSERTED_STATUS, kv[0]))
    )
    print(f"── {pass_name} done in {dt:.0f}s · "
          f"{inserted} new / {fetched} fetched · {dup} dup · {errors} errs ──",
          flush=True)
    print(f"     layers: {layer_line}", flush=True)
    return inserted, fetched, dup, layer_counts


def run_all(session: Session, since="1d", workers=None,
            gnews_when=None, freshness=None):
    """Top-level entry point. Runs all three passes and records run metadata.

    since      — GDELT lookback hint (env GDELT_HOURS_BACK overrides slice depth).
    workers    — fast-pass worker count (env SIGNAL_WORKERS, default 48).
    gnews_when — Google News search freshness window ('12h','1d',…). If None and
                 `freshness` is set, derived from it.
    freshness  — convenience preset: "latest" (~last 12h), "day" (~24h),
                 "broad" (no GNews when:, deeper GDELT). Overrides gnews_when /
                 GDELT depth defaults when provided.
    """
    if workers is None:
        try:
            workers = int(_os_rl.getenv("SIGNAL_WORKERS", "48"))
        except ValueError:
            workers = 48

    # Freshness presets tune the two freshness levers: GNews when: window and
    # the GDELT slice depth (via env defaults consumed by _gdelt_slice_cfg()).
    if freshness == "latest":
        gnews_when = gnews_when or "12h"
        _os_rl.environ.setdefault("GDELT_HOURS_BACK", "12")
        _os_rl.environ.setdefault("GDELT_FINE_HOURS", "12")
        _os_rl.environ.setdefault("GDELT_COARSE_STEP", "1")
    elif freshness == "day":
        gnews_when = gnews_when or "1d"
        _os_rl.environ.setdefault("GDELT_HOURS_BACK", "24")
        _os_rl.environ.setdefault("GDELT_FINE_HOURS", "6")
        _os_rl.environ.setdefault("GDELT_COARSE_STEP", "3")
    elif freshness == "broad":
        _os_rl.environ.setdefault("GDELT_HOURS_BACK", "48")
        _os_rl.environ.setdefault("GDELT_FINE_HOURS", "6")
        _os_rl.environ.setdefault("GDELT_COARSE_STEP", "6")

    # ── GDELT MAX-VOLUME defaults ─────────────────────────────────────────────
    # With GNews keyword search removed, lean on GDELT for volume. Deepen the
    # slice window so each (country,category) pair returns far more rows. These
    # are read at call time by _gdelt_slice_cfg(); setdefault means an explicit
    # .env value (or a freshness preset above) still wins. NOTE: GDELT_RATE_PER_SEC
    # must be set in .env to take effect (the limiter is built at import time), so
    # it is intentionally not set here.
    _os_rl.environ.setdefault("GDELT_HOURS_BACK", "72")
    _os_rl.environ.setdefault("GDELT_FINE_HOURS", "24")
    _os_rl.environ.setdefault("GDELT_COARSE_STEP", "2")

    semantic  = SemanticDeduper(_parse_dt)
    seen_keys = set()

    jobs = _build_jobs(since=since, gnews_when=gnews_when)
    fast   = [j for j in jobs if j[2] == "fast"]
    polite = [j for j in jobs if j[2] == "polite"]
    gdelt  = [j for j in jobs if j[2] == "gdelt"]

    print(f"\n{'='*70}\nSIGNAL PIPELINE RUN\n{'='*70}", flush=True)
    print(f"feeds(RSS)={len(_RSS_FEEDS)}  total_jobs={len(jobs)}  "
          f"(fast={len(fast)} polite={len(polite)} gdelt={len(gdelt)})", flush=True)
    print(f"workers(fast)={workers}  gnews_when={gnews_when}  "
          f"market_cap={_search_market_cap()}/{len(_GNEWS_SEARCH_MARKETS)}  "
          f"gdelt_slices={len(_gdelt_time_windows(*_gdelt_slice_cfg()))}", flush=True)

    from collections import Counter
    t0 = time.time()
    tot_ins = tot_fet = tot_dup = 0
    tot_layers = Counter()

    # Pass 1 — FAST (high concurrency)
    i, f, d, lc = _run_pass(session, fast, "FAST", workers, semantic, seen_keys)
    tot_ins += i; tot_fet += f; tot_dup += d; tot_layers.update(lc)

    # Pass 2 — POLITE (low concurrency, gentle stagger)
    i, f, d, lc = _run_pass(session, polite, "POLITE", 6, semantic, seen_keys,
                            stagger=0.15)
    tot_ins += i; tot_fet += f; tot_dup += d; tot_layers.update(lc)

    # Pass 3 — GDELT (sliced fetch is paced by _GDELT_LIMITER; more workers so a
    # higher GDELT_RATE_PER_SEC set in .env is actually utilized)
    i, f, d, lc = _run_pass(session, gdelt, "GDELT", 8, semantic, seen_keys,
                            stagger=0.6)
    tot_ins += i; tot_fet += f; tot_dup += d; tot_layers.update(lc)

    dt = time.time() - t0
    try:
        meta = RunMeta(key="last_run")
        meta.ran_at = datetime.now(timezone.utc)
        session.add(meta)
        session.commit()
    except Exception:
        session.rollback()

    print(f"\n{'='*70}\nRUN COMPLETE in {dt/60:.1f} min", flush=True)
    print(f"  inserted : {tot_ins}", flush=True)
    print(f"  fetched  : {tot_fet}", flush=True)
    print(f"  duplicates skipped : {tot_dup}", flush=True)
    # ── de-dup breakdown by layer (across all three passes) ───────────────────
    print(f"  ── de-dup by layer ──", flush=True)
    for k, v in sorted(tot_layers.items(),
                       key=lambda kv: (kv[0] == INSERTED_STATUS, kv[0])):
        pct = (100.0 * v / tot_fet) if tot_fet else 0.0
        print(f"     {_layer_tag(k):<14} {v:>8}  ({pct:4.1f}% of fetched)", flush=True)
    try:
        print(f"  {semantic.summary_line()}", flush=True)
    except Exception:
        pass
    print(f"{'='*70}", flush=True)
    return {"inserted": tot_ins, "fetched": tot_fet, "duplicates": tot_dup,
            "seconds": dt, "jobs": len(jobs), "feeds": len(_RSS_FEEDS)}


if __name__ == "__main__":
    # Manual smoke test (requires a real DB session in production).
    print(f"RSS feeds : {len(_RSS_FEEDS)}")
    _j = _build_jobs()
    from collections import Counter
    _c = Counter(p for _, _, p in _j)
    print(f"total jobs: {len(_j)}  -> {dict(_c)}")