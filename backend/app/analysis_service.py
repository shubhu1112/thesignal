"""LLM analysis service — enriches not-yet-analyzed articles via Groq.

The model is constrained to classify each article's `sub_category` into one of
the allowed sub-categories for its main category (config.SUBCATEGORIES). It also
produces sentiment, impact, risk, and a stock-direction read.

Scope defaults (per config): analyze the top ANALYZE_LIMIT (5) latest articles
for one category, published within [DATE_FROM, today].
"""
import json
from datetime import datetime, date

from openai import OpenAI
from sqlmodel import Session, select

from . import config
from .models import Article, RunMeta

# Lazy client: instantiating OpenAI() with no key raises immediately, which used
# to crash the WHOLE app at import time when GROQ_API_KEY was blank. We build the
# client on first use instead, so the server always starts; a missing key simply
# surfaces as a per-article analysis error (handled gracefully below).
_client = None


def _get_client():
    global _client
    if _client is None:
        if not config.GROQ_API_KEY:
            raise RuntimeError(
                "GROQ_API_KEY is not set — add it to backend/.env to enable analysis.")
        _client = OpenAI(api_key=config.GROQ_API_KEY, base_url=config.GROQ_BASE_URL)
    return _client

BASE_SYSTEM_PROMPT = """You are a financial and market news analyst AI. You analyze a \
news article and return structured JSON data.

Your response MUST be valid JSON matching exactly this schema:
{
  "summary": "string, 2 concise sentences on what happened",
  "sub_category": "string, MUST be exactly one of the allowed sub-categories provided",
  "news_region": "Indian | International",
  "sentiment": "positive | negative | neutral",
  "sentiment_score": float between -1.0 and 1.0,
  "impact": "high | medium | low",
  "impact_reason": "string, ONE sentence explaining WHY the impact is at this level"
  "risk": "string, ONE sentence naming the key risk",
  "risk_level": "low | medium | high",
  "risk_reason": "string, ONE sentence explaining WHY the risk is at this level"
  "stock_direction": "Bullish | Bearish | Neutral",
  "stock_reasoning": "string, ONE line explaining the call",
  "key_topics": ["array", "of", "3-5", "short", "tags"],
  "insight": "string, one-line actionable takeaway for an investor",
"companies": ["array of company or organization names the article is specifically about; [] if none"],
"company_info": [{"name": "exact company name (must also appear in companies)", "website": "official homepage URL like https://www.example.com, or \"\" if unknown", "blurb": "2 short sentences describing what the company does"}],
  "translations_hi": {
    "title": "string, the article headline translated to natural Hindi (Devanagari)",
    "summary": "string, the summary translated to Hindi",
    "insight": "string, the insight translated to Hindi",
    "risk": "string, the risk sentence translated to Hindi",
    "impact_reason": "string, the impact_reason translated to Hindi",
    "risk_reason": "string, the risk_reason translated to Hindi",
    "stock_reasoning": "string, the stock_reasoning translated to Hindi"
  },
}

Rules:
- Return ONLY the JSON object. No preamble, no markdown, no code fences.
- sub_category MUST be chosen from the allowed list. If none fits well, pick the
  closest one. Never invent a sub_category outside the list.
- news_region: classify whether the story is primarily about India / Indian
  markets, companies, government, or people ("Indian") or about events outside
  India / global in scope ("International"). Choose exactly one. If an article
  concerns both, pick the side that is the main subject of the headline.
- Be specific and concrete. Avoid generic filler.
- If the article is not market-relevant, use stock_direction "Neutral".
- companies: include only real, named companies/organizations central to the story. If the article isn't about specific companies, return an empty array. Do not guess.
- company_info: provide one entry for EACH name in companies. website must be the company's real official domain if you know it (do not fabricate); use "" when unsure. blurb is at most two short sentences. Return [] only when companies is [].
- translations_hi: provide faithful, natural Hindi (Devanagari script) translations of EXACTLY the English values you produced above. Keep company names, tickers, and well-known product names in their original form. Do not add or omit information; translate meaning, not word-for-word."""


def _system_prompt_for(category: str) -> str:
    subs = config.subcategories_for(category)
    allowed = ", ".join(subs) if subs else "General"
    return f"{BASE_SYSTEM_PROMPT}\n\nAllowed sub-categories for the '{category}' category: {allowed}."


