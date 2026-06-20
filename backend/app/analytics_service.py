"""Analytics aggregation service.

Powers two analytics surfaces:

  • HISTORIC  — every analyzed article in the DB, optionally narrowed by region.
  • FRESH     — the top N (default 30) articles by published_at, newest first,
                walking backward in time. Always computed live; never cached.

Both return the SAME aggregate shape so the frontend can render one chart suite
for either feed. The aggregates are designed for an "act like an analyst" read:
sentiment over time, region split, impact/risk/verdict distributions, top
sub-categories, top companies, and a few headline KPIs.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone

from sqlmodel import Session, select

from .models import Article

FRESH_DEFAULT_LIMIT = 30


def _analyzed_stmt():
    """Articles that actually have analysis attached (summary present)."""
    return select(Article).where(Article.analyzed == True)  # noqa: E712


def _day_key(dt: datetime) -> str:
    if not dt:
        return "unknown"
    try:
        return dt.astimezone(timezone.utc).date().isoformat()
    except (ValueError, AttributeError):
        return dt.date().isoformat()


def _round(x, n=3):
    try:
        return round(float(x), n)
    except (TypeError, ValueError):
        return 0.0


def _aggregate(rows: list[Article]) -> dict:
    """Turn a list of Article rows into the chart-ready aggregate payload."""
    total = len(rows)
    if total == 0:
        return {
            "total": 0, "kpis": {}, "sentiment_over_time": [],
            "region_split": [], "impact_breakdown": [], "risk_breakdown": [],
            "verdict_breakdown": [], "sentiment_breakdown": [],
            "top_subcategories": [], "top_companies": [], "region_by_category": [],
            "company_risk_impact": [],
        }

    scores = [a.sentiment_score for a in rows if a.sentiment_score is not None]
    pos = sum(1 for a in rows if a.sentiment == "positive")
    neg = sum(1 for a in rows if a.sentiment == "negative")
    high_impact = sum(1 for a in rows if a.impact == "high")
    high_risk = sum(1 for a in rows if a.risk_level == "high")
    bullish = sum(1 for a in rows if a.stock_direction == "Bullish")
    bearish = sum(1 for a in rows if a.stock_direction == "Bearish")

    # ── sentiment over time (per published day) ──
    by_day_scores: dict[str, list[float]] = defaultdict(list)
    by_day_count: Counter = Counter()
    for a in rows:
        k = _day_key(a.published_at)
        by_day_count[k] += 1
        if a.sentiment_score is not None:
            by_day_scores[k].append(a.sentiment_score)
    sentiment_over_time = []
    for day in sorted(d for d in by_day_count if d != "unknown"):
        ds = by_day_scores.get(day, [])
        sentiment_over_time.append({
            "date": day,
            "count": by_day_count[day],
            "avg_sentiment": _round(sum(ds) / len(ds)) if ds else 0.0,
        })

    # ── region split ──
    region_counter = Counter((a.news_region or "Unknown") for a in rows)
    region_split = [{"region": k, "count": v} for k, v in region_counter.items()]

    # ── region by category (stacked) ──
    rbc: dict[str, Counter] = defaultdict(Counter)
    for a in rows:
        rbc[a.category or "general"][a.news_region or "Unknown"] += 1
    region_by_category = []
    for cat, c in sorted(rbc.items(), key=lambda kv: -sum(kv[1].values())):
        region_by_category.append({
            "category": cat,
            "Indian": c.get("Indian", 0),
            "International": c.get("International", 0),
            "Unknown": c.get("Unknown", 0),
        })

    def _dist(attr, order=None):
        c = Counter((getattr(a, attr) or "unknown") for a in rows)
        items = list(c.items())
        if order:
            items.sort(key=lambda kv: order.index(kv[0]) if kv[0] in order else 99)
        else:
            items.sort(key=lambda kv: -kv[1])
        return items

    impact_breakdown = [{"impact": k, "count": v}
                        for k, v in _dist("impact", ["high", "medium", "low"])]
    risk_breakdown = [{"risk_level": k, "count": v}
                      for k, v in _dist("risk_level", ["high", "medium", "low"])]
    verdict_breakdown = [{"stock_direction": k, "count": v}
                         for k, v in _dist("stock_direction",
                                           ["Bullish", "Neutral", "Bearish"])]
    sentiment_breakdown = [{"sentiment": k, "count": v}
                           for k, v in _dist("sentiment",
                                             ["positive", "neutral", "negative"])]

    # ── top sub-categories ──
    sub_counter = Counter((a.sub_category or "General") for a in rows)
    top_subcategories = [{"sub_category": k, "count": v}
                         for k, v in sub_counter.most_common(10)]

    # ── top companies ──
    comp_counter: Counter = Counter()
    for a in rows:
        for c in (a.companies or []):
            if c:
                comp_counter[c] += 1
    top_companies = [{"company": k, "count": v}
                     for k, v in comp_counter.most_common(12)]

    # ── company-wise impact & risk (for the top companies by mention) ──
    # For each leading company, tally how its stories distribute across impact
    # and risk levels, plus a directional lean and average sentiment. Powers the
    # "company-wise impact / risk" view on the analytics page.
    lead_companies = [c for c, _ in comp_counter.most_common(10)]
    comp_stats = {c: {
        "company": c, "count": 0,
        "impact_high": 0, "impact_medium": 0, "impact_low": 0,
        "risk_high": 0, "risk_medium": 0, "risk_low": 0,
        "bullish": 0, "bearish": 0, "_scores": [],
    } for c in lead_companies}
    lead_set = set(lead_companies)
    for a in rows:
        for c in (a.companies or []):
            if c not in lead_set:
                continue
            d = comp_stats[c]
            d["count"] += 1
            if a.impact in ("high", "medium", "low"):
                d[f"impact_{a.impact}"] += 1
            if a.risk_level in ("high", "medium", "low"):
                d[f"risk_{a.risk_level}"] += 1
            if a.stock_direction == "Bullish":
                d["bullish"] += 1
            elif a.stock_direction == "Bearish":
                d["bearish"] += 1
            if a.sentiment_score is not None:
                d["_scores"].append(a.sentiment_score)
    company_risk_impact = []
    for c in lead_companies:
        d = comp_stats[c]
        scs = d.pop("_scores")
        d["avg_sentiment"] = _round(sum(scs) / len(scs)) if scs else 0.0
        company_risk_impact.append(d)

    kpis = {
        "total_articles": total,
        "avg_sentiment": _round(sum(scores) / len(scores)) if scores else 0.0,
        "pct_positive": _round(100 * pos / total, 1),
        "pct_negative": _round(100 * neg / total, 1),
        "high_impact": high_impact,
        "high_risk": high_risk,
        "bullish": bullish,
        "bearish": bearish,
        "indian": region_counter.get("Indian", 0),
        "international": region_counter.get("International", 0),
    }

    return {
        "total": total,
        "kpis": kpis,
        "sentiment_over_time": sentiment_over_time,
        "region_split": region_split,
        "region_by_category": region_by_category,
        "impact_breakdown": impact_breakdown,
        "risk_breakdown": risk_breakdown,
        "verdict_breakdown": verdict_breakdown,
        "sentiment_breakdown": sentiment_breakdown,
        "top_subcategories": top_subcategories,
        "top_companies": top_companies,
        "company_risk_impact": company_risk_impact,
    }


def historic_analytics(session: Session, region: str | None = None) -> dict:
    """Aggregate over ALL analyzed articles in the DB.
    Optional region filter: 'Indian' | 'International' | 'Unknown'."""
    stmt = _analyzed_stmt()
    if region:
        stmt = stmt.where(Article.news_region == region)
    rows = session.exec(stmt).all()
    payload = _aggregate(rows)
    payload["scope"] = "historic"
    payload["region_filter"] = region or "all"
    return payload


def fresh_analytics(session: Session, limit: int = FRESH_DEFAULT_LIMIT,
                    region: str | None = None) -> dict:
    """Aggregate over the top `limit` analyzed articles by published_at,
    newest-first (current datetime walking backward). Always live."""
    stmt = _analyzed_stmt()
    if region:
        stmt = stmt.where(Article.news_region == region)
    stmt = stmt.where(Article.published_at.is_not(None)) \
               .order_by(Article.published_at.desc()).limit(limit)
    rows = session.exec(stmt).all()
    payload = _aggregate(rows)
    payload["scope"] = "fresh"
    payload["limit"] = limit
    payload["region_filter"] = region or "all"
    if rows:
        newest = rows[0].published_at
        oldest = rows[-1].published_at
        payload["window"] = {
            "newest": newest.isoformat() if newest else None,
            "oldest": oldest.isoformat() if oldest else None,
        }
    return payload


def company_analytics(session: Session, company: str) -> dict:
    """Per-company dashboard: every analyzed article mentioning `company`,
    aggregated. Powers the per-company analytics view."""
    stmt = _analyzed_stmt().where(Article.published_at.is_not(None)) \
                           .order_by(Article.published_at.desc())
    rows = session.exec(stmt).all()
    cl = company.lower()
    matched = [a for a in rows if any((c or "").lower() == cl for c in (a.companies or []))]
    payload = _aggregate(matched)
    payload["scope"] = "company"
    payload["company"] = company
    # recent headlines for the company
    payload["recent"] = [{
        "title": a.title, "url": a.url, "source": a.source,
        "sentiment": a.sentiment, "impact": a.impact,
        "category": a.category,
        "published_at": a.published_at.isoformat() if a.published_at else None,
    } for a in matched[:20]]
    return payload


def category_analytics(session: Session) -> dict:
    """Category graph: count of analyzed articles per category."""
    rows = session.exec(_analyzed_stmt()).all()
    counter = Counter((a.category or "general") for a in rows)
    return {"total": len(rows),
            "category_split": [{"category": k, "count": v}
                               for k, v in counter.most_common()]}
