"""Database models (SQLModel tables).

- Article : one news article + full LLM analysis (incl. sub_category).
- User    : an account; passwordless (email OTP). Has a subscription plan.
- OtpCode : short-lived one-time codes for login/signup.
- RunMeta : last-run metadata for the 'fetch' and 'analysis' jobs.
"""
from datetime import datetime
from typing import List, Optional

from sqlalchemy import Column
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


class Article(SQLModel, table=True):
    __tablename__ = "articles"

    id: Optional[int] = Field(default=None, primary_key=True)
    url: str = Field(index=True, unique=True)
    # NEW: cross-provider dedup. dedup_key is a hash of the normalized title
    # (URL-normalized as fallback); it is unique so the same story arriving from
    # a second provider is recognized and skipped. source_provider records which
    # provider first brought the story in.
    dedup_key: Optional[str] = Field(default=None, index=True, unique=True)
    # NEW: description/summary-based key. Indexed (NOT unique — many rows may
    # have no usable blurb). Lets ingest skip a story when EITHER its title key
    # OR its content key already exists in the DB.
    content_key: Optional[str] = Field(default=None, index=True)
    # NEW: fuzzy title key (sorted significant title tokens). Indexed, NOT unique.
    # Catches reordered/lightly-reworded headlines cheaply at the hash layer so
    # they never reach the expensive semantic dedup pass.
    fuzzy_key: Optional[str] = Field(default=None, index=True)
    source_provider: Optional[str] = Field(default=None, index=True)
    key_topics: List[str] = Field(default_factory=list, sa_column=Column(JSONB))
    companies: List[str] = Field(default_factory=list, sa_column=Column(JSONB))   # NEW
    # NEW: per-company metadata for hover cards.
    # Shape: [{"name": str, "website": str, "blurb": str}, ...]
    company_info: List[dict] = Field(default_factory=list, sa_column=Column(JSONB))

    # raw news fields
    title: str = ""
    source: str = ""
    description: str = ""
    published_at: Optional[datetime] = Field(default=None, index=True)
    category: str = Field(default="general", index=True)
    sub_category: Optional[str] = Field(default=None, index=True)

    # NEW: geographic scope of the story — "Indian" | "International" | "Unknown".
    # Populated at analysis time (LLM + deterministic fallback). Legacy rows that
    # were analyzed before this column existed stay "Unknown" until re-analyzed.
    news_region: Optional[str] = Field(default="Unknown", index=True)

    # NEW: detected language of the article (ISO-ish code, e.g. "en", "hi").
    # Tagged at PULL time from the feed/text — independent of analysis.
    language: Optional[str] = Field(default=None, index=True)

    # LLM analysis
    summary: Optional[str] = None
    sentiment: Optional[str] = Field(default=None, index=True)
    sentiment_score: Optional[float] = None
    impact: Optional[str] = Field(default=None, index=True)
    impact_reason: Optional[str] = None
    risk: Optional[str] = None
    risk_level: Optional[str] = Field(default=None, index=True)
    risk_reason: Optional[str] = None
    stock_direction: Optional[str] = Field(default=None, index=True)
    stock_reasoning: Optional[str] = None
    insight: Optional[str] = None
    key_topics: List[str] = Field(default_factory=list, sa_column=Column(JSONB))

    # NEW: Hindi translations (populated at analysis time for new articles only).
    # Enum-like fields (sentiment/impact/risk_level/stock_direction) are not
    # translated — they're styled labels, not prose. Null => fall back to English.
    title_hi: Optional[str] = None
    summary_hi: Optional[str] = None
    insight_hi: Optional[str] = None
    risk_hi: Optional[str] = None
    impact_reason_hi: Optional[str] = None
    risk_reason_hi: Optional[str] = None
    stock_reasoning_hi: Optional[str] = None

    analysis_error: Optional[str] = None
    analyzed: bool = Field(default=False, index=True)

    fetched_at: datetime = Field(default_factory=datetime.utcnow)
    analyzed_at: Optional[datetime] = Field(default=None)


class User(SQLModel, table=True):
    __tablename__ = "users"

    id: Optional[int] = Field(default=None, primary_key=True)
    email: str = Field(index=True, unique=True)
    full_name: Optional[str] = None

    plan: str = Field(default="free", index=True)   # free | pro | max
    is_active: bool = Field(default=True)
    is_verified: bool = Field(default=False)        # set true after first OTP login
    is_admin: bool = Field(default=False, index=True)  # admin dashboard access

    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_login_at: Optional[datetime] = Field(default=None)

    # NEW: personalized companies the user follows (subscription-gated feature).
    # Drives the per-company analytics dashboard and the daily digest.
    personalized_companies: List[str] = Field(default_factory=list,
                                              sa_column=Column(JSONB))
    # NEW: daily-digest preferences
    digest_enabled: bool = Field(default=False)
    digest_channel: str = Field(default="email")    # email | whatsapp (stub)
    whatsapp_number: Optional[str] = Field(default=None)
    digest_last_sent_at: Optional[datetime] = Field(default=None)


class Watchlist(SQLModel, table=True):
    """A stock symbol a user follows on their watchlist page (yfinance quotes)."""
    __tablename__ = "watchlist"

    id: Optional[int] = Field(default=None, primary_key=True)
    user_email: str = Field(index=True)
    symbol: str = Field(index=True)                 # yfinance symbol e.g. RELIANCE.NS
    label: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)


class OtpCode(SQLModel, table=True):
    __tablename__ = "otp_codes"

    id: Optional[int] = Field(default=None, primary_key=True)
    email: str = Field(index=True)
    code_hash: str                                  # hashed, never plaintext
    expires_at: datetime
    attempts: int = Field(default=0)
    consumed: bool = Field(default=False)
    created_at: datetime = Field(default_factory=datetime.utcnow)


class RunMeta(SQLModel, table=True):
    __tablename__ = "run_meta"

    key: str = Field(primary_key=True)   # "fetch" | "analysis"
    ran_at: datetime = Field(default_factory=datetime.utcnow)
    model: Optional[str] = None
    total_api_calls: int = 0
    total_tokens: int = 0


class ApiKey(SQLModel, table=True):
    """A customer-facing API key for pulling article data programmatically.
    The full key is shown once at creation; only its sha256 hash is stored."""
    __tablename__ = "api_keys"

    id: Optional[int] = Field(default=None, primary_key=True)
    user_email: str = Field(index=True)        # owner (ties to users.email)
    key_prefix: str                            # shown in UI, e.g. 'sk_live_a8f3'
    key_hash: str = Field(index=True, unique=True)
    label: Optional[str] = "default"
    active: bool = Field(default=True)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_used_at: Optional[datetime] = Field(default=None)


class ApiUsage(SQLModel, table=True):
    """Per-key, per-day call counter for tiered rate limiting."""
    __tablename__ = "api_usage"

    id: Optional[int] = Field(default=None, primary_key=True)
    key_id: int = Field(index=True)
    day: str = Field(index=True)               # 'YYYY-MM-DD'
    calls: int = Field(default=0)
