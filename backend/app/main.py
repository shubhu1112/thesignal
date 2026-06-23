"""FastAPI backend — NewsData + Groq analysis, Postgres-backed, with passwordless
email-OTP auth and subscription tiers.

Public:   /api/health, /api/plans
Auth:     /api/auth/request-otp, /api/auth/verify-otp, /api/auth/me
Content:  /api/by-category, /api/by-subcategory, /api/articles, /api/stats, /api/meta
Actions:  /api/refresh, /api/analyze   (require login; gated by plan)
Account:  /api/subscribe              (free immediate; paid -> placeholder)
"""
from contextlib import asynccontextmanager
from datetime import datetime, date, timedelta, timezone
from typing import List, Optional

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, EmailStr
from sqlmodel import Session, select, delete
from sqlalchemy import func, desc as sa_desc

from . import config, news_service, analysis_service, auth, markets_service, analytics_service
from . import signal_pipeline
from . import watchlist_service, digest_service
from .db import create_db_and_tables, get_session
from .models import Article, RunMeta, User


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_db_and_tables()
    yield


app = FastAPI(title="AI News Analyzer API", version="5.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"],
                   allow_methods=["*"], allow_headers=["*"])


# ── serializers ──────────────────────────────────────────────────────────────
def _row(a: Article) -> dict:
    return {
        "id": a.id,
        "analyzed": bool(a.analyzed),
        "title": a.title or "", "source": a.source or "", "url": a.url or "",
        "description": a.description or "", "category": a.category or "general",
        "sub_category": a.sub_category or "", "summary": a.summary or "No analysis",
        "news_region": a.news_region or "Unknown",
        "language": a.language or "",
        "sentiment": a.sentiment or "unknown",
        "sentiment_score": a.sentiment_score if a.sentiment_score is not None else 0.0,
        "impact": a.impact or "unknown", "risk": a.risk or "",
        "impact_reason": a.impact_reason or "", "risk_reason": a.risk_reason or "", 
        "risk_level": a.risk_level or "unknown",
        "stock_direction": a.stock_direction or "Neutral",
        "stock_reasoning": a.stock_reasoning or "", "insight": a.insight or "",
        "key_topics": a.key_topics or [],
        "published_at": a.published_at.isoformat() if a.published_at else "",
        "fetched_at": a.fetched_at.isoformat() if a.fetched_at else "",
        "analyzed_at": a.analyzed_at.isoformat() if a.analyzed_at else "",
        "key_topics": a.key_topics or [],
        "companies": a.companies or [],
        "company_info": a.company_info or [],
        "title_hi": a.title_hi or "",
        "summary_hi": a.summary_hi or "",
        "insight_hi": a.insight_hi or "",
        "risk_hi": a.risk_hi or "",
        "impact_reason_hi": a.impact_reason_hi or "",
        "risk_reason_hi": a.risk_reason_hi or "",
        "stock_reasoning_hi": a.stock_reasoning_hi or "",
    }


def _row_lite(a: Article) -> dict:
    """Slim serializer for FEED/LIST views. Omits the heavy fields the feed never
    renders (full reasoning text, company_info objects, all _hi translations),
    cutting the /api/by-subcategory payload by ~60-70%. The article detail modal
    fetches the full row via /api/article/{id} when opened."""
    return {
        "id": a.id,
        "analyzed": bool(a.analyzed),
        "title": a.title or "", "source": a.source or "", "url": a.url or "",
        "description": a.description or "", "category": a.category or "general",
        "sub_category": a.sub_category or "",
        "summary": a.summary or "No analysis",
        "news_region": a.news_region or "Unknown",
        "language": a.language or "",
        "sentiment": a.sentiment or "unknown",
        "sentiment_score": a.sentiment_score if a.sentiment_score is not None else 0.0,
        "impact": a.impact or "unknown",
        "risk_level": a.risk_level or "unknown",
        "stock_direction": a.stock_direction or "Neutral",
        "key_topics": a.key_topics or [],
        "companies": a.companies or [],
        "published_at": a.published_at.isoformat() if a.published_at else "",
    }


def _query(session: Session, categories: Optional[List[str]],
           limit: int = 2000) -> List[Article]:
    """Newest-first article query, BOUNDED by default.

    At scale (5L+ rows) an unbounded SELECT * serialized to JSON is what made the
    dashboard crawl. Endpoints that render a feed never need the whole table, so
    we cap to the newest `limit` rows ordered by published_at. Pass limit=None
    only for internal callers that truly need everything (none currently do).
    """
    stmt = select(Article)
    if categories:
        stmt = stmt.where(Article.category.in_(categories))
    stmt = stmt.order_by(Article.published_at.desc().nullslast())
    if limit:
        stmt = stmt.limit(limit)
    return session.exec(stmt).all()


# ── schemas ──────────────────────────────────────────────────────────────────
class RequestOtp(BaseModel):
    email: EmailStr


class VerifyOtp(BaseModel):
    email: EmailStr
    code: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(BaseModel):
    email: str
    full_name: Optional[str]
    plan: str
    is_verified: bool
    is_admin: bool = False


class SubscribeRequest(BaseModel):
    plan: str


class RefreshRequest(BaseModel):
    categories: Optional[List[str]] = None
    limit: Optional[int] = None
    force: bool = True


# ── public ───────────────────────────────────────────────────────────────────
@app.get("/api/health")
def health():
    return {"status": "ok", "provider": config.NEWS_PROVIDER}

@app.get("/api/markets")
def markets():
    """Cached market quotes for the ticker. Public (no auth)."""
    return {"markets": markets_service.get_markets()}


@app.get("/api/plans")
def plans():
    return {"plans": config.PLANS, "default": config.DEFAULT_PLAN,
            "subcategories": config.SUBCATEGORIES}


# ── auth ─────────────────────────────────────────────────────────────────────
@app.post("/api/auth/request-otp")
def request_otp(req: RequestOtp, session: Session = Depends(get_session)):
    auth.issue_otp(session, req.email)
    return {"status": "sent", "email": req.email,
            "expires_in_minutes": config.OTP_EXPIRE_MINUTES}


