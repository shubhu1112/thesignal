"""Watchlist stock quotes via yfinance (Yahoo Finance, no API key).

Provides a catalog of 50+ symbols spanning NSE (.NS), BSE (.BO) and forex pairs,
plus batched quote fetching with ~15-min delayed data. Results are cached in
memory (CACHE_TTL) so repeated page loads don't hammer Yahoo. Any symbol that
fails is skipped so one bad ticker never breaks the page.
"""
import time
from typing import List, Dict

import yfinance as yf

CACHE_TTL = 900  # 15 minutes — matches Yahoo's delayed data; plenty fresh

# ── Catalog: 50+ symbols. Users pick from these (or add any valid yf symbol). ─
STOCK_CATALOG = [
    # NSE large caps
    {"symbol": "RELIANCE.NS", "label": "Reliance Industries", "market": "NSE"},
    {"symbol": "TCS.NS", "label": "TCS", "market": "NSE"},
    {"symbol": "HDFCBANK.NS", "label": "HDFC Bank", "market": "NSE"},
    {"symbol": "INFY.NS", "label": "Infosys", "market": "NSE"},
    {"symbol": "ICICIBANK.NS", "label": "ICICI Bank", "market": "NSE"},
    {"symbol": "HINDUNILVR.NS", "label": "Hindustan Unilever", "market": "NSE"},
    {"symbol": "SBIN.NS", "label": "State Bank of India", "market": "NSE"},
    {"symbol": "BHARTIARTL.NS", "label": "Bharti Airtel", "market": "NSE"},
    {"symbol": "ITC.NS", "label": "ITC", "market": "NSE"},
    {"symbol": "KOTAKBANK.NS", "label": "Kotak Mahindra Bank", "market": "NSE"},
    {"symbol": "LT.NS", "label": "Larsen & Toubro", "market": "NSE"},
    {"symbol": "AXISBANK.NS", "label": "Axis Bank", "market": "NSE"},
    {"symbol": "BAJFINANCE.NS", "label": "Bajaj Finance", "market": "NSE"},
    {"symbol": "ASIANPAINT.NS", "label": "Asian Paints", "market": "NSE"},
    {"symbol": "MARUTI.NS", "label": "Maruti Suzuki", "market": "NSE"},
    {"symbol": "TITAN.NS", "label": "Titan", "market": "NSE"},
    {"symbol": "SUNPHARMA.NS", "label": "Sun Pharma", "market": "NSE"},
    {"symbol": "WIPRO.NS", "label": "Wipro", "market": "NSE"},
    {"symbol": "ADANIENT.NS", "label": "Adani Enterprises", "market": "NSE"},
    {"symbol": "TATAMOTORS.NS", "label": "Tata Motors", "market": "NSE"},
    {"symbol": "TATASTEEL.NS", "label": "Tata Steel", "market": "NSE"},
    {"symbol": "HCLTECH.NS", "label": "HCL Technologies", "market": "NSE"},
    {"symbol": "ULTRACEMCO.NS", "label": "UltraTech Cement", "market": "NSE"},
    {"symbol": "NESTLEIND.NS", "label": "Nestle India", "market": "NSE"},
    {"symbol": "POWERGRID.NS", "label": "Power Grid", "market": "NSE"},
    {"symbol": "NTPC.NS", "label": "NTPC", "market": "NSE"},
    {"symbol": "ONGC.NS", "label": "ONGC", "market": "NSE"},
    {"symbol": "COALINDIA.NS", "label": "Coal India", "market": "NSE"},
    {"symbol": "JSWSTEEL.NS", "label": "JSW Steel", "market": "NSE"},
    {"symbol": "M&M.NS", "label": "Mahindra & Mahindra", "market": "NSE"},
    # BSE listings
    {"symbol": "RELIANCE.BO", "label": "Reliance (BSE)", "market": "BSE"},
    {"symbol": "TCS.BO", "label": "TCS (BSE)", "market": "BSE"},
    {"symbol": "INFY.BO", "label": "Infosys (BSE)", "market": "BSE"},
    {"symbol": "HDFCBANK.BO", "label": "HDFC Bank (BSE)", "market": "BSE"},
    {"symbol": "SBIN.BO", "label": "SBI (BSE)", "market": "BSE"},
    {"symbol": "TATAMOTORS.BO", "label": "Tata Motors (BSE)", "market": "BSE"},
    {"symbol": "WIPRO.BO", "label": "Wipro (BSE)", "market": "BSE"},
    {"symbol": "ITC.BO", "label": "ITC (BSE)", "market": "BSE"},
    # Indices
    {"symbol": "^NSEI", "label": "Nifty 50", "market": "Index"},
    {"symbol": "^BSESN", "label": "Sensex", "market": "Index"},
    {"symbol": "^NSEBANK", "label": "Bank Nifty", "market": "Index"},
    {"symbol": "^GSPC", "label": "S&P 500", "market": "Index"},
    {"symbol": "^IXIC", "label": "Nasdaq", "market": "Index"},
    {"symbol": "^DJI", "label": "Dow Jones", "market": "Index"},
    # Forex pairs
    {"symbol": "INR=X", "label": "USD/INR", "market": "Forex"},
    {"symbol": "EURINR=X", "label": "EUR/INR", "market": "Forex"},
    {"symbol": "GBPINR=X", "label": "GBP/INR", "market": "Forex"},
    {"symbol": "JPYINR=X", "label": "JPY/INR", "market": "Forex"},
    {"symbol": "EURUSD=X", "label": "EUR/USD", "market": "Forex"},
    {"symbol": "GBPUSD=X", "label": "GBP/USD", "market": "Forex"},
    {"symbol": "USDJPY=X", "label": "USD/JPY", "market": "Forex"},
    {"symbol": "AUDUSD=X", "label": "AUD/USD", "market": "Forex"},
    # Commodities / crypto (bonus)
    {"symbol": "GC=F", "label": "Gold Futures", "market": "Commodity"},
    {"symbol": "BTC-USD", "label": "Bitcoin", "market": "Crypto"},
    {"symbol": "ETH-USD", "label": "Ethereum", "market": "Crypto"},
]

