"""semantic_dedup.py — the NLP + ML near-duplicate layer.

WHAT THIS FILE IS FOR (read me first if you're new to NLP/ML)
-------------------------------------------------------------
The older `dedup.py` catches duplicates by HASHING the title/URL/description.
A hash only matches when two strings are byte-for-byte identical after light
cleanup. That misses the most common real-world case in news:

    "Apple unveils new iPhone with AI features"          (Reuters)
    "Apple launches iPhone packed with AI capabilities"  (Times of India)

Same story, different words -> different hash -> the hash layer lets BOTH in.

This module adds a second, smarter pass that compares the *meaning/word-overlap*
of a new article against the ones we already kept this run. It uses two named
techniques, and we keep them clearly separated so you can see which is which:

    NLP  (Natural Language Processing) = preparing human text for a machine:
            lower-casing, stripping punctuation, removing "stopwords" (the,
            and, of...), and splitting into tokens (words). This is the
            `_nlp_normalize` step.

    ML   (Machine Learning) = the math model that turns those cleaned words
            into numbers (TF-IDF vectors) and measures how similar two pieces
            of text are (cosine similarity), then makes a yes/no duplicate
            decision against a learned threshold. This is `TfidfVectorizer`
            + `cosine_similarity` from scikit-learn.

HONEST LIMIT (worth knowing): TF-IDF compares the WORDS two texts share. It
reliably catches syndication and rewrites that reuse keywords (Reuters copy
reprinted by 5 outlets, lightly-edited headlines). It does NOT catch a total
synonym rewrite that shares almost no words ("unveils a phone with AI features"
vs "launches a handset with smart capabilities") — that needs sentence-embedding
models, which are heavier and/or paid, and you asked for zero cost. We therefore
tune the threshold to be SAFE: high enough that we never merge two genuinely
different stories (a false-merge silently hides real news, the worst outcome),
accepting that a rare heavy-rewrite may slip through to be caught by analysis.

FLOW (matches the order you asked for: fetch -> dedup(NLP) -> ui/db):
    fetch  ->  hash dedup (dedup.py)  ->  THIS semantic NLP/ML pass  ->  DB/UI

Set DEDUP_DEBUG=1 in the environment (or .env) to turn on the loud, step-by-step
teaching logs. Leave it off in production for quiet, fast runs.
"""
import os
import re
import time

# ── scikit-learn is the ML engine. Import defensively so the app still runs
#    (falling back to hash-only dedup) if the library somehow isn't installed.
try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
    _SKLEARN_OK = True
except ImportError:  # pragma: no cover
    _SKLEARN_OK = False


# ── DEBUG toggle ─────────────────────────────────────────────────────────────
# Flip on with DEDUP_DEBUG=1 in your .env. When ON you get a full narration of
# every NLP and ML step (great while learning). When OFF, near-silent + faster.
def _debug_on() -> bool:
    return os.getenv("DEDUP_DEBUG", "0").strip().lower() in ("1", "true", "yes", "on")


def _log(msg: str) -> None:
    """Print a teaching line, but only when DEDUP_DEBUG is on."""
    if _debug_on():
        print(msg)


# ── tuning knobs (override in .env without touching code) ────────────────────
# Cosine similarity ranges 0.0 (nothing in common) .. 1.0 (identical wording).
# 0.55 is a sane news default for the headline+blurb text we compare: it catches
# rewrites/syndication (which share many keywords even when phrased differently),
# while rarely merging two genuinely different stories. News text is short, so
# scores run lower than on full articles — hence a mid-range threshold, not 0.8+.
# Lower = stricter "no duplicates" (more get flagged); higher = more lenient.
def _threshold() -> float:
    try:
        return float(os.getenv("DEDUP_SIM_THRESHOLD", "0.55"))
    except ValueError:
        return 0.55


# Only compare stories published within this many hours of each other. Two
# articles with similar words days apart are usually different events, so the
# time gate is what stops "two unrelated floods" from being merged.
def _time_window_hours() -> float:
    try:
        return float(os.getenv("DEDUP_TIME_WINDOW_HOURS", "72"))
    except ValueError:
        return 72.0


