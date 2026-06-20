// Shared analytics chart suite — rendered identically for the Historic and
// Fresh feeds. All charts read the editorial palette (CSS vars) so they sit
// naturally inside the newspaper aesthetic. Every chart has a tooltip on hover.
//
// Props:
//   data    — the aggregate payload from /api/analytics/{historic|fresh}
//   palette — resolved color strings (see Analytics page; CSS vars don't reach
//             into SVG fills reliably, so we pass concrete hex values in)
import {
  ResponsiveContainer, LineChart, Line, AreaChart, Area,
  BarChart, Bar, PieChart, Pie, Cell, XAxis, YAxis, CartesianGrid,
  Tooltip, Legend, ReferenceLine,
} from "recharts";

const FONT_MONO = "'IBM Plex Mono', ui-monospace, monospace";

// ── editorial color tokens (concrete values; CSS vars don't fill SVG well) ──
export const COLORS = {
  ink: "#181512",
  inkSoft: "#423c34",
  inkFaint: "#6f665a",
  paper: "#f7f4ee",
  paperRaised: "#fffdf8",
  rule: "#d9d2c5",
  accent: "#a8331c",
  positive: "#2a6147",
  negative: "#a8331c",
  neutral: "#6f665a",
  indian: "#a8331c",
  international: "#2a6147",
  unknown: "#6f665a",
};

const SENTIMENT_COLOR = { positive: COLORS.positive, neutral: COLORS.neutral, negative: COLORS.negative };
const IMPACT_COLOR = { high: COLORS.accent, medium: COLORS.inkSoft, low: COLORS.inkFaint };
const VERDICT_COLOR = { Bullish: COLORS.positive, Neutral: COLORS.neutral, Bearish: COLORS.negative };
const REGION_COLOR = { Indian: COLORS.indian, International: COLORS.international, Unknown: COLORS.unknown };

function tipStyle() {
  return {
    contentStyle: {
      background: COLORS.paperRaised, border: `1px solid ${COLORS.ink}`,
      borderRadius: 0, fontFamily: FONT_MONO, fontSize: "0.72rem",
      boxShadow: "0 4px 18px rgba(26,23,20,0.16)",
    },
    labelStyle: { color: COLORS.ink, fontWeight: 600, letterSpacing: "0.04em" },
    itemStyle: { color: COLORS.inkSoft },
    cursor: { fill: "rgba(26,23,20,0.05)" },
  };
}

const axisProps = {
  tick: { fill: COLORS.inkFaint, fontFamily: FONT_MONO, fontSize: 10 },
  stroke: COLORS.rule,
};

// ── chart frame: a titled, bordered panel matching the article cards ──
function Panel({ title, hint, children, span = 1 }) {
  return (
    <div
      className={span >= 2 ? "chart-panel chart-span-2" : "chart-panel"}
      style={{
        background: "var(--paper-raised)",
        border: "1px solid var(--rule)",
        padding: "1.1rem 1.2rem 0.8rem",
        display: "flex", flexDirection: "column", gap: "0.6rem",
        minWidth: 0,
      }}
    >
      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: "0.6rem", flexWrap: "wrap" }}>
        <h3 style={{ fontSize: "1.05rem", lineHeight: 1.1 }}>{title}</h3>
        {hint && (
          <span className="mono" style={{ fontSize: "0.56rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--ink-faint)" }}>
            {hint}
          </span>
        )}
      </div>
      {children}
    </div>
  );
}

function EmptyNote({ msg = "No data in this slice." }) {
  return (
    <p style={{ textAlign: "center", color: "var(--ink-faint)", fontStyle: "italic", padding: "2rem 0", fontSize: "0.9rem" }}>
      {msg}
    </p>
  );
}

const fmtDate = (d) => {
  try {
    const dt = new Date(d);
    return dt.toLocaleDateString("en-US", { month: "short", day: "numeric" });
  } catch { return d; }
};