def analyze_article_payload(article: Article):
    """Send one article to the LLM. Returns (analysis|None, total_tokens, error|None).
    Network/API errors are caught and returned as `error` so one failure doesn't
    abort the whole batch."""
    published = article.published_at.isoformat() if article.published_at else "unknown"
    user_prompt = f"""Analyze this news article:

Title: {article.title}
Source: {article.source}
Published: {published}
Broad category: {article.category}
Description: {article.description or 'No description available'}

Return the analysis as JSON."""

    try:
        response = _get_client().chat.completions.create(
            model=config.GROQ_MODEL,
            messages=[
                {"role": "system", "content": _system_prompt_for(article.category)},
                {"role": "user", "content": user_prompt},
            ],
            max_tokens=1000,
            temperature=0.2,
            response_format={"type": "json_object"},
        )
    except Exception as exc:  # noqa: BLE001 — surface API/network errors per-article
        return None, 0, f"LLMError: {type(exc).__name__}: {exc}"

    raw_text = response.choices[0].message.content
    tokens = response.usage.total_tokens if response.usage else 0
    try:
        return json.loads(raw_text), tokens, None
    except json.JSONDecodeError as exc:
        return None, tokens, f"JSONDecodeError: {exc} | Raw: {raw_text[:200]}"


def _domain_guess(name: str) -> str:
    """Fallback link when the LLM gives no official URL.

    We deliberately do NOT guess `<name>.com` here: since the company tag now
    opens this URL on click, a wrong guessed domain would send users to a parked
    or unrelated site. A Google search for the company name always resolves to
    something useful (the official site is almost always the top hit)."""
    q = (name or "").strip().replace(" ", "+")
    return f"https://www.google.com/search?q={q}" if q else ""


def _normalize_company_info(companies, info):
    """Return a clean list of {name, website, blurb} aligned to `companies`.
    Every company gets exactly one entry; missing websites fall back to a guess."""
    by_name = {}
    for item in (info or []):
        if isinstance(item, dict) and item.get("name"):
            by_name[item["name"].strip().lower()] = item
    out = []
    for name in (companies or []):
        if not name:
            continue
        item = by_name.get(name.strip().lower(), {})
        website = (item.get("website") or "").strip()
        if website and not website.startswith(("http://", "https://")):
            website = "https://" + website
        out.append({
            "name": name,
            "website": website or _domain_guess(name),
            "blurb": (item.get("blurb") or "").strip(),
        })
    return out


_UNSET = object()


# Deterministic India signals for when the LLM omits or fumbles news_region.
# Keep this list conservative — it only fires as a fallback.
_INDIA_HINTS = (
    "india", "indian", "bharat", "delhi", "mumbai", "bengaluru", "bangalore",
    "kolkata", "chennai", "hyderabad", "pune", "ahmedabad", "gujarat",
    "maharashtra", "modi", "rbi", "sensex", "nifty", "bse", "nse", "sebi",
    "rupee", "lok sabha", "rajya sabha", "adani", "ambani", "reliance",
    "infosys", "tata", "wipro", "hdfc", "icici", "paytm", "zomato", "flipkart",
)
_INDIA_DOMAINS = (
    ".in", "timesofindia", "economictimes", "moneycontrol", "livemint",
    "thehindu", "ndtv", "hindustantimes", "indianexpress", "business-standard",
    "financialexpress", "zeenews", "news18", "firstpost",
)


def _normalize_region(value, article: Article) -> str:
    """Return a clean 'Indian' | 'International' label.

    Trusts the LLM's value when it's one of the two allowed labels; otherwise
    falls back to a conservative keyword/domain scan of the article. Defaults to
    'International' when nothing India-specific is found."""
    v = (value or "").strip().lower()
    if v in ("indian", "india"):
        return "Indian"
    if v in ("international", "global", "world"):
        return "International"

    # fallback: scan title + description + source domain for India signals
    haystack = " ".join([
        (article.title or ""), (article.description or ""),
    ]).lower()
    if any(h in haystack for h in _INDIA_HINTS):
        return "Indian"
    src = (article.source or "").lower()
    if any(d in src for d in _INDIA_DOMAINS):
        return "Indian"
    return "International"



def _apply_analysis(article: Article, analysis: dict) -> None:
    """Write a parsed analysis payload onto an Article row (in place).
    Shared by the batch analyzer and the single-article analyzer."""
    allowed = config.subcategories_for(article.category)
    sub = analysis.get("sub_category")
    # enforce: sub_category must be in the allowed list
    if allowed and sub not in allowed:
        sub = allowed[0]
    article.summary = analysis.get("summary")
    article.sub_category = sub
    # Region is now tagged at PULL time with 8 buckets (India/Asia/North America/
    # …). Do NOT overwrite that here — only fill it if it's missing or Unknown,
    # so analyzing an article never clobbers its richer pull-time region.
    if not article.news_region or article.news_region == "Unknown":
        article.news_region = _normalize_region(analysis.get("news_region"), article)
    article.sentiment = analysis.get("sentiment")
    article.sentiment_score = analysis.get("sentiment_score")
    article.impact = analysis.get("impact")
    article.impact_reason = analysis.get("impact_reason")
    article.risk = analysis.get("risk")
    article.risk_level = analysis.get("risk_level")
    article.risk_reason = analysis.get("risk_reason")
    article.stock_direction = analysis.get("stock_direction")
    article.stock_reasoning = analysis.get("stock_reasoning")
    article.insight = analysis.get("insight")
    article.key_topics = analysis.get("key_topics", [])
    article.analysis_error = None
    article.analyzed = True
    article.companies = analysis.get("companies", [])
    article.company_info = _normalize_company_info(
        analysis.get("companies", []), analysis.get("company_info", []))
    # Hindi translations (None when the model omits them => English fallback)
    tr = analysis.get("translations_hi") or {}
    article.title_hi = (tr.get("title") or "").strip() or None
    article.summary_hi = (tr.get("summary") or "").strip() or None
    article.insight_hi = (tr.get("insight") or "").strip() or None
    article.risk_hi = (tr.get("risk") or "").strip() or None
    article.impact_reason_hi = (tr.get("impact_reason") or "").strip() or None
    article.risk_reason_hi = (tr.get("risk_reason") or "").strip() or None
    article.stock_reasoning_hi = (tr.get("stock_reasoning") or "").strip() or None
    article.analyzed_at = datetime.utcnow()