# Only compare a new article against the most-recent N kept docs, not the whole
# run. This keeps the pass FAST (linear instead of quadratic) on big pulls: at
# news scale, a duplicate almost always arrives close behind its twin, so the
# recent window catches it without re-scanning thousands of older stories.
#
# PERFORMANCE: the vectorizer re-fits over this window on EVERY article, so this
# value is the dominant cost knob for the semantic layer. 200 is plenty — a
# rewrite/syndication of a story almost always lands within the last couple
# hundred kept docs of the same run — and roughly halves the per-article cost vs
# the old 400. Override with DEDUP_MAX_COMPARE; set DEDUP_DISABLE=1 to skip the
# semantic layer entirely for the fastest possible pull (hash + cache only).
def _max_compare() -> int:
    try:
        return int(os.getenv("DEDUP_MAX_COMPARE", "200"))
    except ValueError:
        return 200


def _semantic_disabled() -> bool:
    return os.getenv("DEDUP_DISABLE", "0").strip().lower() in ("1", "true", "yes", "on")


# ── NLP STEP: text normalization ─────────────────────────────────────────────
# A small, dependency-free English stopword list. Stopwords are extremely common
# words that carry little meaning; removing them makes the ML similarity focus on
# the words that actually identify a story (names, places, events).
_STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "of", "at", "by", "for", "with",
    "about", "against", "between", "into", "through", "during", "to", "from",
    "in", "on", "off", "over", "under", "again", "then", "once", "here", "there",
    "all", "any", "both", "each", "few", "more", "most", "other", "some", "such",
    "no", "nor", "not", "only", "own", "same", "so", "than", "too", "very", "s",
    "t", "can", "will", "just", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "as", "this", "that", "these",
    "those", "it", "its", "he", "she", "they", "them", "his", "her", "their",
    "you", "your", "we", "our", "us", "i", "me", "my", "new", "says", "say",
}

_WORD_RE = re.compile(r"[a-z0-9]+")


def _nlp_normalize(text: str) -> str:
    """NLP preprocessing: lowercase -> tokenize into words -> drop stopwords and
    1-char tokens -> rejoin. This is the 'clean the text for the machine' step.

    Example:
        "Apple Unveils the NEW iPhone, with AI!"  ->  "apple unveils iphone ai"
    """
    if not text:
        return ""
    tokens = _WORD_RE.findall(text.lower())
    kept = [w for w in tokens if w not in _STOPWORDS and len(w) > 1]
    return " ".join(kept)


def _parse_hours_ago(published_at, ref_epoch, parse_dt):
    """Return the absolute hour-gap between an article's publish time and a
    reference time. Used by the time gate. parse_dt is injected to avoid a
    circular import with news_service."""
    if not published_at:
        return None
    dt = parse_dt(published_at)
    if dt is None:
        return None
    try:
        return abs(ref_epoch - dt.timestamp()) / 3600.0
    except (OverflowError, OSError, ValueError):
        return None