@app.post("/api/auth/verify-otp", response_model=TokenResponse)
def verify_otp(req: VerifyOtp, session: Session = Depends(get_session)):
    user = auth.verify_otp(session, req.email, req.code)
    return TokenResponse(access_token=auth.create_access_token(user.email))


@app.get("/api/auth/me", response_model=UserOut)
def me(current: User = Depends(auth.get_current_user)):
    return UserOut(email=current.email, full_name=current.full_name,
                   plan=current.plan, is_verified=current.is_verified,
                   is_admin=current.is_admin)


# ── subscription (payment placeholder for paid plans) ────────────────────────
@app.post("/api/subscribe")
def subscribe(req: SubscribeRequest,
              current: User = Depends(auth.get_current_user),
              session: Session = Depends(get_session)):
    if req.plan not in config.PLANS:
        raise HTTPException(status_code=400, detail="Unknown plan")
    if config.PLANS[req.plan]["price_usd"] > 0:
        # PAYMENT PLACEHOLDER: integrate Stripe/Razorpay checkout here, then
        # upgrade the user only after your webhook confirms payment.
        return {"status": "payment_required", "plan": req.plan,
                "message": "Complete checkout to activate this plan."}
    current.plan = req.plan
    session.add(current)
    session.commit()
    return {"status": "active", "plan": current.plan}


# ── content (read) ───────────────────────────────────────────────────────────
@app.get("/api/categories")
def categories(session: Session = Depends(get_session)):
    rows = session.exec(select(Article.category).distinct()).all()
    return {"categories": sorted(c for c in rows if c)}

@app.get("/api/companies")
def companies_list(session: Session = Depends(get_session)):
    """Distinct companies with merged metadata for filtering + hover cards.

    Companies only exist on ANALYZED rows (the LLM populates them), so we scan
    just those — and only the columns we need — instead of loading every article
    in the table. Bounded to the newest ANALYZED rows so this stays fast at scale.
    """
    SCAN_CAP = 5000     # newest analyzed rows to aggregate companies from
    stmt = (select(Article.companies, Article.company_info)
            .where(Article.analyzed == True)  # noqa: E712
            .order_by(Article.analyzed_at.desc().nullslast())
            .limit(SCAN_CAP))
    directory: dict = {}
    for companies, company_info in session.exec(stmt).all():
        info_by_name = {i.get("name", "").strip().lower(): i
                        for i in (company_info or []) if isinstance(i, dict)}
        for c in (companies or []):
            if not c:
                continue
            key = c.strip().lower()
            entry = directory.setdefault(c, {"name": c, "website": "", "blurb": "", "count": 0})
            entry["count"] += 1
            meta = info_by_name.get(key, {})
            if not entry["website"] and meta.get("website"):
                entry["website"] = meta["website"]
            if not entry["blurb"] and meta.get("blurb"):
                entry["blurb"] = meta["blurb"]
    directory_list = sorted(directory.values(), key=lambda e: e["name"].lower())
    return {"companies": [e["name"] for e in directory_list],
            "directory": directory_list}


@app.get("/api/articles")
def articles(category: Optional[List[str]] = Query(default=None),
             limit: int = Query(default=500, le=2000),
             offset: int = Query(default=0, ge=0),
             session: Session = Depends(get_session)):
    """Newest-first articles, paginated. `limit` is capped at 2000 so a single
    request can never try to serialize the whole table (the old slow path)."""
    stmt = select(Article)
    if category:
        stmt = stmt.where(Article.category.in_(category))
    stmt = (stmt.order_by(Article.published_at.desc().nullslast())
            .offset(offset).limit(limit))
    rows = [_row(a) for a in session.exec(stmt).all()]
    return {"articles": rows, "limit": limit, "offset": offset}


@app.get("/api/article/{article_id}")
def article_detail(article_id: int,
                   session: Session = Depends(get_session)):
    """Full detail row for ONE article — used by the analysis modal. The feed
    sends lean rows for speed; the modal calls this on open to get the heavy
    fields (reasoning text, company_info, Hindi translations)."""
    a = session.get(Article, article_id)
    if not a:
        raise HTTPException(status_code=404, detail="Article not found")
    return {"article": _row(a)}


@app.get("/api/by-date")
def by_date(day: str = Query(..., description="Calendar day YYYY-MM-DD (UTC)"),
            category: Optional[List[str]] = Query(default=None),
            session: Session = Depends(get_session)):
    """Pull every article (analyzed + not) whose published_at falls on the exact
    given UTC calendar day, straight from the database. Newest-first.

    This is what the date picker hits: instead of filtering whatever the page
    already loaded, it queries the DB directly so any stored story for that day
    is returned — even if it isn't in the current Desk view."""
    try:
        d = date.fromisoformat(day)
    except ValueError:
        raise HTTPException(status_code=400, detail="day must be YYYY-MM-DD")

    start = datetime.combine(d, datetime.min.time(), tzinfo=timezone.utc)
    end = start + timedelta(days=1)

    stmt = select(Article).where(
        Article.published_at >= start,
        Article.published_at < end,
    )
    if category:
        stmt = stmt.where(Article.category.in_(category))
    stmt = stmt.order_by(Article.published_at.desc())

    rows = [_row(a) for a in session.exec(stmt).all()]
    return {"day": day, "count": len(rows), "articles": rows}


@app.get("/api/by-category")
def by_category(session: Session = Depends(get_session)):
    rows = [_row(a) for a in _query(session, None)]
    groups: dict = {}
    for r in rows:
        groups.setdefault(r["category"], []).append(r)
    sections = []
    for cat, items in groups.items():
        items.sort(key=lambda x: x["published_at"], reverse=True)
        scores = [i["sentiment_score"] for i in items]
        sections.append({"category": cat, "count": len(items),
                         "avg_sentiment": round(sum(scores) / len(scores), 3) if scores else 0.0,
                         "articles": items})
    sections.sort(key=lambda s: s["count"], reverse=True)
    return {"sections": sections}


