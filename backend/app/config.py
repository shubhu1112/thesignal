"""Central configuration. Values come from environment variables (.env) where
they are secret; non-secret defaults are inline. Load order: a .env file in the
backend/ dir is read at import time if python-dotenv is installed."""
import os
from datetime import date, datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(_ENV_PATH)
print(f"[CONFIG] loading .env from: {_ENV_PATH}  exists={_ENV_PATH.exists()}")
print(f"[CONFIG] provider keys — newsdata:{bool(os.getenv('NEWSDATA_API_KEY'))} "
      f"mediastack:{bool(os.getenv('MEDIASTACK_ACCESS_KEY'))} "
      f"currents:{bool(os.getenv('CURRENTS_API_KEY'))}")

def _get(key: str, default: str = "") -> str:
    return os.getenv(key, default)


# ── Database (PostgreSQL / pgAdmin) ──────────────────────────────────────────
# The real connection string (with your password) belongs in backend/.env as
# DATABASE_URL. The fallback below is a non-secret placeholder for local dev
# only — it intentionally does NOT contain a real password.
DATABASE_URL = _get(
    "DATABASE_URL",
    "postgresql+psycopg://postgres:CHANGE_ME@localhost:5432/categorized_news",
)

# ── News provider ────────────────────────────────────────────────────────────
NEWS_PROVIDER = _get("NEWS_PROVIDER", "newsdata")
NEWSDATA_API_KEY = _get("NEWSDATA_API_KEY", "")
MEDIASTACK_ACCESS_KEY = _get("MEDIASTACK_ACCESS_KEY", "")
CURRENTS_API_KEY = _get("CURRENTS_API_KEY", "")

# Order in which providers are queried by the daily multi-provider job.
# With first-provider-wins dedup, earlier providers own a story; later
# providers only contribute stories the earlier ones didn't have.
# Comma-separated in .env, e.g. PROVIDER_PRIORITY=newsdata,currents,mediastack
PROVIDER_PRIORITY = [p.strip() for p in
                     _get("PROVIDER_PRIORITY", "rss,newsdata,currents,mediastack").split(",")
                     if p.strip()]

