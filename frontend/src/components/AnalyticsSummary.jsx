// Analytics KPI strip + an "act like an analyst" written read of the numbers.
// Shared by both the Historic and Fresh pages.

// compact count: 4000 -> "4k", 12500 -> "12.5k", 1_200_000 -> "1.2M"
function compact(n) {
  if (n == null || isNaN(n)) return "—";
  if (n >= 1_000_000) return +(n / 1_000_000).toFixed(1) + "M";
  if (n >= 1_000) return +(n / 1_000).toFixed(n < 10_000 ? 1 : 0) + "k";
  return String(n);
}

function Kpi({ label, value, accent }) {
  return (
    <div style={{
      flex: "1 1 auto", minWidth: 130, padding: "0.9rem 1rem",
      borderLeft: "1px solid rgba(247,244,238,0.15)",
      display: "flex", flexDirection: "column", gap: "0.2rem",
    }}>
      <span className="mono" style={{ fontSize: "0.54rem", letterSpacing: "0.18em", textTransform: "uppercase", color: "rgba(247,244,238,0.72)" }}>
        {label}
      </span>
      <span style={{ fontFamily: "var(--serif-display)", fontSize: "1.5rem", fontWeight: 600, color: accent || "var(--paper)" }}>
        {value}
      </span>
    </div>
  );
}

export function KpiStrip({ kpis }) {
  if (!kpis || !kpis.total_articles) return null;
  const items = [
    { label: "Stories", value: compact(kpis.total_articles) },
    { label: "Avg Sentiment", value: (kpis.avg_sentiment ?? 0).toFixed(2),
      accent: kpis.avg_sentiment > 0.05 ? "#7fb89c" : kpis.avg_sentiment < -0.05 ? "#e2937f" : undefined },
    { label: "% Positive", value: `${kpis.pct_positive ?? 0}%` },
    { label: "High Impact", value: kpis.high_impact ?? 0 },
    { label: "High Risk", value: kpis.high_risk ?? 0 },
    { label: "Bullish", value: kpis.bullish ?? 0, accent: "#7fb89c" },
    { label: "Bearish", value: kpis.bearish ?? 0, accent: "#e2937f" },
    { label: "Indian", value: kpis.indian ?? 0 },
    { label: "International", value: kpis.international ?? 0 },
  ];
  return (
    <div style={{ borderTop: "1px solid var(--ink)", borderBottom: "1px solid var(--ink)", background: "var(--ink)", color: "var(--paper)", overflow: "hidden" }}>
      <div className="container" style={{ display: "flex", flexWrap: "wrap" }}>
        {items.map((it, i) => (
          <Kpi key={it.label} {...it} />
        ))}
      </div>
    </div>
  );
}

// A short analyst-voice paragraph derived from the aggregates. Deterministic,
// no LLM call — reads the numbers and states the signal plainly.
export function AnalystRead({ data, scope }) {
  if (!data || !data.total) return null;
  const k = data.kpis;
  const tone = k.avg_sentiment > 0.12 ? "constructive"
    : k.avg_sentiment < -0.12 ? "cautious" : "mixed";
  const lean = k.bullish === k.bearish ? "evenly split"
    : k.bullish > k.bearish ? "tilts bullish" : "tilts bearish";
  const regionLean = k.indian === k.international ? "balanced across Indian and international desks"
    : k.indian > k.international ? "weighted toward Indian coverage" : "weighted toward international coverage";
  const topSub = (data.top_subcategories || [])[0];
  const topCo = (data.top_companies || [])[0];
  const riskShare = data.total ? Math.round(100 * (k.high_risk || 0) / data.total) : 0;

  const window = scope === "fresh" && data.window
    ? ` The freshest ${data.total} stories span ${fmtShort(data.window.oldest)} → ${fmtShort(data.window.newest)}.`
    : "";

  return (
    <div style={{
      background: "var(--paper-raised)", border: "1px solid var(--rule)",
      borderLeft: "3px solid var(--accent)", padding: "1.1rem 1.3rem",
      marginBottom: "1.4rem",
    }}>
      <p className="kicker" style={{ marginBottom: "0.4rem" }}>Desk Read</p>
      <p style={{ fontSize: "1rem", color: "var(--ink-soft)", lineHeight: 1.6 }}>
        Overall tone reads <strong style={{ color: "var(--ink)" }}>{tone}</strong> (avg sentiment{" "}
        {(k.avg_sentiment ?? 0).toFixed(2)}, {k.pct_positive}% positive). The market verdict{" "}
        <strong style={{ color: "var(--ink)" }}>{lean}</strong> with {k.bullish} bullish vs {k.bearish} bearish calls,
        and coverage is {regionLean} ({k.indian} Indian / {k.international} international).{" "}
        {topSub ? <>Heaviest theme is <strong style={{ color: "var(--ink)" }}>{topSub.sub_category}</strong> ({topSub.count} stories). </> : null}
        {topCo ? <>Most-watched name is <strong style={{ color: "var(--ink)" }}>{topCo.company}</strong> ({topCo.count} mentions). </> : null}
        High-risk stories make up {riskShare}% of the set.{window}
      </p>
    </div>
  );
}

function fmtShort(d) {
  if (!d) return "—";
  try {
    return new Date(d).toLocaleDateString("en-US", { month: "short", day: "numeric" });
  } catch { return d; }
}