@app.get("/api/regions")
def regions_list(session: Session = Depends(get_session)):
    """Distinct regions present in the DB, with counts — drives the Dashboard
    region chips. Counted via SQL GROUP BY (was: every row pulled into Python)."""
    order = ["India", "Asia", "North America", "South America", "Europe",
             "Africa", "Oceania", "Middle East", "Unknown"]
    stmt = select(Article.news_region, func.count(Article.id)).group_by(Article.news_region)
    counts: dict = {}
    for r, n in session.exec(stmt).all():
        counts[r or "Unknown"] = counts.get(r or "Unknown", 0) + n
    ordered = [{"region": r, "count": counts[r]} for r in order if r in counts]
    extra = [{"region": r, "count": c} for r, c in counts.items() if r not in order]
    return {"regions": ordered + extra}


@app.get("/api/languages")
def languages_list(session: Session = Depends(get_session)):
    """Distinct languages present in the DB, with counts — drives the Dashboard
    language chips. Counted via SQL GROUP BY. English first, then by frequency."""
    stmt = select(Article.language, func.count(Article.id)).group_by(Article.language)
    counts: dict = {}
    for r, n in session.exec(stmt).all():
        if r:                       # skip rows with no detected language
            counts[r] = counts.get(r, 0) + n
    items = [{"language": k, "count": v} for k, v in counts.items()]
    # English first, then most frequent
    items.sort(key=lambda x: (x["language"] != "en", -x["count"]))
    return {"languages": items}


@app.get("/api/by-subcategory")
def by_subcategory(region: Optional[str] = Query(default=None),
                   language: Optional[str] = Query(default=None),
                   session: Session = Depends(get_session)):
    """category -> sub_category -> articles (newest first within each sub).
    Optional region filter (India | Asia | ...) and language filter (en | hi | ...).

    TRUE counts come from a fast GROUP BY (not from the capped article list), so
    the dashboard shows real totals. Only the newest PER_SUB_CAP rows per
    sub-section are serialized for rendering, keeping the payload small + fast.
    """
    from sqlalchemy import func
    PER_SUB_CAP = 40           # rows rendered per sub-section (feed shows ~10 then "Show more")

    def _filtered(base):
        if region and region.lower() != "all":
            base = base.where(Article.news_region == region)
        if language and language.lower() != "all":
            base = base.where(Article.language == language)
        return base

    # 1) TRUE counts per (category, sub_category) — one cheap aggregate query.
    count_stmt = _filtered(
        select(Article.category, Article.sub_category, func.count(Article.id))
        .group_by(Article.category, Article.sub_category))
    true_counts: dict = {}          # (cat, sub) -> real total
    for cat, sub, n in session.exec(count_stmt).all():
        true_counts[((cat or "General News"), (sub or "General News"))] = n

    # 2) Fetch only the newest rows we actually render. We pull a bounded set
    #    ordered newest-first and cap per sub-section in Python. The bound keeps
    #    this fast even with a huge table.
    FETCH_BOUND = 2500
    art_stmt = _filtered(
        select(Article).order_by(Article.published_at.desc().nullslast())
    ).limit(FETCH_BOUND)
    arts = session.exec(art_stmt).all()

    tree: dict = {}
    for a in arts:
        cat = a.category or "General News"
        sub = a.sub_category or "General News"
        bucket = tree.setdefault(cat, {}).setdefault(sub, [])
        if len(bucket) < PER_SUB_CAP:
            bucket.append(_row_lite(a))

    def _newest_ts(items):
        return items[0]["published_at"] if items else ""

    sections = []
    # iterate over ALL sub-sections that have a true count (even if no rows were
    # in the fetch bound), so counts are complete; attach rendered rows if present
    cats_seen: dict = {}
    for (cat, sub), total in true_counts.items():
        cats_seen.setdefault(cat, {})[sub] = total

    # Ensure EVERY configured category appears, and within each, EVERY configured
    # sub-category appears as a chip even when it currently has no articles (shown
    # with count 0). This makes the full taxonomy visible on the UI immediately,
    # rather than only the sub-categories that happen to have analyzed stories.
    for cfg_cat in config.SUBCATEGORIES:
        cats_seen.setdefault(cfg_cat, {})
        for cfg_sub in config.SUBCATEGORIES[cfg_cat]:
            cats_seen[cfg_cat].setdefault(cfg_sub, 0)

    for cat, subs in cats_seen.items():
        # Order sub-categories by the configured taxonomy first (so chips read in
        # a stable, intentional order), with any extra/legacy subs (e.g. the
        # "General News" bucket for un-analyzed articles) appended after.
        configured = config.SUBCATEGORIES.get(cat, [])
        ordered_subs = [s for s in configured if s in subs] + \
                       [s for s in subs if s not in configured]

        sub_sections, cat_scores = [], []
        for sub in ordered_subs:
            total = subs[sub]
            items = tree.get(cat, {}).get(sub, [])
            scores = [i["sentiment_score"] for i in items]
            cat_scores.extend(scores)
            sub_sections.append({"sub_category": sub,
                                 "count": total,                 # TRUE total (0 if unused)
                                 "rendered": len(items),         # how many rows sent
                                 "newest": _newest_ts(items),
                                 "avg_sentiment": round(sum(scores) / len(scores), 3) if scores else 0.0,
                                 "articles": items})
        # populated sub-sections first (newest first), empty chips after, in
        # configured order (ordered_subs already encodes that secondary order).
        sub_sections.sort(key=lambda s: (s["count"] == 0, ""), reverse=False)
        populated = [s for s in sub_sections if s["count"] > 0]
        empty = [s for s in sub_sections if s["count"] == 0]
        populated.sort(key=lambda s: s["newest"], reverse=True)
        sub_sections = populated + empty
        sections.append({"category": cat,
                         "count": sum(s["count"] for s in sub_sections),  # TRUE total
                         "newest": max((s["newest"] for s in sub_sections), default=""),
                         "avg_sentiment": round(sum(cat_scores) / len(cat_scores), 3) if cat_scores else 0.0,
                         "sub_sections": sub_sections})
    sections.sort(key=lambda s: s["count"], reverse=True)
    return {"sections": sections}


