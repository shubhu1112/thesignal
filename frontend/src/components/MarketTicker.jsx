// NEW FILE: src/components/MarketTicker.jsx
// Entire file is new. Scrolling market strip that polls GET /api/markets every 60s.

import { useEffect, useState } from "react";
import { content } from "../api/client";

function fmt(n) {
  if (n === null || n === undefined) return "—";
  return Number(n).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function Item({ m }) {
  const up = m.percent_change >= 0;
  const color = up ? "var(--positive)" : "var(--negative)";
  return (
    <span style={{ display: "inline-flex", alignItems: "baseline", gap: "0.5rem", padding: "0 1.4rem", borderRight: "1px solid rgba(247,244,238,0.15)", whiteSpace: "nowrap" }}>
      <span className="mono" style={{ fontSize: "0.64rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "rgba(247,244,238,0.7)" }}>
        {m.label}
      </span>
      <span className="mono" style={{ fontSize: "0.72rem", color: "var(--paper)", fontWeight: 500 }}>
        {fmt(m.price)}
      </span>
      <span className="mono" style={{ fontSize: "0.66rem", color }}>
        {up ? "▲" : "▼"} {Math.abs(m.percent_change).toFixed(2)}%
      </span>
    </span>
  );
}

export default function MarketTicker() {
  const [markets, setMarkets] = useState([]);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    const fetchOnce = async () => {
      try {
        const { data } = await content.markets();
        if (!alive) return;
        const m = data.markets || [];
        setMarkets(m);
        setFailed(m.length === 0);
      } catch {
        if (alive) setFailed(true);
      }
    };
    fetchOnce();
    const id = setInterval(fetchOnce, 60000); // poll every 60s (backend caches anyway)
    return () => { alive = false; clearInterval(id); };
  }, []);

  if (failed || markets.length === 0) {
    // stay quiet if there's no data/key — don't show a broken strip
    return null;
  }

  // duplicate the list so the marquee scrolls seamlessly
  const loop = [...markets, ...markets];

  return (
    <div style={{ background: "var(--ink)", color: "var(--paper)", overflow: "hidden", borderBottom: "1px solid rgba(247,244,238,0.15)" }}>
      <style>{`
        @keyframes ticker-scroll { from { transform: translateX(0); } to { transform: translateX(-50%); } }
        .ticker-track { display: inline-flex; align-items: center; animation: ticker-scroll 38s linear infinite; }
        .ticker-track:hover { animation-play-state: paused; }
      `}</style>
      <div style={{ display: "flex", alignItems: "center" }}>
        <span className="mono" style={{ flexShrink: 0, fontSize: "0.56rem", letterSpacing: "0.16em", textTransform: "uppercase", background: "var(--accent)", color: "var(--paper)", padding: "0.55rem 0.9rem" }}>
          Markets
        </span>
        <div style={{ overflow: "hidden", whiteSpace: "nowrap", flex: 1, padding: "0.5rem 0" }}>
          <div className="ticker-track">
            {loop.map((m, i) => <Item key={i} m={m} />)}
          </div>
        </div>
      </div>
    </div>
  );
}