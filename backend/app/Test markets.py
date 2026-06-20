"""Standalone check that yfinance can fetch your ticker symbols on YOUR machine.

Run from the backend/ folder (with your venv active):
    python test_markets.py

If you see prices printed, yfinance works and the app ticker will too.
If you see "0 rows" or errors, it's a network/Yahoo issue on your side
(VPN, firewall, or Yahoo rate-limiting) — not the app code.
"""
import yfinance as yf

SYMBOLS = [
    ("^NSEI",  "Nifty 50"),
    ("^BSESN", "Sensex"),
    ("INR=X",  "USD/INR"),
    ("^GSPC",  "S&P 500"),
    ("^IXIC",  "Nasdaq"),
]

print("Fetching 5 symbols from Yahoo Finance...\n")
data = yf.download(
    tickers=" ".join(s for s, _ in SYMBOLS),
    period="2d", interval="1d", group_by="ticker",
    progress=False, threads=True,
)

ok = 0
for sym, label in SYMBOLS:
    try:
        df = data[sym] if sym in data else data
        closes = df["Close"].dropna()
        if len(closes) == 0:
            print(f"  ✗ {label:10s} ({sym}) — no data")
            continue
        last = float(closes.iloc[-1])
        prev = float(closes.iloc[-2]) if len(closes) >= 2 else last
        pct = (last - prev) / prev * 100 if prev else 0
        print(f"  ✓ {label:10s} ({sym}) — {last:,.2f}  ({pct:+.2f}%)")
        ok += 1
    except Exception as e:
        print(f"  ✗ {label:10s} ({sym}) — error: {e}")

print(f"\n{ok}/{len(SYMBOLS)} symbols returned data.")
if ok == 0:
    print("None worked — check internet / VPN / Yahoo access, then retry.")
elif ok < len(SYMBOLS):
    print("Some failed — edit MARKET_SYMBOLS in app/config.py to drop/replace them.")
else:
    print("All good — your /api/markets endpoint will return these.")