@app.get("/api/stats")
def stats(category: Optional[List[str]] = Query(default=None),
          session: Session = Depends(get_session)):
    """Headline counters, computed with SQL aggregates so they stay instant even
    on a multi-lakh table. The old version pulled every row into Python and
    counted in a loop — that was a primary cause of slow dashboard loads."""
    def _base():
        s = select(Article)
        if category:
            s = s.where(Article.category.in_(category))
        return s

    total = session.exec(
        select(func.count()).select_from(_base().subquery())).one()
    if not total:
        return {"total_articles": 0}

    # average sentiment + positive count in one pass each (SQL side)
    def _scalar(col_expr):
        s = select(col_expr)
        if category:
            s = s.where(Article.category.in_(category))
        return session.exec(s).one()

    avg_sent = _scalar(func.coalesce(func.avg(Article.sentiment_score), 0.0))
    pos_count = _scalar(func.count().filter(Article.sentiment == "positive"))
    high_impact = _scalar(func.count().filter(Article.impact == "high"))

    def _group_counts(col):
        s = select(col, func.count(Article.id)).group_by(col)
        if category:
            s = s.where(Article.category.in_(category))
        return [{"value": (v or "unknown"), "count": n}
                for v, n in session.exec(s).all()]

    impact_rows = _group_counts(Article.impact)
    risk_rows = _group_counts(Article.risk_level)
    pred_rows = _group_counts(Article.stock_direction)

    return {
        "total_articles": total,
        "avg_sentiment": round(float(avg_sent or 0.0), 3),
        "pct_positive": round(100 * (pos_count or 0) / total, 1),
        "high_impact": high_impact or 0,
        "impact_breakdown": [{"impact": r["value"], "count": r["count"]} for r in impact_rows],
        "risk_breakdown": [{"risk_level": r["value"], "count": r["count"]} for r in risk_rows],
        "prediction_breakdown": [{"stock_direction": r["value"], "count": r["count"]} for r in pred_rows],
    }


@app.get("/api/meta")
def meta(session: Session = Depends(get_session)):
    f = session.get(RunMeta, "fetch")
    a = session.get(RunMeta, "analysis")
    return {"provider": config.NEWS_PROVIDER,
            "fetched_at": f.ran_at.isoformat() if f else "unknown",
            "analyzed_at": a.ran_at.isoformat() if a else "unknown",
            "model": a.model if a else "unknown",
            "total_api_calls": a.total_api_calls if a else 0,
            "total_tokens": a.total_tokens if a else 0}


# ── analytics (read) ─────────────────────────────────────────────────────────
def _norm_region(region: Optional[str]) -> Optional[str]:
    """Map a query value to a stored label, or None for 'all'."""
    if not region or region.lower() == "all":
        return None
    r = region.strip().lower()
    return {"indian": "Indian", "india": "Indian",
            "international": "International", "global": "International",
            "unknown": "Unknown"}.get(r)


@app.get("/api/analytics/historic")
def analytics_historic(region: Optional[str] = Query(default=None),
                       session: Session = Depends(get_session)):
    """Aggregate analytics over ALL analyzed articles in the database."""
    return analytics_service.historic_analytics(session, region=_norm_region(region))


@app.get("/api/analytics/fresh")
def analytics_fresh(limit: int = Query(default=analytics_service.FRESH_DEFAULT_LIMIT, ge=1, le=200),
                    region: Optional[str] = Query(default=None),
                    session: Session = Depends(get_session)):
    """Aggregate analytics over the top `limit` freshest analyzed articles
    (by published_at, newest-first). Always computed live."""
    return analytics_service.fresh_analytics(session, limit=limit,
                                             region=_norm_region(region))


# ── actions (require login; gated by plan) ───────────────────────────────────
@app.post("/api/refresh")
def refresh(req: RefreshRequest,
            current: User = Depends(auth.require_admin),
            session: Session = Depends(get_session)):
    """Pull News — ADMIN ONLY. Runs the high-volume Signal pipeline (RSS +
    Google News + GDELT + open-source APIs across the world) and writes through
    the app's de-dup. Terminal shows per-source lines; the frontend gets a
    single total count of articles pulled.
    """
    # Wider window = more articles per Google News search call. Default 7 days
    # (still reasonably fresh) to maximize unique volume per pull, since the two
    # dedup layers collapse repeats anyway. A bigger limit widens further.
    since = "1d"
    if req.limit and req.limit >= 14:
        since = "14d"
    summary = signal_pipeline.run_all(session, since=since, freshness='day')
    # 'pulled' is what the frontend shows — total NEW unique articles stored.
    return {"status": "refreshed",
            "pulled": summary["inserted"],
            "fetched": summary["fetched"],
            "duplicates": summary["duplicates"],
            "hash_dupes": summary.get("hash_dupes", 0),
            "semantic_dupes": summary.get("semantic_dupes", 0),
            "plan": current.plan}


@app.post("/api/analyze")
def analyze(limit: int = Query(default=5, ge=1, le=200),
            current: User = Depends(auth.require_admin),
            session: Session = Depends(get_session)):
    """Run Analysis (admin) — analyze the top `limit` LATEST un-analyzed articles
    across ALL categories. Defaults to 5 (the product's "analyze 5 top latest
    news" behaviour). The admin may pass a larger limit explicitly."""
    result = analysis_service.analyze_all_news(session, limit=limit,
                                               all_categories=True)
    return {"status": "analyzed", "analyzed": result["analyzed"],
            "total_api_calls": result["total_api_calls"],
            "total_tokens": result["total_tokens"],
            "failures": len(result["failures"]), "plan": current.plan}


