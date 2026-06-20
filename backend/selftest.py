"""Offline self-test — exercises the pure logic with NO network and NO API keys.

Run from the backend/ directory:
    python selftest.py

It verifies the parts most likely to break silently:
  - cross-provider de-duplication (URL + title normalization, key collisions)
  - company_info normalization + website fallback
  - provider registry and per-provider limits
  - category mapping for Currents

It does NOT hit any news API or the database, so it's free and instant.
A nonzero exit code means something failed.
"""
import os
import sys

# a dummy key lets analysis_service import (it builds an OpenAI client at import)
os.environ.setdefault("GROQ_API_KEY", "selftest_dummy")

FAIL = []


def check(label, cond):
    print(f"  {'PASS' if cond else 'FAIL'}  {label}")
    if not cond:
        FAIL.append(label)


def test_dedup():
    print("\n[dedup]")
    from app.dedup import normalize_url, normalize_title, make_dedup_key, make_content_key

    check("strips tracking params + www + trailing slash",
          normalize_url("https://www.Reuters.com/world/x/?utm_source=a&ref=b")
          == "https://reuters.com/world/x")
    check("title normalized (case/punct/space)",
          normalize_title("Apple  Unveils NEW iPhone!!!") == "apple unveils new iphone")
    # same story, different providers/URLs -> same key
    k1 = make_dedup_key("Apple Unveils New iPhone", "https://reuters.com/a?utm_source=x")
    k2 = make_dedup_key("apple unveils new iphone", "https://apnews.com/b?ref=y")
    check("same headline across providers -> same key", k1 == k2)
    # different stories -> different keys
    k3 = make_dedup_key("Google launches AI model", "https://x.com/g")
    check("different stories -> different keys", k3 != k1)
    # url fallback ignores scheme
    k4 = make_dedup_key("", "https://www.site.com/x/?utm_medium=rss")
    k5 = make_dedup_key("", "http://site.com/x")
    check("url fallback matches across http/https", k4 == k5)
    # content key: same description (modulo case/punct) -> same key
    c1 = make_content_key("Reliance Industries posted its highest ever quarterly profit.")
    c2 = make_content_key("reliance industries posted its highest ever quarterly profit")
    check("same description -> same content key", c1 and c1 == c2)
    # different descriptions -> different keys
    c3 = make_content_key("Infosys signed a large multi-year deal with a bank.")
    check("different descriptions -> different content keys", c3 != c1)
    # trivially short / empty blurbs produce no key (won't falsely collide)
    check("empty description -> no content key", make_content_key("") == "")
    check("very short description -> no content key", make_content_key("read more") == "")


def test_company_info():
    print("\n[company_info]")
    from app.analysis_service import _normalize_company_info, _domain_guess

    out = _normalize_company_info(
        ["Apple", "Foo Bar Ltd"],
        [{"name": "Apple", "website": "apple.com", "blurb": "Makes phones."}],
    )
    check("provided website gets https scheme", out[0]["website"] == "https://apple.com")
    check("blurb preserved", out[0]["blurb"].startswith("Makes phones"))
    check("missing website falls back to a link", out[1]["website"].startswith("http"))
    check("fallback is a search link (not guessed .com)",
          "google.com/search" in _domain_guess("Some Unknown Co"))
    check("empty companies -> empty list", _normalize_company_info([], []) == [])


def test_providers():
    print("\n[providers]")
    from app.providers import _PROVIDERS, CurrentsProvider
    from app import config

    for name in ("newsdata", "mediastack", "currents"):
        check(f"{name} is registered", name in _PROVIDERS)

    # currents normalize handles its real response shape
    n = CurrentsProvider()._normalize({
        "title": "T", "description": "d",
        "url": "https://www.bbc.com/news/abc",
        "author": "x", "category": ["technology", "business"],
        "published": "2026-06-01 10:00:00 +0000",
    })
    check("currents source derived from domain", n["source"] == "bbc.com")
    check("currents takes first category from list", n["category"] == "technology")
    check("currents reads `published` field", n["published_at"].startswith("2026-06-01"))

    for name in ("newsdata", "mediastack", "currents"):
        dc = config.provider_limit(name, "daily_credits", 0)
        check(f"{name} has a positive daily_credits budget", dc > 0)

    # rss provider — no key, covers tech/business/sports/science
    from app.providers import RSSProvider
    check("rss is registered", "rss" in _PROVIDERS)
    rss = RSSProvider()
    cats = {c for _s, c, _u in rss._FEEDS}
    check("rss covers technology, business, sports, science",
          {"technology", "business", "sports", "science"}.issubset(cats))
    rn = rss._normalize_entry(
        {"link": "http://e/1", "title": "Headline", "summary": "body"},
        "Economic Times", "business")
    check("rss normalizes to the provider shape",
          rn["url"] == "http://e/1" and rn["category"] == "business" and rn["source"] == "Economic Times")
    check("rss drops entries with no link",
          rss._normalize_entry({"title": "x"}, "S", "business") is None)
    check("rss returns nothing for an unsupported category",
          rss.fetch(query="", category="politics") == [])


def test_region():
    print("\n[news_region]")
    from app.analysis_service import _normalize_region
    from app.models import Article

    a = Article(url="u1", title="RBI holds repo rate steady", description="", source="reuters")
    check("LLM 'Indian' trusted", _normalize_region("Indian", a) == "Indian")
    check("LLM 'International' trusted", _normalize_region("International", a) == "International")
    check("fallback detects India keyword in title",
          _normalize_region("", a) == "Indian")
    b = Article(url="u2", title="Fed signals rate cut", description="US markets rally", source="bloomberg")
    check("fallback defaults to International when no India signal",
          _normalize_region(None, b) == "International")
    c = Article(url="u3", title="Local sports recap", description="", source="timesofindia.com")
    check("fallback detects India via source domain",
          _normalize_region("", c) == "Indian")


def test_lang():
    print("\n[language fallback]")
    # Read main.py as text (no import) to confirm the serializer exposes the
    # Hindi fields, so the EN/HI toggle has data to switch to.
    import os
    main_path = os.path.join(os.path.dirname(__file__), "app", "main.py")
    with open(main_path, encoding="utf-8") as fh:
        src = fh.read()
    for f in ("summary_hi", "title_hi", "insight_hi", "news_region", '"id"', '"analyzed"'):
        check(f"serializer exposes {f}", f in src)
    # per-card analyze + content-key dedup wiring is present
    check("single-article analyze endpoint present", "/api/analyze/{article_id}" in src)
    asvc_path = os.path.join(os.path.dirname(__file__), "app", "analysis_service.py")
    with open(asvc_path, encoding="utf-8") as fh:
        asrc = fh.read()
    check("analyze_one helper present", "def analyze_one(" in asrc)
    check("shared _apply_analysis helper present", "def _apply_analysis(" in asrc)


def main():
    print("=" * 56)
    print("OFFLINE SELF-TEST (no network, no API credits used)")
    print("=" * 56)
    test_dedup()
    test_company_info()
    test_providers()
    test_region()
    test_lang()
    print("\n" + "=" * 56)
    if FAIL:
        print(f"{len(FAIL)} CHECK(S) FAILED:")
        for f in FAIL:
            print(f"   - {f}")
        sys.exit(1)
    print("ALL OFFLINE CHECKS PASSED")


if __name__ == "__main__":
    main()
