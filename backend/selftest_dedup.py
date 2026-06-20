"""selftest_dedup.py — cross-check the NLP + ML de-duplication, offline & free.

Run from the backend/ directory:
    python selftest_dedup.py          # quiet, just PASS/FAIL
    DEDUP_DEBUG=1 python selftest_dedup.py   # loud: narrates every NLP/ML step

It exercises ONLY the semantic layer (no DB, no network, no API keys). Each case
is labeled with whether it tests the NLP step, the ML step, or a gate, so you can
see exactly what is being verified. A nonzero exit code means something failed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from datetime import datetime


def _parse_dt(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def main():
    from app.semantic_dedup import SemanticDeduper, _nlp_normalize

    print("=" * 64)
    print("NLP / ML DE-DUP CROSS-CHECK  (offline, no credits used)")
    print("=" * 64)

    fails = []

    # ── Part A: NLP step in isolation (text cleaning) ────────────────────────
    print("\n[NLP] text normalization")
    nlp_cases = [
        ("lowercases + strips punctuation",
         "Apple Unveils the NEW iPhone!", "apple unveils iphone"),
        ("removes stopwords (the, with, of)",
         "the future of AI with data", "future ai data"),
    ]
    for label, raw, expected in nlp_cases:
        got = _nlp_normalize(raw)
        ok = got == expected
        print(f"  {'PASS' if ok else 'FAIL'}  {label}")
        if not ok:
            print(f"        got '{got}'  expected '{expected}'")
            fails.append(label)

    # ── Part B: ML step + gates (duplicate decisions) ────────────────────────
    print("\n[ML] TF-IDF + cosine duplicate decisions")
    now = "2026-06-10T12:00:00+00:00"
    five_days_earlier = "2026-06-05T12:00:00+00:00"

    d = SemanticDeduper(_parse_dt)
    if not d.enabled:
        print("  FAIL  scikit-learn not installed — ML layer is OFF")
        sys.exit(1)

    ml_cases = [
        # (label, title, description, published_at, expect_duplicate)
        ("first story is always kept",
         "Apple unveils new iPhone with AI features",
         "Apple today announced its latest iPhone with artificial intelligence.",
         now, False),
        ("unrelated story is kept (low similarity)",
         "India wins cricket world cup final against Australia",
         "India defeated Australia in a cricket world cup final in Mumbai.",
         now, False),
        ("near-identical rewrite is flagged duplicate",
         "Apple unveils new iPhone with AI features today",
         "Apple announced its latest iPhone packed with artificial intelligence features.",
         now, True),
        ("time gate: similar wording 5 days apart is kept",
         "Apple debuts iPhone with AI features",
         "Apple announced its newest iPhone with artificial intelligence.",
         five_days_earlier, False),
    ]
    for label, title, desc, pub, expect in ml_cases:
        got = d.is_duplicate(title, desc, pub)
        ok = got == expect
        print(f"  {'PASS' if ok else 'FAIL'}  {label}")
        if not ok:
            print(f"        got duplicate={got}  expected {expect}")
            fails.append(label)

    print("\n" + "-" * 64)
    print(f"  {d.summary_line()}")
    print("-" * 64)

    if fails:
        print(f"\n{len(fails)} CHECK(S) FAILED")
        sys.exit(1)
    print("\nALL CHECKS PASSED")


if __name__ == "__main__":
    main()
