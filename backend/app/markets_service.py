"""Live(ish) market quotes for the ticker strip, via yfinance (Yahoo Finance).

No API key needed. Data is delayed (~15 min) and Yahoo may rate-limit, so we
cache results in memory for CACHE_TTL seconds. Symbols are configurable in
config.MARKET_SYMBOLS. Any symbol that fails is skipped so one bad ticker
never breaks the whole strip.
"""
import time
from typing import List, Dict

import yfinance as yf  # NEW: Yahoo Finance, no API key required

from . import config

_cache: Dict[str, object] = {"at": 0.0, "data": []}
CACHE_TTL = 60  # seconds; at most one upstream fetch per minute


def _fetch_upstream() -> List[dict]:
    symbols = [s["symbol"] for s in config.MARKET_SYMBOLS]
    label_by_symbol = {s["symbol"]: s["label"] for s in config.MARKET_SYMBOLS}
    rows = []

    try:
        # one batched download: last 2 days so we can compute % change
        data = yf.download(
            tickers=" ".join(symbols),
            period="2d",
            interval="1d",
            group_by="ticker",
            progress=False,
            threads=True,
        )
    except Exception:
        return []

    for sym in symbols:
        try:
            df = data[sym] if sym in getattr(data, "columns", []) or sym in data else data
            closes = df["Close"].dropna()
            if len(closes) == 0:
                continue
            last = float(closes.iloc[-1])
            prev = float(closes.iloc[-2]) if len(closes) >= 2 else last
            change = last - prev
            pct = (change / prev * 100) if prev else 0.0
            rows.append({
                "symbol": sym,
                "label": label_by_symbol.get(sym, sym),
                "price": round(last, 2),
                "change": round(change, 2),
                "percent_change": round(pct, 2),
                "currency": "",
            })
        except Exception:
            continue  # skip any symbol that fails

    return rows


def get_markets() -> List[dict]:
    """Return cached quotes, refreshing from upstream at most once per CACHE_TTL."""
    now = time.time()
    if now - float(_cache["at"]) < CACHE_TTL and _cache["data"]:
        return _cache["data"]  # type: ignore[return-value]
    data = _fetch_upstream()
    if data:
        _cache["at"] = now
        _cache["data"] = data
    return _cache["data"]  # type: ignore[return-value]
