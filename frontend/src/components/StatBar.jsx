// compact count: 4000 -> "4k", 12500 -> "12.5k", 1_200_000 -> "1.2M"
function compact(n) {
  if (n == null || isNaN(n)) return "—";
  if (n >= 1_000_000) return +(n / 1_000_000).toFixed(1) + "M";
  if (n >= 1_000) return +(n / 1_000).toFixed(n < 10_000 ? 1 : 0) + "k";
  return String(n);
}

export default function StatBar({ stats, meta }) {
  if (!stats || !stats.total_articles) return null;
  const items = [
    { k: "Articles", v: compact(stats.total_articles) },
    { k: "Avg Sentiment", v: stats.avg_sentiment?.toFixed?.(2) ?? "—" },
    { k: "% Positive", v: `${stats.pct_positive ?? 0}%` },
    { k: "High Impact", v: stats.high_impact ?? 0 },
    { k: "Model", v: (meta?.model || "—").replace("llama-", "") },
    { k: "Tokens", v: meta?.total_tokens?.toLocaleString?.() ?? "—" },
  ];
  return (
    <div style={{ borderTop: "1px solid var(--ink)", borderBottom: "1px solid var(--ink)", background: "var(--ink)", color: "var(--paper)", overflow: "hidden" }}>
      <div className="container" style={{ display: "flex", flexWrap: "wrap" }}>
        {items.map((it, i) => (
          <div key={i} style={{ flex: "1 1 auto", minWidth: 140, padding: "0.9rem 1rem", borderLeft: i ? "1px solid rgba(247,244,238,0.15)" : "none", display: "flex", flexDirection: "column", gap: "0.2rem" }}>
            <span className="mono" style={{ fontSize: "0.56rem", letterSpacing: "0.18em", textTransform: "uppercase", color: "rgba(247,244,238,0.72)" }}>
              {it.k}
            </span>
            <span style={{ fontFamily: "var(--serif-display)", fontSize: "1.5rem", fontWeight: 600 }}>
              {it.v}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
