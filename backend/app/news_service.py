"""News fetching service — pulls N articles per category from the active provider.

No company list. Every category in config.DEFAULT_CATEGORIES is fetched; articles
are upserted by URL. Analysis fields and analyzed_at are never touched here.
"""
import time
from datetime import datetime, date

from sqlmodel import Session, select
from sqlalchemy import or_
from .dedup import normalize_url

from . import config
from .models import Article, RunMeta
from .dedup import make_dedup_key, make_content_key, make_fuzzy_title_key, normalize_url


def _parse_dt(raw):
    """Parse a published date from any of our sources into a tz-aware datetime:
      - ISO 8601            '2026-06-10T12:00:00+00:00'
      - RFC-822 (RSS)       'Mon, 09 Jun 2026 10:00:00 GMT'  (Google News, most RSS)
      - GDELT seendate      '20260610T120000Z'
    Returns None only if nothing parses."""
    if not raw:
        return None
    s = str(raw).strip()
    # 1) ISO 8601
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        pass
    # 2) RFC-822 (standard RSS/email date) — what Google News & most feeds use
    try:
        from email.utils import parsedate_to_datetime
        dt = parsedate_to_datetime(s)
        if dt is not None:
            return dt
    except (ValueError, TypeError):
        pass
    # 3) GDELT seendate: YYYYMMDDTHHMMSSZ
    try:
        from datetime import timezone
        return datetime.strptime(s, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    return None


def _last_fetch_age_hours(session: Session):
    row = session.get(RunMeta, "fetch")
    if not row:
        return None
    return (datetime.utcnow() - row.ran_at).total_seconds() / 3600


def is_cache_fresh(session: Session, max_age_hours: float) -> bool:
    age = _last_fetch_age_hours(session)
    return age is not None and age < max_age_hours


def _upsert(session: Session, normalized: dict, provider_name: str = "",
            semantic=None, seen_keys: set = None) -> str:
    """Insert or update an article with cross-provider de-duplication.

    Returns one of: "inserted" (new row), "updated" (same row, same provider's
    URL refreshed), or "duplicate" (same story already exists — skipped,
    first-provider-wins).

    De-duplication runs in TWO ordered layers (this matches the fetch -> dedup
    -> db/ui flow):

      LAYER 1 — HASH dedup (this function, the existing logic): exact title /
                description / URL matches via SHA1 keys. Cheap and certain.

      LAYER 2 — SEMANTIC NLP/ML dedup (semantic_dedup.SemanticDeduper, passed in
                as `semantic`): catches the SAME story written in DIFFERENT words
                (rewrites, syndication) that the hash layer can't see. Only runs
                for genuinely-new rows that survived Layer 1, so we never waste
                ML work on stories we already know are dupes.

    Pass a shared `SemanticDeduper` via `semantic=` to enable Layer 2; leave it
    None to keep the classic hash-only behaviour (used by legacy callers/tests).

    PERFORMANCE: pass a shared `seen_keys` set to enable an in-RUN key cache.
    A high-volume pull fetches the same story dozens of times; without a cache
    every repeat costs two DB SELECTs. The cache lets us recognise a key we've
    already inserted/seen THIS run and skip the round-trips entirely. It only
    ever SHORT-CIRCUITS to "duplicate" (never causes a false insert), so it's
    always safe to enable.
    """
    url = normalized.get(url_key := "url")
    title = normalized.get("title", "") or ""
    description = normalized.get("description", "") or ""
    if not url:
        return "duplicate"

    dedup_key = make_dedup_key(title, url)
    content_key = make_content_key(description)
    # Fuzzy title key: catches reordered / lightly-reworded headlines at the hash
    # layer (cheap) so they don't fall through to the expensive semantic pass.
    fuzzy_key = make_fuzzy_title_key(title)

    # ── LAYER 0: in-run key cache (fast path, no DB) ─────────────────────────
    # If we've already handled this exact dedup_key / content_key / fuzzy_key /
    # url during this run, it's a duplicate — return without querying Postgres.
    if seen_keys is not None:
        if dedup_key in seen_keys or url in seen_keys or (
                content_key and content_key in seen_keys) or (
                fuzzy_key and fuzzy_key in seen_keys):
            return "duplicate"

    # ── LAYER 1: HASH dedup ──────────────────────────────────────────────────
    # 1) same story already present by TITLE, DESCRIPTION, or FUZZY title —
    #    possibly from another provider, or re-syndicated under a tweaked
    #    headline/blurb. Any of those matching is enough to skip.
    conds = [Article.dedup_key == dedup_key]
    if content_key:
        conds.append(Article.content_key == content_key)
    if fuzzy_key:
        conds.append(Article.fuzzy_key == fuzzy_key)
    existing = session.exec(select(Article).where(or_(*conds))).first()
    if existing:
        # first provider wins: do not overwrite content or provenance.
        # only refresh fetched_at so freshness tracking stays accurate.
        existing.fetched_at = datetime.utcnow()
        if seen_keys is not None:
            seen_keys.add(dedup_key)
            if content_key:
                seen_keys.add(content_key)
            if fuzzy_key:
                seen_keys.add(fuzzy_key)
        if not existing.content_key and content_key:  # backfill on legacy rows
            existing.content_key = content_key
        if not existing.fuzzy_key and fuzzy_key:
            existing.fuzzy_key = fuzzy_key
        session.add(existing)
        return "duplicate"

    # 2) exact same URL already present (same provider re-fetch) — refresh raw fields
    existing = session.exec(select(Article).where(Article.url == url)).first()
    if existing:
        existing.title = title
        existing.source = normalized.get("source", "") or ""
        existing.description = description
        existing.published_at = _parse_dt(normalized.get("published_at"))
        existing.category = normalized.get("category", "general") or "general"
        existing.fetched_at = datetime.utcnow()
        if not existing.dedup_key:        # backfill key on legacy rows
            existing.dedup_key = dedup_key
        if not existing.content_key and content_key:
            existing.content_key = content_key
        session.add(existing)
        if seen_keys is not None:
            seen_keys.update({dedup_key, url})
            if content_key:
                seen_keys.add(content_key)
        return "updated"

    # ── LAYER 2: SEMANTIC NLP/ML dedup ───────────────────────────────────────
    # The story is new to the HASH layer. Before we commit it, ask the semantic
    # deduper whether it's the SAME event as something already kept this run but
    # written in different words (e.g. Reuters vs Times of India rewrites). This
    # is the NLP (clean text) + ML (TF-IDF + cosine similarity) pass.
    if semantic is not None and semantic.is_duplicate(title, description,
                                                      normalized.get("published_at")):
        return "duplicate"

    # 3) genuinely new story (passed BOTH the hash and semantic layers)
    if seen_keys is not None:
        seen_keys.update({dedup_key, url})
        if content_key:
            seen_keys.add(content_key)
        if fuzzy_key:
            seen_keys.add(fuzzy_key)
    session.add(Article(
        url=url,
        dedup_key=dedup_key,
        content_key=content_key or None,
        fuzzy_key=fuzzy_key or None,
        source_provider=provider_name or None,
        title=title,
        source=normalized.get("source", "") or "",
        canonical_url=normalize_url(url),
        content_hash=content_key or None,  # same value
        description=description,
        published_at=_parse_dt(normalized.get("published_at")),
        category=normalized.get("category", "general") or "general",
        # NEW: region tagged at pull time (Indian | International). Falls back to
        # "Unknown" only if the pipeline didn't provide one (legacy callers).
        news_region=normalized.get("news_region") or "Unknown",
        language=normalized.get("language") or None,
        fetched_at=datetime.utcnow(),
    ))
    return "inserted"


def get_news(session: Session, categories=None, limit_per_category: int = None,
             force_refresh: bool = True,
             date_from: "date | None" = None,
             date_to: "date | None" = None) -> dict:
    """Fetch `limit_per_category` articles for each category and persist.

    If date_from/date_to are given, only articles published within that inclusive
    range are kept (filtering is client-side for the newsdata `/latest` endpoint).

    Defaults (from config) target the app's goal: top 10 latest business articles
    published from config.DATE_FROM through today (UTC). force_refresh defaults to
    True so a scoped date fetch is never silently skipped by the cache.
    """
    categories = categories if categories is not None else [config.ANALYZE_CATEGORY]
    if limit_per_category is None:
        limit_per_category = config.FETCH_LIMIT
    if date_from is None:
        date_from = config.DATE_FROM
    if date_to is None:
        date_to = config.date_to_today()

    if not force_refresh and is_cache_fresh(session, config.CACHE_MAX_AGE_HOURS):
        return {"skipped": True, "reason": "cache fresh"}

    from .providers import get_provider  # legacy path; signal_pipeline is primary
    provider = get_provider()
    provider_name = provider.name
    counts = {"by_category": {}, "inserted": 0, "fetched": 0, "duplicates": 0}

    for category in categories:
        try:
            arts = provider.fetch(query="", limit=limit_per_category,
                                  category=category,
                                  date_from=date_from, date_to=date_to)
            results = [_upsert(session, a, provider_name) for a in arts]
            new = sum(1 for r in results if r == "inserted")
            dupes = sum(1 for r in results if r == "duplicate")
            counts["by_category"][category] = len(arts)
            counts["inserted"] += new
            counts["duplicates"] += dupes
            counts["fetched"] += len(arts)
        except Exception as exc:  # noqa: BLE001
            print(f"Failed category {category}: {exc}")
            counts["by_category"][category] = 0
        time.sleep(1)  # be polite to the API / respect free-tier rate

    meta = session.get(RunMeta, "fetch") or RunMeta(key="fetch")
    meta.ran_at = datetime.utcnow()
    session.add(meta)
    session.commit()
    return counts


def fetch_from_all_providers(session: Session, categories=None,
                             limit_per_category: int = None,
                             date_from: "date | None" = None,
                             date_to: "date | None" = None) -> dict:
    """Pull from EVERY configured provider in priority order, deduplicating
    across them as we go (first provider to bring a story wins).

    This is what the "Pull News" button calls (via /api/refresh). It commits
    once at the end and returns a per-provider summary.
    """
    from .providers import get_all_providers

    categories = categories if categories is not None else list(config.DEFAULT_CATEGORIES)
    if limit_per_category is None:
        limit_per_category = config.FETCH_LIMIT
    if date_from is None:
        date_from = config.DATE_FROM
    if date_to is None:
        date_to = config.date_to_today()

    providers = get_all_providers()
    summary = {
        "providers": [p.name for p in providers],
        "inserted": 0, "duplicates": 0, "fetched": 0,
        "by_provider": {},
    }

    for provider in providers:
        print(f"[multi-fetch] → fetching from {provider.name.upper()} ...")
        p_stats = {"inserted": 0, "duplicates": 0, "fetched": 0,
                   "errors": 0, "credits_spent": 0, "budget_hit": False}
        # per-run credit budget for this provider's free tier
        budget = config.provider_limit(provider.name, "daily_credits", 9999)
        per_req = config.provider_limit(provider.name, "articles_per_request", 10)
        # per-provider article cap per category — RSS pulls deeper (it's free),
        # everyone else uses the shared limit_per_category.
        prov_limit = config.provider_limit(provider.name, "fetch_limit", 0) or limit_per_category

        for category in categories:
            # estimate credits this category fetch will cost; stop if over budget
            est_pages = config.provider_limit(provider.name, "max_pages", 1)
            if p_stats["credits_spent"] + est_pages > budget:
                p_stats["budget_hit"] = True
                print(f"[multi-fetch] {provider.name}: daily budget ({budget} "
                      f"credits) reached — skipping remaining categories")
                break
            try:
                arts = provider.fetch(query="", limit=prov_limit,
                                      category=category,
                                      date_from=date_from, date_to=date_to)
                # count credits actually consumed (roughly pages used)
                spent = max(1, -(-len(arts) // per_req))  # ceil(articles/per_req)
                p_stats["credits_spent"] += spent
                for a in arts:
                    r = _upsert(session, a, provider.name)
                    p_stats["fetched"] += 1
                    if r == "inserted":
                        p_stats["inserted"] += 1
                    elif r == "duplicate":
                        p_stats["duplicates"] += 1
            except Exception as exc:  # noqa: BLE001
                p_stats["errors"] += 1
                print(f"[multi-fetch] {provider.name}/{category} failed: {exc}")
            time.sleep(1)  # respect free-tier rate limits
        summary["by_provider"][provider.name] = p_stats
        summary["inserted"] += p_stats["inserted"]
        summary["duplicates"] += p_stats["duplicates"]
        summary["fetched"] += p_stats["fetched"]
        # ── per-provider result line (shows in the terminal) ──
        print(f"[multi-fetch] ✓ {provider.name.upper():10} "
              f"fetched={p_stats['fetched']:3}  "
              f"new={p_stats['inserted']:3}  "
              f"duplicates={p_stats['duplicates']:3}  "
              f"errors={p_stats['errors']}  "
              f"credits~{p_stats['credits_spent']}"
              + ("  [budget reached]" if p_stats["budget_hit"] else ""))

    meta = session.get(RunMeta, "fetch") or RunMeta(key="fetch")
    meta.ran_at = datetime.utcnow()
    session.add(meta)
    session.commit()
    print("[multi-fetch] " + "=" * 50)
    print(f"[multi-fetch] TOTAL: {summary['inserted']} new, "
          f"{summary['duplicates']} duplicates skipped, "
          f"{summary['fetched']} fetched across "
          f"{len(providers)} provider(s): {', '.join(summary['providers'])}")
    print("[multi-fetch] " + "=" * 50)
    return summary