@app.post("/api/articles/{article_id}/resolve-url")
def resolve_article_url(article_id: int,
                        current: User = Depends(auth.get_current_user),
                        session: Session = Depends(get_session)):
    """Resolve a Google-News redirect URL to the real publisher URL ON DEMAND
    (when the user clicks 'Read full article'). Resolution costs one network
    request, so we do it lazily — never during the bulk pull — and cache the
    result back onto the row so each article is resolved at most once.

    Returns {url, resolved}: `resolved` is True if we upgraded a redirect to a
    real publisher link, False if it was already real or couldn't be resolved."""
    article = session.get(Article, article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")

    # already a real (non-Google) URL → nothing to do
    if not signal_pipeline._is_gnews_url(article.url):
        return {"url": article.url, "resolved": False}

    real = signal_pipeline.resolve_gnews_url(article.url)
    if real and real != article.url and not signal_pipeline._is_gnews_url(real):
        article.url = real                       # cache the upgrade
        session.add(article)
        session.commit()
        return {"url": real, "resolved": True}
    return {"url": article.url, "resolved": False}


@app.post("/api/analyze/{article_id}")
def analyze_single(article_id: int,
                   current: User = Depends(auth.get_current_user),
                   session: Session = Depends(get_session)):
    """Analyze one article on demand (per-card 'Analyze' button). Returns the
    freshly analyzed article row so the UI can update in place."""
    result = analysis_service.analyze_one(session, article_id)
    if result["status"] == "not_found":
        raise HTTPException(status_code=404, detail="Article not found")
    if result["status"] == "error":
        detail = result.get("error") or "Analysis failed"
        # Log the real reason so it's visible in the server console (the old
        # "502 Bad Gateway" line gave no clue why).
        print(f"[analyze] article {article_id} failed: {detail}")
        # A missing/invalid Groq key is a configuration problem (503), not an
        # upstream gateway failure (502). This makes the cause obvious.
        low = detail.lower()
        if "groq_api_key" in low or "api key" in low or "authentication" in low:
            raise HTTPException(
                status_code=503,
                detail="Analysis is not configured: set a valid GROQ_API_KEY in "
                       "backend/.env and restart the backend.")
        raise HTTPException(status_code=502, detail=detail)
    article = session.get(Article, article_id)
    return {"status": "analyzed", "article": _row(article),
            "total_tokens": result.get("total_tokens", 0)}


@app.post("/api/reset")
def reset(current: User = Depends(auth.require_admin),
          session: Session = Depends(get_session)):
    session.exec(delete(Article))
    session.commit()
    return {"status": "reset", "articles_remaining": 0}


# ═══════════════════════════════════════════════════════════════════════════════
# ADMIN DASHBOARD  — all endpoints gated by auth.require_admin
# ═══════════════════════════════════════════════════════════════════════════════

class PlanChange(BaseModel):
    email: str
    plan: str


class AdminFlag(BaseModel):
    email: str
    value: bool


class DeleteBy(BaseModel):
    source: Optional[str] = None
    category: Optional[str] = None
    region: Optional[str] = None
    unanalyzed_only: bool = False


@app.get("/api/admin/overview")
def admin_overview(current: User = Depends(auth.require_admin),
                   session: Session = Depends(get_session)):
    """High-level system health for the admin landing view: article counts,
    analysis coverage, user counts, last pull/analysis timestamps."""
    total_articles = session.exec(select(func.count()).select_from(Article)).one()
    analyzed = session.exec(
        select(func.count()).select_from(Article).where(Article.analyzed == True)  # noqa: E712
    ).one()
    total_users = session.exec(select(func.count()).select_from(User)).one()
    admins = session.exec(
        select(func.count()).select_from(User).where(User.is_admin == True)  # noqa: E712
    ).one()

    # users by plan
    plan_rows = session.exec(
        select(User.plan, func.count(User.id)).group_by(User.plan)
    ).all()
    by_plan = {p or "free": n for p, n in plan_rows}

    # articles by category (top buckets)
    cat_rows = session.exec(
        select(Article.category, func.count(Article.id))
        .group_by(Article.category)
        .order_by(func.count(Article.id).desc())
    ).all()
    by_category = [{"category": c or "general", "count": n} for c, n in cat_rows]

    # articles by region
    region_rows = session.exec(
        select(Article.news_region, func.count(Article.id))
        .group_by(Article.news_region)
        .order_by(func.count(Article.id).desc())
    ).all()
    by_region = [{"region": r or "Unknown", "count": n} for r, n in region_rows]

    # top sources
    src_rows = session.exec(
        select(Article.source, func.count(Article.id))
        .group_by(Article.source)
        .order_by(func.count(Article.id).desc())
        .limit(20)
    ).all()
    top_sources = [{"source": s or "unknown", "count": n} for s, n in src_rows]

    f = session.get(RunMeta, "fetch")
    a = session.get(RunMeta, "analysis")

    return {
        "total_articles": total_articles,
        "analyzed": analyzed,
        "unanalyzed": total_articles - analyzed,
        "analyzed_pct": round(100 * analyzed / total_articles, 1) if total_articles else 0,
        "total_users": total_users,
        "admins": admins,
        "users_by_plan": by_plan,
        "by_category": by_category,
        "by_region": by_region,
        "top_sources": top_sources,
        "last_pull": f.ran_at.isoformat() if f else None,
        "last_analysis": a.ran_at.isoformat() if a else None,
        "analysis_model": a.model if a else None,
        "total_api_calls": a.total_api_calls if a else 0,
        "total_tokens": a.total_tokens if a else 0,
    }


@app.get("/api/admin/users")
def admin_users(q: Optional[str] = Query(default=None),
                limit: int = Query(default=100, le=500),
                current: User = Depends(auth.require_admin),
                session: Session = Depends(get_session)):
    """List users (optionally filtered by email substring) for management."""
    stmt = select(User)
    if q:
        stmt = stmt.where(User.email.ilike(f"%{q.strip().lower()}%"))
    stmt = stmt.order_by(User.created_at.desc()).limit(limit)
    rows = session.exec(stmt).all()
    return {"users": [{
        "id": u.id, "email": u.email, "plan": u.plan,
        "is_admin": u.is_admin, "is_active": u.is_active,
        "is_verified": u.is_verified,
        "created_at": u.created_at.isoformat() if u.created_at else None,
        "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
    } for u in rows]}


@app.put("/api/admin/users/plan")
def admin_set_plan(req: PlanChange,
                   current: User = Depends(auth.require_admin),
                   session: Session = Depends(get_session)):
    """Change a user's subscription plan."""
    if req.plan not in config.PLANS:
        raise HTTPException(status_code=400, detail="Unknown plan")
    user = session.exec(select(User).where(User.email == req.email.strip().lower())).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    user.plan = req.plan
    session.add(user)
    session.commit()
    return {"status": "ok", "email": user.email, "plan": user.plan}


@app.put("/api/admin/users/admin-flag")
def admin_set_admin(req: AdminFlag,
                    current: User = Depends(auth.require_admin),
                    session: Session = Depends(get_session)):
    """Grant or revoke admin rights for a user. An admin can't revoke their own
    access (prevents accidental lock-out)."""
    target = req.email.strip().lower()
    if target == current.email and not req.value:
        raise HTTPException(status_code=400, detail="You can't revoke your own admin access")
    user = session.exec(select(User).where(User.email == target)).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    user.is_admin = req.value
    if req.value:
        user.plan = "max"
    session.add(user)
    session.commit()
    return {"status": "ok", "email": user.email, "is_admin": user.is_admin}


@app.put("/api/admin/users/active-flag")
def admin_set_active(req: AdminFlag,
                     current: User = Depends(auth.require_admin),
                     session: Session = Depends(get_session)):
    """Activate or deactivate (soft-ban) a user account."""
    target = req.email.strip().lower()
    if target == current.email and not req.value:
        raise HTTPException(status_code=400, detail="You can't deactivate your own account")
    user = session.exec(select(User).where(User.email == target)).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    user.is_active = req.value
    session.add(user)
    session.commit()
    return {"status": "ok", "email": user.email, "is_active": user.is_active}


@app.post("/api/admin/articles/delete-by")
def admin_delete_by(req: DeleteBy,
                    current: User = Depends(auth.require_admin),
                    session: Session = Depends(get_session)):
    """Targeted cleanup: delete articles matching a source, category, region, or
    only the un-analyzed ones. Safer than the full reset."""
    stmt = delete(Article)
    applied = False
    if req.source:
        stmt = stmt.where(Article.source == req.source)
        applied = True
    if req.category:
        stmt = stmt.where(Article.category == req.category)
        applied = True
    if req.region:
        stmt = stmt.where(Article.news_region == req.region)
        applied = True
    if req.unanalyzed_only:
        stmt = stmt.where(Article.analyzed == False)  # noqa: E712
        applied = True
    if not applied:
        raise HTTPException(status_code=400,
                            detail="Specify at least one filter (source/category/region/unanalyzed_only)")
    result = session.exec(stmt)
    session.commit()
    remaining = session.exec(select(func.count()).select_from(Article)).one()
    return {"status": "ok",
            "deleted": getattr(result, "rowcount", None),
            "articles_remaining": remaining}


@app.post("/api/admin/analyze-unanalyzed")
def admin_analyze_unanalyzed(limit: int = Query(default=200, le=2000),
                             current: User = Depends(auth.require_admin),
                             session: Session = Depends(get_session)):
    """Run the AI analysis desk over up to `limit` un-analyzed articles across
    ALL categories, newest first. Unlike the plan-gated /api/analyze, the admin
    sets the batch size directly."""
    result = analysis_service.analyze_all_news(session, limit=limit,
                                               all_categories=True)
    return {"status": "analyzed", "analyzed": result["analyzed"],
            "total_api_calls": result["total_api_calls"],
            "total_tokens": result["total_tokens"],
            "failures": len(result["failures"])}


# ── EXTENDED ADMIN POWERS ────────────────────────────────────────────────────

class ArticleEdit(BaseModel):
    """Manual override of an article's editorial fields."""
    title: Optional[str] = None
    source: Optional[str] = None
    url: Optional[str] = None
    category: Optional[str] = None
    sub_category: Optional[str] = None
    news_region: Optional[str] = None
    language: Optional[str] = None


@app.post("/api/admin/articles/{article_id}/reanalyze")
def admin_reanalyze_article(article_id: int,
                            current: User = Depends(auth.require_admin),
                            session: Session = Depends(get_session)):
    """Force a fresh LLM analysis of any single article (even already analyzed),
    so an admin can refresh a stale or incorrect result on demand."""
    result = analysis_service.analyze_one(session, article_id)
    if result["status"] == "not_found":
        raise HTTPException(status_code=404, detail="Article not found")
    if result["status"] == "error":
        raise HTTPException(status_code=502,
                            detail=result.get("error") or "Analysis failed")
    article = session.get(Article, article_id)
    return {"status": "analyzed", "article": _row(article),
            "total_tokens": result.get("total_tokens", 0)}


@app.put("/api/admin/articles/{article_id}")
def admin_edit_article(article_id: int, patch: ArticleEdit,
                       current: User = Depends(auth.require_admin),
                       session: Session = Depends(get_session)):
    """Manually correct an article's source/url/category/region/etc. Useful for
    fixing a mislabelled outlet or recategorizing a story by hand."""
    article = session.get(Article, article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")
    data = patch.dict(exclude_unset=True)
    for field, value in data.items():
        if value is not None:
            setattr(article, field, value)
    session.add(article)
    session.commit()
    session.refresh(article)
    return {"status": "ok", "article": _row(article)}


@app.post("/api/admin/reanalyze-all")
def admin_reanalyze_all(limit: int = Query(default=500, le=5000),
                        current: User = Depends(auth.require_admin),
                        session: Session = Depends(get_session)):
    """Re-run analysis over the most recent `limit` articles regardless of their
    current analyzed state — a bulk refresh after a prompt/model change."""
    stmt = (select(Article)
            .order_by(Article.published_at.desc().nullslast())
            .limit(limit))
    rows = session.exec(stmt).all()
    analyzed = tokens = fails = 0
    for a in rows:
        res = analysis_service.analyze_one(session, a.id)
        if res["status"] == "analyzed":
            analyzed += 1
            tokens += res.get("total_tokens", 0)
        else:
            fails += 1
    return {"status": "ok", "reanalyzed": analyzed,
            "total_tokens": tokens, "failures": fails, "scanned": len(rows)}


# Runtime-tunable knobs an admin can read/adjust without redeploying. These map
# onto config module attributes; only a safe allow-list is exposed.
_ADMIN_CONFIG_FIELDS = {
    "ANALYZE_LIMIT": int,
    "ANALYZE_CATEGORY": str,
    "CACHE_MAX_AGE_HOURS": float,
    "GROQ_MODEL": str,
}


@app.get("/api/admin/config")
def admin_get_config(current: User = Depends(auth.require_admin)):
    """Expose the safe, runtime-tunable settings for the admin control panel."""
    return {"config": {k: getattr(config, k, None) for k in _ADMIN_CONFIG_FIELDS},
            "categories": config.DEFAULT_CATEGORIES,
            "plans": {p: {"analyze_limit": v["analyze_limit"],
                          "categories": v["categories"]}
                      for p, v in config.PLANS.items()}}


class ConfigPatch(BaseModel):
    ANALYZE_LIMIT: Optional[int] = None
    ANALYZE_CATEGORY: Optional[str] = None
    CACHE_MAX_AGE_HOURS: Optional[float] = None
    GROQ_MODEL: Optional[str] = None


@app.put("/api/admin/config")
def admin_set_config(patch: ConfigPatch,
                     current: User = Depends(auth.require_admin)):
    """Update runtime settings in-process. Note: these reset on restart unless
    also written to .env — the panel is for live tuning during a session."""
    data = patch.dict(exclude_unset=True)
    applied = {}
    for key, value in data.items():
        if value is None or key not in _ADMIN_CONFIG_FIELDS:
            continue
        caster = _ADMIN_CONFIG_FIELDS[key]
        try:
            setattr(config, key, caster(value))
            applied[key] = getattr(config, key)
        except (ValueError, TypeError):
            raise HTTPException(status_code=400,
                                detail=f"Invalid value for {key}")
    return {"status": "ok", "applied": applied}


# ── API-KEY PRODUCT: customers get a key, then pull data programmatically ────
import hashlib as _hashlib
import secrets as _secrets
from datetime import date as _date
from .models import ApiKey, ApiUsage

# daily call caps per plan (reuses your existing plan names)
_API_TIER_LIMITS = {"free": 10, "pro": 5000, "max": 100000}


def _hash_api_key(full: str) -> str:
    return _hashlib.sha256(full.encode()).hexdigest()


class KeyCreate(BaseModel):
    label: Optional[str] = "default"


@app.post("/api/keys")
def create_api_key(body: KeyCreate,
                   current: User = Depends(auth.get_current_user),
                   session: Session = Depends(get_session)):
    full = "sk_live_" + _secrets.token_hex(24)
    k = ApiKey(user_email=current.email, key_prefix=full[:12],
               key_hash=_hash_api_key(full), label=body.label or "default")
    session.add(k)
    session.commit()
    session.refresh(k)
    # full key returned ONCE
    return {"id": k.id, "api_key": full, "prefix": k.key_prefix,
            "note": "Save this key now — it will not be shown again."}


@app.get("/api/keys")
def list_api_keys(current: User = Depends(auth.get_current_user),
                  session: Session = Depends(get_session)):
    rows = session.exec(
        select(ApiKey).where(ApiKey.user_email == current.email)
        .order_by(ApiKey.id.desc())).all()
    return {"keys": [{"id": k.id, "prefix": k.key_prefix, "label": k.label,
                      "active": k.active,
                      "created_at": k.created_at.isoformat(),
                      "last_used_at": k.last_used_at.isoformat() if k.last_used_at else None}
                     for k in rows],
            "tier": current.plan,
            "daily_limit": _API_TIER_LIMITS.get(current.plan, 100)}


@app.delete("/api/keys/{kid}")
def revoke_api_key(kid: int,
                   current: User = Depends(auth.get_current_user),
                   session: Session = Depends(get_session)):
    k = session.get(ApiKey, kid)
    if not k or k.user_email != current.email:
        raise HTTPException(404, "Key not found")
    k.active = False
    session.add(k)
    session.commit()
    return {"revoked": kid}


def _authed_api_key(x_api_key: str, session: Session) -> dict:
    """Validate an X-API-Key, enforce the owner's daily tier limit, count usage."""
    if not x_api_key:
        raise HTTPException(401, "Provide your key in the X-API-Key header")
    k = session.exec(select(ApiKey).where(
        ApiKey.key_hash == _hash_api_key(x_api_key),
        ApiKey.active == True)).first()  # noqa: E712
    if not k:
        raise HTTPException(401, "Invalid or revoked API key")
    owner = session.exec(select(User).where(User.email == k.user_email)).first()
    tier = owner.plan if owner else "free"
    limit = _API_TIER_LIMITS.get(tier, 100)

    today = _date.today().isoformat()
    usage = session.exec(select(ApiUsage).where(
        ApiUsage.key_id == k.id, ApiUsage.day == today)).first()
    if not usage:
        usage = ApiUsage(key_id=k.id, day=today, calls=0)
    usage.calls += 1
    k.last_used_at = datetime.utcnow()
    session.add(usage); session.add(k); session.commit()

    if usage.calls > limit:
        raise HTTPException(429,
            f"Daily limit reached ({limit} calls on '{tier}' tier).")
    return {"tier": tier, "calls_today": usage.calls, "limit": limit}


@app.get("/v1/articles")
def v1_articles(x_api_key: str = Query(None, alias="apikey"),
                category: Optional[str] = None,
                source: Optional[str] = None,
                q: Optional[str] = None,
                limit: int = Query(50, le=200),
                offset: int = 0,
                session: Session = Depends(get_session)):
    """THE DATA PRODUCT. Customers call this with their API key to pull articles.
    Key can be sent as ?apikey=... or the X-API-Key header (both supported)."""
    auth_info = _authed_api_key(x_api_key, session)
    stmt = select(Article)
    if category:
        stmt = stmt.where(Article.category == category)
    if source:
        stmt = stmt.where(Article.source.ilike(f"%{source}%"))
    if q:
        stmt = stmt.where(Article.title.ilike(f"%{q}%"))
    stmt = stmt.order_by(Article.published_at.desc()).limit(limit).offset(offset)
    rows = session.exec(stmt).all()
    arts = [{"url": a.url, "title": a.title, "description": a.description,
             "source": a.source, "category": a.category,
             "companies": a.companies or [],
             "published_at": a.published_at.isoformat() if a.published_at else None}
            for a in rows]
    return {"count": len(arts), "tier": auth_info["tier"],
            "calls_today": auth_info["calls_today"], "limit": auth_info["limit"],
            "articles": arts}


# ── WATCHLIST (stock prices via yfinance) ────────────────────────────────────
from .models import Watchlist


class WatchAdd(BaseModel):
    symbol: str
    label: Optional[str] = None


@app.get("/api/watchlist/catalog")
def watchlist_catalog():
    """50+ available symbols (NSE/BSE/forex/indices) to choose from."""
    return {"catalog": watchlist_service.catalog()}


@app.get("/api/watchlist")
def watchlist_get(current: User = Depends(auth.get_current_user),
                  session: Session = Depends(get_session)):
    rows = session.exec(select(Watchlist)
                        .where(Watchlist.user_email == current.email)
                        .order_by(Watchlist.id)).all()
    symbols = [r.symbol for r in rows]
    quotes = watchlist_service.quotes_for(symbols) if symbols else []
    return {"symbols": [{"id": r.id, "symbol": r.symbol, "label": r.label} for r in rows],
            "quotes": quotes}


@app.post("/api/watchlist")
def watchlist_add(body: WatchAdd,
                  current: User = Depends(auth.get_current_user),
                  session: Session = Depends(get_session)):
    exists = session.exec(select(Watchlist).where(
        Watchlist.user_email == current.email,
        Watchlist.symbol == body.symbol)).first()
    if not exists:
        session.add(Watchlist(user_email=current.email, symbol=body.symbol,
                              label=body.label))
        session.commit()
    return {"status": "added", "symbol": body.symbol}


@app.delete("/api/watchlist/{wid}")
def watchlist_remove(wid: int,
                     current: User = Depends(auth.get_current_user),
                     session: Session = Depends(get_session)):
    row = session.get(Watchlist, wid)
    if row and row.user_email == current.email:
        session.delete(row)
        session.commit()
    return {"status": "removed", "id": wid}


# ── PERSONALIZED COMPANIES (subscription-gated) ──────────────────────────────
class CompaniesIn(BaseModel):
    companies: List[str]


@app.get("/api/me/companies")
def get_my_companies(current: User = Depends(auth.get_current_user)):
    return {"companies": current.personalized_companies or [],
            "plan": current.plan,
            "allowed": current.plan != "free"}


@app.put("/api/me/companies")
def set_my_companies(body: CompaniesIn,
                     current: User = Depends(auth.get_current_user),
                     session: Session = Depends(get_session)):
    if current.plan == "free":
        raise HTTPException(status_code=403,
            detail="Personalized companies is a subscription feature. Upgrade to follow companies.")
    current.personalized_companies = [c.strip() for c in body.companies if c.strip()][:50]
    session.add(current)
    session.commit()
    return {"companies": current.personalized_companies}


# ── DIGEST PREFERENCES + trigger ─────────────────────────────────────────────
class DigestPrefs(BaseModel):
    enabled: bool
    channel: str = "email"            # email | whatsapp (stub)
    whatsapp_number: Optional[str] = None


@app.get("/api/me/digest")
def get_digest_prefs(current: User = Depends(auth.get_current_user)):
    return {"enabled": current.digest_enabled, "channel": current.digest_channel,
            "whatsapp_number": current.whatsapp_number,
            "last_sent_at": current.digest_last_sent_at.isoformat()
                            if current.digest_last_sent_at else None,
            "allowed": current.plan != "free"}


@app.put("/api/me/digest")
def set_digest_prefs(body: DigestPrefs,
                     current: User = Depends(auth.get_current_user),
                     session: Session = Depends(get_session)):
    if current.plan == "free" and body.enabled:
        raise HTTPException(status_code=403,
            detail="The daily digest is a subscription feature. Upgrade to enable it.")
    current.digest_enabled = body.enabled
    current.digest_channel = body.channel if body.channel in ("email", "whatsapp") else "email"
    current.whatsapp_number = body.whatsapp_number
    session.add(current)
    session.commit()
    return {"enabled": current.digest_enabled, "channel": current.digest_channel}


@app.post("/api/me/digest/send-now")
def send_digest_now(current: User = Depends(auth.get_current_user),
                    session: Session = Depends(get_session)):
    """Send this user's digest immediately (test button)."""
    if not current.digest_enabled:
        raise HTTPException(400, "Enable the digest first.")
    return digest_service.send_digest_for_user(session, current)


# ── ANALYTICS: per-company + category (the 3-view set) ───────────────────────
@app.get("/api/analytics/company")
def analytics_company(name: str = Query(...),
                      session: Session = Depends(get_session)):
    return analytics_service.company_analytics(session, name)


@app.get("/api/analytics/category")
def analytics_category(session: Session = Depends(get_session)):
    return analytics_service.category_analytics(session)