class SemanticDeduper:
    """Holds the articles kept SO FAR this run and decides whether each new
    candidate is a semantic near-duplicate of one of them.

    Designed to be created once per pull run and fed candidates one at a time,
    AFTER the hash dedup has already passed them. It keeps the cleaned text of
    everything it has accepted, so each new candidate is checked against the
    growing set (this is the 'online / streaming' clustering idea, kept simple).
    """

    def __init__(self, parse_dt):
        self._parse_dt = parse_dt          # news_service._parse_dt, injected
        self._docs = []                    # NLP-cleaned text of kept articles
        self._titles = []                  # original titles (for debug lines)
        self._times = []                   # publish epoch (or None) per kept doc
        self.enabled = _SKLEARN_OK and not _semantic_disabled()
        self.threshold = _threshold()
        self.window_h = _time_window_hours()
        self.max_compare = _max_compare()
        # run counters surfaced in the pipeline summary
        self.checked = 0
        self.flagged = 0
        if not _SKLEARN_OK:
            print("[dedup/ML] WARNING: scikit-learn not available — semantic "
                  "layer is OFF; falling back to hash-only dedup.")
        else:
            _log(f"[dedup/ML] semantic layer ON  |  model=TF-IDF + cosine  "
                 f"|  threshold={self.threshold}  time_window={self.window_h}h  "
                 f"max_compare={self.max_compare}")

    def _epoch(self, published_at):
        dt = self._parse_dt(published_at)
        if dt is None:
            return None
        try:
            return dt.timestamp()
        except (OverflowError, OSError, ValueError):
            return None

    def is_duplicate(self, title: str, description: str, published_at) -> bool:
        """THE DECISION. Returns True if this article is a semantic near-dupe of
        something already kept this run.

        Steps (each labeled NLP or ML in the logs):
          1. NLP  — clean the candidate's title+description into keyword text.
          2. (gate) if we have nothing to compare against yet, keep it.
          3. ML   — vectorize candidate + all kept docs with TF-IDF, then take
                    cosine similarity of the candidate against every kept doc.
          4. (gate) ignore matches outside the time window.
          5. ML   — if the best in-window similarity >= threshold, it's a dupe.
        """
        if not self.enabled:
            return False  # library missing -> never block here; hash layer ruled

        self.checked += 1
        cand_raw = f"{title or ''} {description or ''}".strip()

        # ── 1) NLP: normalize the candidate ──────────────────────────────────
        cand_clean = _nlp_normalize(cand_raw)
        _log(f"[dedup/NLP] candidate cleaned: \"{(title or '')[:60]}\" "
             f"-> tokens: \"{cand_clean[:80]}\"")

        # Too little signal to judge -> let the hash layer's verdict stand (keep).
        if len(cand_clean.split()) < 3:
            _log("[dedup/NLP] too few tokens to compare — accepting (kept).")
            self._accept(cand_clean, title, published_at)
            return False

        # ── 2) nothing kept yet this run -> first doc always kept ────────────
        if not self._docs:
            _log("[dedup/ML] no prior docs this run — accepting first (kept).")
            self._accept(cand_clean, title, published_at)
            return False

        # ── 3) ML: TF-IDF vectorize (recent kept docs + candidate), cosine sim
        # Only compare against the most-recent `max_compare` kept docs. This is
        # what turns an O(n^2) run into a near-linear one on large pulls; the
        # offset maps a window index back to the real position in our lists.
        offset = max(0, len(self._docs) - self.max_compare)
        recent_docs = self._docs[offset:]
        corpus = recent_docs + [cand_clean]
        try:
            # unigrams + bigrams capture short phrases ("artificial intelligence")
            # not just lone words; sublinear_tf dampens repeated-word inflation.
            vec = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)
            matrix = vec.fit_transform(corpus)          # ML: text -> numbers
            # last row is the candidate; compare it to all earlier rows
            sims = cosine_similarity(matrix[-1], matrix[:-1])[0]  # ML: similarity
        except ValueError:
            # empty vocabulary etc. — can't compare, so keep.
            _log("[dedup/ML] vectorizer found no usable vocabulary — accepting.")
            self._accept(cand_clean, title, published_at)
            return False

        # ── 4) time gate + 5) threshold decision ─────────────────────────────
        cand_epoch = self._epoch(published_at)
        best_sim = 0.0
        best_idx = -1
        for win_idx, sim in enumerate(sims):
            real_idx = offset + win_idx   # position in the full kept-doc lists
            # time gate: skip a high-similarity hit if the two stories are far
            # apart in time (likely different events that happen to share words).
            if cand_epoch is not None and self._times[real_idx] is not None:
                gap_h = abs(cand_epoch - self._times[real_idx]) / 3600.0
                if gap_h > self.window_h:
                    continue
            if sim > best_sim:
                best_sim = sim
                best_idx = real_idx

        if best_idx >= 0 and best_sim >= self.threshold:
            self.flagged += 1
            _log(f"[dedup/ML] DUPLICATE  sim={best_sim:.3f} >= {self.threshold} "
                 f"| new=\"{(title or '')[:50]}\" "
                 f"~ kept=\"{(self._titles[best_idx] or '')[:50]}\"")
            return True

        _log(f"[dedup/ML] unique     best_sim={best_sim:.3f} < {self.threshold} "
             f"— accepting (kept).")
        self._accept(cand_clean, title, published_at)
        return False

    def _accept(self, cand_clean: str, title: str, published_at) -> None:
        """Remember an accepted article so later candidates are compared to it."""
        self._docs.append(cand_clean)
        self._titles.append(title or "")
        self._times.append(self._epoch(published_at))

    def summary_line(self) -> str:
        return (f"semantic NLP/ML pass: checked={self.checked} "
                f"flagged_as_duplicate={self.flagged} "
                f"kept={self.checked - self.flagged}")
