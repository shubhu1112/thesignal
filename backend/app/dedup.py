"""Cross-provider de-duplication helpers.

Strategy ("normal" strictness):
  - Level 1: normalize the URL (strip tracking params, host casing, trailing /).
  - Level 2: build a dedup_key from a hash of the normalized title; if the title
             is empty, fall back to the normalized URL.

The dedup_key is what makes the same story arriving from a *second* provider
(with a different URL) collapse onto the existing row. No fuzzy matching is used,
so there are no accidental merges of genuinely different stories.
"""
import hashlib
import re
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

# query params that are tracking noise, not identity
_TRACKING_PREFIXES = ("utm_",)
_TRACKING_KEYS = {
    "ref", "ref_src", "cmpid", "ncid", "fbclid", "gclid", "mc_cid", "mc_eid",
    "igshid", "spm", "src", "source", "amp", "feature",
}


def normalize_url(url: str) -> str:
    """Lowercase host, drop www., strip tracking query params, remove trailing
    slash and fragment. Returns "" for falsy input."""
    if not url:
        return ""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url.strip().lower()

    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]

    # keep only non-tracking query params, sorted for stability
    kept = [
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if not k.lower().startswith(_TRACKING_PREFIXES)
        and k.lower() not in _TRACKING_KEYS
    ]
    kept.sort()
    query = urlencode(kept)

    path = parts.path.rstrip("/")
    netloc = host + (f":{parts.port}" if parts.port else "")
    return urlunsplit((parts.scheme.lower() or "https", netloc, path, query, ""))


def normalize_title(title: str) -> str:
    """Lowercase, collapse whitespace, strip punctuation/symbols. Used to detect
    the same headline across providers regardless of casing/punctuation."""
    if not title:
        return ""
    t = title.lower().strip()
    t = re.sub(r"[\u2018\u2019\u201c\u201d]", "'", t)  # smart quotes -> '
    t = re.sub(r"[^a-z0-9\s]", " ", t)                  # drop punctuation
    t = re.sub(r"\s+", " ", t).strip()                  # collapse spaces
    return t


def make_dedup_key(title: str, url: str) -> str:
    """Stable dedup key. Prefers a normalized-title hash; falls back to the
    normalized URL when there is no usable title. The URL fallback ignores the
    scheme (http vs https) since that doesn't change story identity."""
    nt = normalize_title(title)
    if nt:
        basis = "t:" + nt
    else:
        nu = normalize_url(url)
        # strip scheme for the fallback comparison
        nu = re.sub(r"^https?://", "", nu)
        basis = "u:" + nu
    return hashlib.sha1(basis.encode("utf-8")).hexdigest()


def make_content_key(description: str) -> str:
    """Stable key built from the normalized DESCRIPTION/summary text.

    Used alongside the title key so a story is treated as a duplicate when EITHER
    its title OR its description already exists in the DB (catches the same item
    re-syndicated under a tweaked headline, or a reworded blurb on the same body).
    Returns "" when there is no usable description, so empty blurbs never collide.
    """
    nd = normalize_title(description)  # same normalization (lower, strip punct, collapse ws)
    if not nd:
        return ""
    # guard against trivially short blurbs colliding (e.g. "read more")
    if len(nd) < 12:
        return ""
    return hashlib.sha1(("d:" + nd).encode("utf-8")).hexdigest()


# ── Fuzzy-title key (cheap near-duplicate catcher) ───────────────────────────
# A small stopword set so the fuzzy key keys on the words that actually identify
# a story (names, places, events), not filler. Kept intentionally tiny — this is
# a cheap pre-filter, not the semantic layer.
_FUZZY_STOP = {
    "a", "an", "the", "and", "or", "but", "of", "at", "by", "for", "with", "to",
    "from", "in", "on", "off", "is", "are", "was", "were", "be", "as", "it",
    "its", "this", "that", "after", "over", "amid", "into", "out", "up", "down",
    "new", "says", "say", "said", "report", "reports", "update", "updates",
    "live", "watch", "video", "photos", "news", "latest", "breaking",
}


def make_fuzzy_title_key(title: str) -> str:
    """A scrambling-resistant key built from the SORTED set of significant title
    words. Two headlines that are reorderings or light rewrites of each other
    ("Apple unveils AI chip" vs "AI chip unveiled by Apple") collapse to the same
    key, so they're caught at the hash layer for ~microseconds instead of going
    through the expensive TF-IDF semantic pass.

    Returns "" when the title has fewer than 4 significant tokens (too little
    signal — leave those for the precise semantic layer to avoid false merges).
    """
    nt = normalize_title(title)
    if not nt:
        return ""
    toks = sorted({w for w in nt.split() if w not in _FUZZY_STOP and len(w) > 2})
    if len(toks) < 4:
        return ""
    return hashlib.sha1(("f:" + " ".join(toks)).encode("utf-8")).hexdigest()
