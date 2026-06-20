"""DEPRECATED — replaced by signal_pipeline.py.

The high-volume 'Pull News' engine now lives in signal_pipeline.py (RSS +
Google News + GDELT), wired to /api/refresh. This stub remains only so the
legacy news_service functions that referenced the old provider classes don't
raise on import. It is not used by the active pull path.
"""
from typing import List


class NewsProvider:
    name = "noop"

    def fetch(self, *a, **kw) -> List[dict]:
        return []


def get_provider() -> NewsProvider:
    return NewsProvider()


def get_all_providers() -> List[NewsProvider]:
    return []
