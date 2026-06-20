#!/usr/bin/env python3
"""One-time re-classification of news_region for ALL existing articles.

Older articles were tagged with the old two-value system (Indian/International)
or 'Unknown'. This re-runs the new 8-region classifier (India, Asia, North
America, South America, Europe, Africa, Oceania, Middle East) over every row
using its title + description + source.

Run once after upgrading:
    cd backend && python reclassify_regions.py
"""
from sqlmodel import Session, select

from app.db import engine
from app.models import Article
from app.signal_pipeline import _classify_region


def main():
    with Session(engine) as s:
        rows = s.exec(select(Article)).all()
        changed = 0
        for a in rows:
            new = _classify_region(a.title or "", a.description or "", a.source or "")
            if new != a.news_region:
                a.news_region = new
                s.add(a)
                changed += 1
        s.commit()
        print(f"[reclassify] updated {changed} of {len(rows)} articles")
        # show the new distribution
        from collections import Counter
        dist = Counter((a.news_region or "Unknown") for a in rows)
        for r, c in dist.most_common():
            print(f"   {r:16} {c}")


if __name__ == "__main__":
    main()
