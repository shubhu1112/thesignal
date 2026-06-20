"""Run the additive column migrations and report what the DB looks like after.

Usage (from the backend/ directory, with your .env present):
    python migrate.py

It is safe to run repeatedly: every ALTER uses IF NOT EXISTS, so existing
columns are left untouched and no data is lost.
"""
from sqlalchemy import text

from app.db import engine, _run_light_migrations

EXPECTED = [
    "company_info", "title_hi", "summary_hi", "insight_hi",
    "risk_hi", "impact_reason_hi", "risk_reason_hi", "stock_reasoning_hi",
    "news_region",
    "content_key",
]


def main() -> None:
    # 1) prove we can actually connect
    try:
        with engine.connect() as conn:
            db = conn.execute(text("SELECT current_database()")).scalar()
            print(f"[OK] connected to database: {db}")
    except Exception as exc:
        print(f"[FAIL] cannot connect to the database: {exc}")
        print("       -> check DATABASE_URL in backend/.env")
        return

    # 2) confirm the articles table exists
    with engine.connect() as conn:
        exists = conn.execute(text(
            "SELECT to_regclass('public.articles')"
        )).scalar()
    if not exists:
        print("[FAIL] table 'articles' does not exist yet.")
        print("       -> start the app once so create_all builds it, then re-run.")
        return
    print("[OK] table 'articles' exists")

    # 3) run the migrations
    print("[..] running additive migrations")
    _run_light_migrations()

    # 4) verify each expected column is now present
    with engine.connect() as conn:
        cols = {r[0] for r in conn.execute(text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'articles'"
        ))}
    print("\nColumn check:")
    all_ok = True
    for c in EXPECTED:
        present = c in cols
        all_ok = all_ok and present
        print(f"   {'✓' if present else '✗'} {c}")

    print("\n[DONE] all expected columns present." if all_ok
          else "\n[WARN] some columns are still missing — see the skipped messages above.")


if __name__ == "__main__":
    main()