export default function AnalyticsCharts({ data }) {
  if (!data || !data.total) {
    return <EmptyNote msg="No analyzed stories yet. Pull news and run analysis, then return here." />;
  }

  const sot = data.sentiment_over_time || [];
  const region = data.region_split || [];
  const impact = data.impact_breakdown || [];
  const risk = data.risk_breakdown || [];
  const verdict = data.verdict_breakdown || [];
  const sentiment = data.sentiment_breakdown || [];
  const subs = data.top_subcategories || [];
  const companies = data.top_companies || [];
  const rbc = data.region_by_category || [];
  const cri = data.company_risk_impact || [];

  return (
    <div
      className="charts-grid"
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit, minmax(min(340px, 100%), 1fr))",
        gap: "1.1rem",
      }}
    >
      {/* ── Sentiment over time (volume area + sentiment line) ── */}
      <Panel title="Sentiment Over Time" hint="by publish date" span={2}>
        {sot.length === 0 ? <EmptyNote /> : (
          <ResponsiveContainer width="100%" height={260}>
            <AreaChart data={sot} margin={{ top: 8, right: 12, left: -16, bottom: 0 }}>
              <defs>
                <linearGradient id="volFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={COLORS.accent} stopOpacity={0.18} />
                  <stop offset="100%" stopColor={COLORS.accent} stopOpacity={0.02} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke={COLORS.rule} strokeDasharray="2 4" vertical={false} />
              <XAxis dataKey="date" tickFormatter={fmtDate} {...axisProps} />
              <YAxis yAxisId="left" {...axisProps} />
              <YAxis yAxisId="right" orientation="right" domain={[-1, 1]} {...axisProps} />
              <ReferenceLine yAxisId="right" y={0} stroke={COLORS.rule} />
              <Tooltip {...tipStyle()} labelFormatter={fmtDate} />
              <Legend wrapperStyle={{ fontFamily: FONT_MONO, fontSize: "0.62rem", textTransform: "uppercase", letterSpacing: "0.08em" }} />
              <Area yAxisId="left" type="monotone" dataKey="count" name="Stories"
                    stroke={COLORS.accent} strokeWidth={1.5} fill="url(#volFill)" />
              <Line yAxisId="right" type="monotone" dataKey="avg_sentiment" name="Avg sentiment"
                    stroke={COLORS.ink} strokeWidth={2} dot={{ r: 2, fill: COLORS.ink }}
                    activeDot={{ r: 4 }} />
            </AreaChart>
          </ResponsiveContainer>
        )}
      </Panel>

      {/* ── Region split (donut) ── */}
      <Panel title="Indian vs International" hint="region split">
        {region.length === 0 ? <EmptyNote /> : (
          <ResponsiveContainer width="100%" height={240}>
            <PieChart>
              <Pie data={region} dataKey="count" nameKey="region" innerRadius={55}
                   outerRadius={88} paddingAngle={2} stroke={COLORS.paperRaised} strokeWidth={2}>
                {region.map((r) => (
                  <Cell key={r.region} fill={REGION_COLOR[r.region] || COLORS.neutral} />
                ))}
              </Pie>
              <Tooltip {...tipStyle()} />
              <Legend wrapperStyle={{ fontFamily: FONT_MONO, fontSize: "0.62rem", textTransform: "uppercase", letterSpacing: "0.08em" }} />
            </PieChart>
          </ResponsiveContainer>
        )}
      </Panel>

      {/* ── Sentiment distribution (donut) ── */}
      <Panel title="Sentiment Mix" hint="positive / neutral / negative">
        {sentiment.length === 0 ? <EmptyNote /> : (
          <ResponsiveContainer width="100%" height={240}>
            <PieChart>
              <Pie data={sentiment} dataKey="count" nameKey="sentiment" innerRadius={55}
                   outerRadius={88} paddingAngle={2} stroke={COLORS.paperRaised} strokeWidth={2}>
                {sentiment.map((s) => (
                  <Cell key={s.sentiment} fill={SENTIMENT_COLOR[s.sentiment] || COLORS.neutral} />
                ))}
              </Pie>
              <Tooltip {...tipStyle()} />
              <Legend wrapperStyle={{ fontFamily: FONT_MONO, fontSize: "0.62rem", textTransform: "uppercase", letterSpacing: "0.08em" }} />
            </PieChart>
          </ResponsiveContainer>
        )}
      </Panel>

      {/* ── Market verdict (bar) ── */}
      <Panel title="Market Verdict" hint="stock direction read">
        {verdict.length === 0 ? <EmptyNote /> : (
          <ResponsiveContainer width="100%" height={240}>
            <BarChart data={verdict} margin={{ top: 8, right: 12, left: -16, bottom: 0 }}>
              <CartesianGrid stroke={COLORS.rule} strokeDasharray="2 4" vertical={false} />
              <XAxis dataKey="stock_direction" {...axisProps} />
              <YAxis allowDecimals={false} {...axisProps} />
              <Tooltip {...tipStyle()} />
              <Bar dataKey="count" name="Stories" radius={[2, 2, 0, 0]}>
                {verdict.map((v) => (
                  <Cell key={v.stock_direction} fill={VERDICT_COLOR[v.stock_direction] || COLORS.neutral} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        )}
      </Panel>

      {/* ── Impact distribution (bar) ── */}
      <Panel title="Impact Levels" hint="high / medium / low">
        {impact.length === 0 ? <EmptyNote /> : (
          <ResponsiveContainer width="100%" height={240}>
            <BarChart data={impact} margin={{ top: 8, right: 12, left: -16, bottom: 0 }}>
              <CartesianGrid stroke={COLORS.rule} strokeDasharray="2 4" vertical={false} />
              <XAxis dataKey="impact" {...axisProps} />
              <YAxis allowDecimals={false} {...axisProps} />
              <Tooltip {...tipStyle()} />
              <Bar dataKey="count" name="Stories" radius={[2, 2, 0, 0]}>
                {impact.map((it) => (
                  <Cell key={it.impact} fill={IMPACT_COLOR[it.impact] || COLORS.neutral} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        )}
      </Panel>

      {/* ── Risk distribution (bar) ── */}
      <Panel title="Risk Levels" hint="high / medium / low">
        {risk.length === 0 ? <EmptyNote /> : (
          <ResponsiveContainer width="100%" height={240}>
            <BarChart data={risk} margin={{ top: 8, right: 12, left: -16, bottom: 0 }}>
              <CartesianGrid stroke={COLORS.rule} strokeDasharray="2 4" vertical={false} />
              <XAxis dataKey="risk_level" {...axisProps} />
              <YAxis allowDecimals={false} {...axisProps} />
              <Tooltip {...tipStyle()} />
              <Bar dataKey="count" name="Stories" radius={[2, 2, 0, 0]}>
                {risk.map((it) => (
                  <Cell key={it.risk_level} fill={IMPACT_COLOR[it.risk_level] || COLORS.neutral} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        )}
      </Panel>

      {/* ── Region by category (stacked) ── */}
      <Panel title="Region by Category" hint="where the stories sit" span={2}>
        {rbc.length === 0 ? <EmptyNote /> : (
          <ResponsiveContainer width="100%" height={300}>
            <BarChart data={rbc} margin={{ top: 8, right: 12, left: -16, bottom: 0 }}>
              <CartesianGrid stroke={COLORS.rule} strokeDasharray="2 4" vertical={false} />
              <XAxis dataKey="category" {...axisProps} angle={-18} textAnchor="end" height={56} interval={0} />
              <YAxis allowDecimals={false} {...axisProps} />
              <Tooltip {...tipStyle()} />
              <Legend wrapperStyle={{ fontFamily: FONT_MONO, fontSize: "0.62rem", textTransform: "uppercase", letterSpacing: "0.08em" }} />
              <Bar dataKey="Indian" stackId="r" fill={COLORS.indian} radius={[0, 0, 0, 0]} />
              <Bar dataKey="International" stackId="r" fill={COLORS.international} />
              <Bar dataKey="Unknown" stackId="r" fill={COLORS.unknown} radius={[2, 2, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        )}
      </Panel>

      {/* ── Top sub-categories (horizontal bar) ── */}
      <Panel title="Top Sub-Categories" hint="most-covered themes">
        {subs.length === 0 ? <EmptyNote /> : (
          <ResponsiveContainer width="100%" height={Math.max(240, subs.length * 28)}>
            <BarChart data={subs} layout="vertical" margin={{ top: 4, right: 16, left: 8, bottom: 0 }}>
              <CartesianGrid stroke={COLORS.rule} strokeDasharray="2 4" horizontal={false} />
              <XAxis type="number" allowDecimals={false} {...axisProps} />
              <YAxis type="category" dataKey="sub_category" width={120}
                     tick={{ fill: COLORS.inkSoft, fontFamily: FONT_MONO, fontSize: 10 }} stroke={COLORS.rule} />
              <Tooltip {...tipStyle()} />
              <Bar dataKey="count" name="Stories" fill={COLORS.ink} radius={[0, 2, 2, 0]} />
            </BarChart>
          </ResponsiveContainer>
        )}
      </Panel>

      {/* ── Top companies (horizontal bar) ── */}
      <Panel title="Most-Mentioned Companies" hint="by story count">
        {companies.length === 0 ? <EmptyNote msg="No companies tagged in this slice." /> : (
          <ResponsiveContainer width="100%" height={Math.max(240, companies.length * 26)}>
            <BarChart data={companies} layout="vertical" margin={{ top: 4, right: 16, left: 8, bottom: 0 }}>
              <CartesianGrid stroke={COLORS.rule} strokeDasharray="2 4" horizontal={false} />
              <XAxis type="number" allowDecimals={false} {...axisProps} />
              <YAxis type="category" dataKey="company" width={120}
                     tick={{ fill: COLORS.inkSoft, fontFamily: FONT_MONO, fontSize: 10 }} stroke={COLORS.rule} />
              <Tooltip {...tipStyle()} />
              <Bar dataKey="count" name="Mentions" fill={COLORS.accent} radius={[0, 2, 2, 0]} />
            </BarChart>
          </ResponsiveContainer>
        )}
      </Panel>

      {/* ── company-wise impact (stacked high/medium/low) ── */}
      <Panel title="Company-wise Impact" hint="impact level per company" span={2}>
        {cri.length === 0 ? <EmptyNote msg="No company-tagged analysis in this slice." /> : (
          <ResponsiveContainer width="100%" height={Math.max(260, cri.length * 34)}>
            <BarChart data={cri} layout="vertical" margin={{ top: 4, right: 16, left: 8, bottom: 0 }}>
              <CartesianGrid stroke={COLORS.rule} strokeDasharray="2 4" horizontal={false} />
              <XAxis type="number" allowDecimals={false} {...axisProps} />
              <YAxis type="category" dataKey="company" width={130}
                     tick={{ fill: COLORS.inkSoft, fontFamily: FONT_MONO, fontSize: 10 }} stroke={COLORS.rule} />
              <Tooltip {...tipStyle()} />
              <Legend wrapperStyle={{ fontFamily: FONT_MONO, fontSize: "0.62rem", textTransform: "uppercase", letterSpacing: "0.08em" }} />
              <Bar dataKey="impact_high" name="High" stackId="imp" fill={COLORS.accent} />
              <Bar dataKey="impact_medium" name="Medium" stackId="imp" fill={COLORS.inkSoft} />
              <Bar dataKey="impact_low" name="Low" stackId="imp" fill={COLORS.inkFaint} radius={[0, 2, 2, 0]} />
            </BarChart>
          </ResponsiveContainer>
        )}
      </Panel>

      {/* ── company-wise risk (stacked high/medium/low) ── */}
      <Panel title="Company-wise Risk" hint="risk level per company" span={2}>
        {cri.length === 0 ? <EmptyNote msg="No company-tagged analysis in this slice." /> : (
          <ResponsiveContainer width="100%" height={Math.max(260, cri.length * 34)}>
            <BarChart data={cri} layout="vertical" margin={{ top: 4, right: 16, left: 8, bottom: 0 }}>
              <CartesianGrid stroke={COLORS.rule} strokeDasharray="2 4" horizontal={false} />
              <XAxis type="number" allowDecimals={false} {...axisProps} />
              <YAxis type="category" dataKey="company" width={130}
                     tick={{ fill: COLORS.inkSoft, fontFamily: FONT_MONO, fontSize: 10 }} stroke={COLORS.rule} />
              <Tooltip {...tipStyle()} />
              <Legend wrapperStyle={{ fontFamily: FONT_MONO, fontSize: "0.62rem", textTransform: "uppercase", letterSpacing: "0.08em" }} />
              <Bar dataKey="risk_high" name="High" stackId="rsk" fill={COLORS.accent} />
              <Bar dataKey="risk_medium" name="Medium" stackId="rsk" fill={COLORS.inkSoft} />
              <Bar dataKey="risk_low" name="Low" stackId="rsk" fill={COLORS.inkFaint} radius={[0, 2, 2, 0]} />
            </BarChart>
          </ResponsiveContainer>
        )}
      </Panel>
    </div>
  );
}
