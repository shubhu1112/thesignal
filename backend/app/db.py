"""Database engine and session management."""
from sqlalchemy import text
from sqlmodel import Session, SQLModel, create_engine

from . import config

engine = create_engine(config.DATABASE_URL, echo=False, pool_pre_ping=True)


def _run_light_migrations() -> None:
    """Idempotent, additive column migrations for existing databases.
    SQLModel's create_all won't ALTER an existing table, so new columns are
    added here with IF NOT EXISTS (Postgres)."""
    stmts = [
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS company_info JSONB DEFAULT '[]'::jsonb",
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS impact_reason TEXT",
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS title_hi TEXT",
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS summary_hi TEXT",
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS insight_hi TEXT",
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS risk_hi TEXT",
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS impact_reason_hi TEXT",
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS risk_reason_hi TEXT",
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS stock_reasoning_hi TEXT",
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS dedup_key VARCHAR",
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS source_provider VARCHAR",
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS news_region VARCHAR DEFAULT 'Unknown'",
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS content_key VARCHAR",
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS fuzzy_key VARCHAR",
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS language VARCHAR",
        # users: admin dashboard access flag
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_admin BOOLEAN DEFAULT FALSE",
        "CREATE INDEX IF NOT EXISTS ix_users_is_admin ON users (is_admin)",
        "CREATE INDEX IF NOT EXISTS ix_articles_dedup_key ON articles (dedup_key)",
        "CREATE INDEX IF NOT EXISTS ix_articles_news_region ON articles (news_region)",
        "CREATE INDEX IF NOT EXISTS ix_articles_content_key ON articles (content_key)",
        "CREATE INDEX IF NOT EXISTS ix_articles_fuzzy_key ON articles (fuzzy_key)",
        "CREATE INDEX IF NOT EXISTS ix_articles_language ON articles (language)",
        # ── SCALE: composite + sort indexes matching the dashboard's real
        #    query patterns. With lakhs of rows these turn the heavy
        #    /api/by-subcategory, /api/by-date, /api/articles and /api/companies
        #    queries from full scans into index range scans.
        # published_at DESC drives every "newest-first" feed and the date picker.
        "CREATE INDEX IF NOT EXISTS ix_articles_published_at_desc ON articles (published_at DESC NULLS LAST)",
        # by-subcategory filters on region/language then orders by published_at.
        "CREATE INDEX IF NOT EXISTS ix_articles_region_pub ON articles (news_region, published_at DESC)",
        "CREATE INDEX IF NOT EXISTS ix_articles_lang_pub ON articles (language, published_at DESC)",
        # category + sub_category grouping (true-counts GROUP BY).
        "CREATE INDEX IF NOT EXISTS ix_articles_cat_subcat ON articles (category, sub_category)",
        # /api/companies scans newest ANALYZED rows.
        "CREATE INDEX IF NOT EXISTS ix_articles_analyzed_at ON articles (analyzed, analyzed_at DESC)",
        # NEW: user personalization + digest preference columns
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS personalized_companies JSONB DEFAULT '[]'::jsonb",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS digest_enabled BOOLEAN DEFAULT FALSE",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS digest_channel VARCHAR DEFAULT 'email'",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS whatsapp_number VARCHAR",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS digest_last_sent_at TIMESTAMP",
    ]
    with engine.begin() as conn:
        for s in stmts:
            try:
                conn.execute(text(s))
            except Exception as exc:  # noqa: BLE001 — non-Postgres or perms; skip quietly
                print(f"[DB] migration skipped: {exc}")


def _backfill_dedup_keys(batch: int = 5000) -> None:
    """Populate dedup_key for existing rows that predate the column, so legacy
    articles participate in cross-provider de-duplication. Runs only on rows
    where dedup_key is NULL.

    SCALE: processes at most `batch` rows per startup (newest first) instead of
    loading the entire keyless backlog into memory. On a large DB this keeps
    startup fast; remaining rows get keyed over subsequent restarts (or run
    `python migrate.py` repeatedly to drain the backlog).
    """
    from sqlmodel import select
    from .dedup import make_dedup_key
    from .models import Article
    try:
        with Session(engine) as session:
            rows = session.exec(
                select(Article).where(Article.dedup_key.is_(None))
                .order_by(Article.id.desc()).limit(batch)
            ).all()
            if not rows:
                return
            n = 0
            seen = set()
            for a in rows:
                key = make_dedup_key(a.title or "", a.url or "")
                # don't assign a key that already exists among legacy rows —
                # leave the later copy keyless rather than risk a clash
                if key in seen:
                    continue
                seen.add(key)
                a.dedup_key = key
                if not a.source_provider:
                    a.source_provider = "legacy"
                session.add(a)
                n += 1
            if n:
                session.commit()
                print(f"[DB] backfilled dedup_key for {n} existing article(s)")
    except Exception as exc:  # noqa: BLE001
        print(f"[DB] dedup backfill skipped: {exc}")


def create_db_and_tables() -> None:
    from . import models  # noqa: F401  (registers tables on metadata)
    SQLModel.metadata.create_all(engine)
    _run_light_migrations()
    _backfill_dedup_keys()


def get_session():
    with Session(engine) as session:
        yield session