# ── Groq LLM (OpenAI-compatible) ─────────────────────────────────────────────
GROQ_API_KEY = _get("GROQ_API_KEY", "")
GROQ_BASE_URL = _get("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
GROQ_MODEL = _get("GROQ_MODEL", "llama-3.3-70b-versatile")

# ── Open-source news APIs (all OPTIONAL) ─────────────────────────────────────
# These keyless/key-optional sources extend the Signal pipeline. Leave blank to
# run keyless (lower rate limits / some sources skip). Set in .env to raise caps.
#   NCBI_API_KEY      — PubMed/Entrez higher rate limit (optional)
#   NASA_API_KEY      — api.nasa.gov; defaults to public 'DEMO_KEY' if unset
#   CONGRESS_API_KEY  — Congress.gov REQUIRES a key; source is skipped if blank
#   OPENALEX_MAILTO   — contact email for OpenAlex 'polite pool' (recommended)
NCBI_API_KEY = _get("NCBI_API_KEY", "")
NASA_API_KEY = _get("NASA_API_KEY", "")
CONGRESS_API_KEY = _get("CONGRESS_API_KEY", "")
OPENALEX_MAILTO = _get("OPENALEX_MAILTO", "")

# ── Fetch / analysis scope ───────────────────────────────────────────────────
DEFAULT_CATEGORIES = ["business", "technology", "science", "health", "politics",
                      "sports", "world", "entertainment", "environment", "food"]
ANALYZE_CATEGORY = "technology"      # default broad category for the pipeline
FETCH_LIMIT = 10                   # pull 10 articles per category
ANALYZE_LIMIT = 5                  # analyze only 5 (saves Groq credits)
DATE_FROM = date(2026, 5, 10)
CACHE_MAX_AGE_HOURS = float(_get("CACHE_MAX_AGE_HOURS", "6"))

# ── Free-tier provider limits (verified 2026) ────────────────────────────────
# These guard rails keep each provider inside its free quota. They are advisory
# caps the fetch loop respects; raise them only if you upgrade the plan.
#
#   NewsData.io free:  200 credits/DAY, 10 articles/credit, 30 credits/15min,
#                      12h delay, 100-char query limit.
#   Mediastack free:   ~100 requests/MONTH (official) — extremely small; treat
#                      as a supplement, not a daily-all-categories source.
#   Currents free:     1,000 requests/DAY, no card. Generous — fine for all
#                      categories daily. 1 request per category (no paging here).
#
# PROVIDER_LIMITS[name] = {
#   "daily_credits": max API calls to spend per provider per scheduler run,
#   "articles_per_request": how many articles one call returns (for budgeting),
#   "max_pages": pagination cap per category fetch (each page = 1 credit),
# }
PROVIDER_LIMITS = {
    "newsdata": {
        "daily_credits": int(_get("NEWSDATA_DAILY_CREDITS", "150")),  # under 200/day
        "articles_per_request": 10,
        "max_pages": int(_get("NEWSDATA_MAX_PAGES", "3")),            # was 10 — too greedy
    },
    "mediastack": {
        # 100/month ≈ 3/day; keep it to a couple categories at most.
        "daily_credits": int(_get("MEDIASTACK_DAILY_CREDITS", "3")),
        "articles_per_request": 25,
        "max_pages": int(_get("MEDIASTACK_MAX_PAGES", "1")),
    },
    "currents": {
        # 1,000/day is plenty; one request per category, generous budget.
        "daily_credits": int(_get("CURRENTS_DAILY_CREDITS", "100")),
        "articles_per_request": int(_get("CURRENTS_PAGE_SIZE", "30")),
        "max_pages": int(_get("CURRENTS_MAX_PAGES", "1")),
    },
    "rss": {
        # RSS is free and keyless — no quota to respect. Pull deep: this many
        # articles per category per run (override with RSS_FETCH_LIMIT in .env).
        "fetch_limit": int(_get("RSS_FETCH_LIMIT", "50")),
        "daily_credits": 99999,
        "articles_per_request": 100,
        "max_pages": 1,
    },
}


def provider_limit(name: str, key: str, default=0):
    return PROVIDER_LIMITS.get(name, {}).get(key, default)


def date_to_today() -> date:
    return datetime.now(timezone.utc).date()


# ── Auth / JWT ───────────────────────────────────────────────────────────────
JWT_SECRET = _get("JWT_SECRET", "CHANGE_ME_dev_only_not_for_production")
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7   # 7 days

# ── Email OTP ────────────────────────────────────────────────────────────────
OTP_LENGTH = 6
OTP_EXPIRE_MINUTES = 10
OTP_MAX_ATTEMPTS = 5
# SMTP — fill these in your .env to actually send mail. If SMTP_HOST is empty,
# the app runs in DEV mode and prints the OTP to the console instead of emailing.
SMTP_HOST = _get("SMTP_HOST", "")
SMTP_PORT = int(_get("SMTP_PORT", "587"))
SMTP_USER = _get("SMTP_USER", "")
SMTP_PASSWORD = _get("SMTP_PASSWORD", "")
SMTP_FROM = _get("SMTP_FROM", "no-reply@newsanalyzer.local")

# ── Subscription tiers ───────────────────────────────────────────────────────
# `categories` controls which news categories a plan may access.
# Technology is a paid-tier category per the product spec.
PLANS = {
    "free": {
        "name": "Free",
        "price_usd": 0,
        "analyze_limit": 5,
        "categories": ["technology"],
    },
    "pro": {
        "name": "Pro",
        "price_usd": 9,
        "analyze_limit": 25,
        "categories": ["business", "technology", "science", "health",
                       "world", "politics"],
    },
    "max": {
        "name": "Max",
        "price_usd": 29,
        "analyze_limit": 50,
        "categories": DEFAULT_CATEGORIES,
    },
}
DEFAULT_PLAN = "free"


# ── Admin access ─────────────────────────────────────────────────────────────
# Comma-separated emails in ADMIN_EMAILS env var are auto-promoted to admin on
# login (and granted the 'max' plan). The admin dashboard (Pull News, Run
# Analysis, user management, system controls) is gated to these accounts.
ADMIN_EMAILS = [
    e.strip().lower()
    for e in _get("ADMIN_EMAILS", "").split(",")
    if e.strip()
]


# ── Sub-categories per main category ─────────────────────────────────────────
# The LLM is instructed to classify each article into exactly one of these for
# its main category. Single source of truth: the prompt and the grouping
# endpoints both read from here, so updating the taxonomy only happens here.
SUBCATEGORIES = {
    "business": ["Stock Market", "Economy", "Banking", "Finance", "Startups",
                 "Corporate News", "Real Estate", "Cryptocurrency",
                 "Mergers & Acquisitions", "Retail", "Layoffs"],
    "technology": ["Artificial Intelligence", "Cybersecurity", "Software",
                   "Hardware", "Cloud Computing", "Mobile Technology",
                   "Consumer Electronics", "Blockchain", "Social Media",
                   "Tech Startups", "Layoffs"],
    "science": ["Space", "Astronomy", "Physics", "Biology", "Chemistry",
                "Climate Science", "Research", "Genetics", "Neuroscience",
                "Scientific Discoveries"],
    "health": ["Public Health", "Medicine", "Mental Health", "Nutrition",
               "Fitness", "Diseases", "Healthcare Industry", "Medical Research",
               "Vaccines", "Wellness"],
    "politics": ["Elections", "Government", "Policy", "Legislation", "Diplomacy",
                 "Political Parties", "Public Affairs", "National Security",
                 "International Relations", "Political Analysis"],
    "sports": ["Football", "Cricket", "Basketball", "Tennis", "Olympics",
               "Motorsports", "Esports", "Athletics", "Baseball",
               "Sports Business"],
    "world": ["International Affairs", "Global Economy", "Conflicts", "Diplomacy",
              "Human Rights", "Migration", "Global Health", "Regional News",
              "Trade", "Geopolitics"],
    "entertainment": ["Movies", "Television", "Music", "Celebrities",
                       "Streaming", "Gaming", "Awards", "Pop Culture", "Theater",
                       "Digital Creators"],
    "environment": ["Climate Change", "Conservation", "Renewable Energy",
                    "Pollution", "Wildlife", "Sustainability",
                    "Natural Disasters", "Environmental Policy",
                    "Green Technology", "Water Resources"],
    "food": ["Restaurants", "Recipes", "Nutrition", "Food Industry",
             "Agriculture", "Food Safety", "Beverages", "Food Trends",
             "Organic Food", "Culinary Culture"],
}


def subcategories_for(category: str):
    return SUBCATEGORIES.get(category, [])

# ── Market ticker (yfinance / Yahoo Finance — no API key needed) ──────────────
MARKET_API_KEY = _get("MARKET_API_KEY", "")   # kept harmless; yfinance needs no key
 
# Yahoo Finance symbols. Edit labels/symbols freely; failing ones are skipped.
MARKET_SYMBOLS = [
    {"symbol": "^NSEI",   "label": "Nifty 50"},
    {"symbol": "^BSESN",  "label": "Sensex"},
    {"symbol": "INR=X",   "label": "USD/INR"},
    {"symbol": "^GSPC",   "label": "S&P 500"},
    {"symbol": "^IXIC",   "label": "Nasdaq"},
]
