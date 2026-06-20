"""Check that the live database matches what the code expects, and fix any gaps.

Run from the backend/ directory with your .env present:

    python align_db.py            # report only
    python align_db.py --fix      # report, then add any missing columns/indexes

Safe to run repeatedly. It never drops or alters existing columns or data — it
only ADDs columns/indexes the current code needs but the table lacks.
"""
import sys

from sqlalchemy import text

from app.db import engine, _run_light_migrations, _backfill_dedup_keys
from app.models import Article


def live_columns() -> set:
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'articles'"
        ))
        return {r[0] for r in rows}


def main() -> None:
    do_fix = "--fix" in sys.argv

    # connectivity
    try:
        with engine.connect() as conn:
            db = conn.execute(text("SELECT current_database()")).scalar()
        print(f"[OK] connected to '{db}'")
    except Exception as exc:
        print(f"[FAIL] cannot connect: {exc}")
        print("       check DATABASE_URL in backend/.env")
        return

    # table present?
    with engine.connect() as conn:
        if not conn.execute(text("SELECT to_regclass('public.articles')")).scalar():
            print("[FAIL] table 'articles' does not exist.")
            print("       start the app once (create_all builds it), then re-run.")
            return

    expected = {c.name for c in Article.__table__.columns}
    have = live_columns()
    missing = sorted(expected - have)
    extra = sorted(have - expected)

    print(f"\nExpected columns: {len(expected)}")
    print(f"Present in DB:    {len(have)}")

    if missing:
        print(f"\n[!] MISSING in DB ({len(missing)}):")
        for c in missing:
            print(f"     - {c}")
    else:
        print("\n[OK] no missing columns — schema is aligned.")

    if extra:
        # extra columns are harmless (old fields the code no longer maps); just note them
        print(f"\n[i] Extra columns in DB not used by the model ({len(extra)}):")
        for c in extra:
            print(f"     - {c}   (left untouched)")

    if missing and do_fix:
        print("\n[..] applying migrations to add missing columns")
        _run_light_migrations()
        _backfill_dedup_keys()
        after = live_columns()
        still = sorted(expected - after)
        if still:
            print(f"[WARN] still missing after fix: {still}")
            print("       (these may not be covered by _run_light_migrations — tell me)")
        else:
            print("[DONE] all expected columns now present.")
    elif missing:
        print("\nRun with --fix to add the missing columns:")
        print("    python align_db.py --fix")


if __name__ == "__main__":
    main()