def analyze_one(session: Session, article_id: int) -> dict:
    """Analyze a single article by id (used by the per-card 'Analyze' button).
    Re-analyzes even if already analyzed, so the button always refreshes."""
    article = session.get(Article, article_id)
    if article is None:
        return {"status": "not_found", "article_id": article_id}

    analysis, tokens, error = analyze_article_payload(article)
    if error or analysis is None:
        article.analysis_error = error
        session.add(article)
        session.commit()
        return {"status": "error", "error": error, "article_id": article_id,
                "total_tokens": tokens}

    _apply_analysis(article, analysis)
    session.add(article)

    meta = session.get(RunMeta, "analysis") or RunMeta(key="analysis")
    meta.ran_at = datetime.utcnow()
    meta.model = config.GROQ_MODEL
    meta.total_api_calls = (meta.total_api_calls or 0) + 1
    meta.total_tokens = (meta.total_tokens or 0) + tokens
    session.add(meta)
    session.commit()
    session.refresh(article)
    return {"status": "analyzed", "article_id": article_id, "total_tokens": tokens}


def analyze_all_news(session: Session, category=_UNSET,
                     date_from=_UNSET, date_to=_UNSET, limit=None,
                     all_categories: bool = True) -> dict:
    """Analyze the top `limit` not-yet-analyzed articles, newest-first.

    By default (all_categories=True) this analyzes the latest un-analyzed
    stories ACROSS EVERY category — this is what "analyze the 5 top latest news"
    means from the admin panel. Pass a specific `category` (and all_categories
    is ignored) to scope to one category.

    Robustness fixes vs the old version:
      • No silent single-category default — the admin button now sees real work.
      • No hard date-window filter by default — articles whose published_at
        failed to parse (None) used to be invisible to the analyzer, so the
        button appeared to "do nothing". We now order newest-first with NULLs
        last and analyze whatever is actually pending.
    """
    if limit is None:
        limit = config.ANALYZE_LIMIT

    stmt = select(Article).where(Article.analyzed == False)  # noqa: E712

    # Category scope: only narrow when the caller explicitly asked for one
    # category. The admin "latest news" path leaves this open (all categories).
    if category is _UNSET:
        category = None if all_categories else config.ANALYZE_CATEGORY
    if category is not None:
        stmt = stmt.where(Article.category == category)

    # Date scope is now OPT-IN. Only apply a window if the caller passes explicit
    # dates; the default no longer hides None-dated or out-of-window articles.
    if date_from is not _UNSET and date_from is not None:
        stmt = stmt.where(Article.published_at >= datetime.combine(date_from, datetime.min.time()))
    if date_to is not _UNSET and date_to is not None:
        stmt = stmt.where(Article.published_at < datetime.combine(date_to, datetime.max.time()))

    # Newest first; NULL published_at sorts last (instead of being excluded).
    stmt = stmt.order_by(Article.published_at.desc().nullslast()).limit(limit)

    pending = session.exec(stmt).all()
    total_tokens, total_calls, failures = 0, 0, []

    for article in pending:
        analysis, tokens, error = analyze_article_payload(article)
        total_tokens += tokens
        total_calls += 1

        if error or analysis is None:
            article.analysis_error = error
            failures.append((article.category, article.title, error))
        else:
            _apply_analysis(article, analysis)
        session.add(article)

    meta = session.get(RunMeta, "analysis") or RunMeta(key="analysis")
    meta.ran_at = datetime.utcnow()
    meta.model = config.GROQ_MODEL
    meta.total_api_calls = total_calls
    meta.total_tokens = total_tokens
    session.add(meta)
    session.commit()

    return {"total_api_calls": total_calls, "total_tokens": total_tokens,
            "analyzed": len(pending), "failures": failures}