_LABEL = {s["symbol"]: s["label"] for s in STOCK_CATALOG}
_cache: Dict[str, dict] = {}   # symbol -> {"at": ts, "row": {...}}


def catalog() -> List[dict]:
    return STOCK_CATALOG


def _fetch_quotes(symbols: List[str]) -> List[dict]:
    if not symbols:
        return []
    rows = []
    try:
        data = yf.download(tickers=" ".join(symbols), period="2d", interval="1d",
                           group_by="ticker", progress=False, threads=True)
    except Exception:
        return []
    for sym in symbols:
        try:
            df = data[sym] if (sym in getattr(data, "columns", []) or sym in data) else data
            closes = df["Close"].dropna()
            if len(closes) == 0:
                continue
            last = float(closes.iloc[-1])
            prev = float(closes.iloc[-2]) if len(closes) >= 2 else last
            change = last - prev
            pct = (change / prev * 100) if prev else 0.0
            rows.append({
                "symbol": sym, "label": _LABEL.get(sym, sym),
                "price": round(last, 2), "change": round(change, 2),
                "percent_change": round(pct, 2),
            })
        except Exception:
            continue
    return rows


def quotes_for(symbols: List[str]) -> List[dict]:
    """Return quotes for the given symbols, using the 15-min cache per symbol."""
    now = time.time()
    fresh, need = [], []
    for s in symbols:
        c = _cache.get(s)
        if c and now - c["at"] < CACHE_TTL:
            fresh.append(c["row"])
        else:
            need.append(s)
    if need:
        for row in _fetch_quotes(need):
            _cache[row["symbol"]] = {"at": now, "row": row}
            fresh.append(row)
    # preserve requested order
    by_sym = {r["symbol"]: r for r in fresh}
    return [by_sym[s] for s in symbols if s in by_sym]
