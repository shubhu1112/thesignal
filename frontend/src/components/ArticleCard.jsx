// ── small helpers ────────────────────────────────────────────────────────────
import { fmtDateTime, t } from "../api/lang.js";

const VERDICT_COLOR = { Bullish: "var(--bull)", Bearish: "var(--bear)", Neutral: "var(--neutral)" };
const IMPACT_COLOR = { high: "var(--accent)", medium: "var(--ink-soft)", low: "var(--ink-faint)" };

function VerdictChip({ direction }) {
  const c = VERDICT_COLOR[direction] || "var(--neutral)";
  return (
    <span style={{
      fontFamily: "var(--mono)", fontSize: "0.6rem", letterSpacing: "0.16em",
      textTransform: "uppercase", color: "var(--paper)", background: c,
      padding: "0.32em 0.7em", whiteSpace: "nowrap",
    }}>
      {direction}
    </span>
  );
}

// horizontal -1..1 sentiment meter
function SentimentMeter({ score }) {
  const s = Math.max(-1, Math.min(1, Number(score) || 0));
  const pct = ((s + 1) / 2) * 100;          // map -1..1 -> 0..100
  const color = s > 0.15 ? "var(--positive)" : s < -0.15 ? "var(--negative)" : "var(--neutral)";
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.35rem" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
        <span className="mono" style={{ fontSize: "0.58rem", letterSpacing: "0.14em", textTransform: "uppercase", color: "var(--ink-faint)" }}>
          Sentiment
        </span>
        <span className="mono" style={{ fontSize: "0.72rem", color, fontWeight: 500 }}>
          {s > 0 ? "+" : ""}{s.toFixed(2)}
        </span>
      </div>
      <div style={{ position: "relative", height: 4, background: "var(--rule)", borderRadius: 2 }}>
        <span style={{ position: "absolute", left: "50%", top: -2, width: 1, height: 8, background: "var(--rule-strong)" }} />
        <span style={{
          position: "absolute", top: 0, height: 4, borderRadius: 2, background: color,
          left: s >= 0 ? "50%" : pct + "%",
          width: Math.abs(pct - 50) + "%",
        }} />
      </div>
    </div>
  );
}

function MetaRow({ label, value, color }) {
  return (
    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
      <span className="mono" style={{ fontSize: "0.58rem", letterSpacing: "0.14em", textTransform: "uppercase", color: "var(--ink-faint)" }}>
        {label}
      </span>
      <span style={{ display: "inline-flex", alignItems: "center", gap: "0.4em", fontFamily: "var(--mono)", fontSize: "0.64rem", textTransform: "uppercase", letterSpacing: "0.06em", color: color || "var(--ink-soft)" }}>
        <span style={{ width: 6, height: 6, borderRadius: "50%", background: color || "var(--ink-soft)" }} />
        {value}
      </span>
    </div>
  );
}

export default function ArticleCard({ a, index = 0, onAnalyze, onViewAnalysis,
                                      analyzing = false, lang = "en" }) {
  const analyzed = a.summary && a.summary !== "No analysis";
  return (
    <article
      className="article-card"
      style={{
        background: "var(--paper-raised)", border: "1px solid var(--rule)",
        display: "flex", flexDirection: "column",
        transition: "transform 0.3s cubic-bezier(0.2,0.8,0.2,1), box-shadow 0.3s, border-color 0.3s",
      }}
      onMouseEnter={(e) => {
        e.currentTarget.style.transform = "translateY(-4px)";
        e.currentTarget.style.boxShadow = "var(--shadow-lg)";
        e.currentTarget.style.borderColor = "var(--rule-strong)";
      }}
      onMouseLeave={(e) => {
        e.currentTarget.style.transform = "translateY(0)";
        e.currentTarget.style.boxShadow = "none";
        e.currentTarget.style.borderColor = "var(--rule)";
      }}
    >
      <div style={{ padding: "1.4rem 1.5rem 0", display: "flex", flexDirection: "column", gap: "0.9rem" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: "1rem" }}>
          <span className="kicker">{a.sub_category || a.category}</span>
          {analyzed && <VerdictChip direction={a.stock_direction} />}
        </div>

        <h3 style={{ fontSize: "1.28rem", lineHeight: 1.18 }}>
          <a href={a.url} target="_blank" rel="noreferrer"
             style={{ borderBottom: "1px solid transparent", transition: "border-color 0.2s" }}
             onMouseEnter={(e) => (e.target.style.borderColor = "var(--accent)")}
             onMouseLeave={(e) => (e.target.style.borderColor = "transparent")}>
            {a.title}
          </a>
        </h3>

        <span className="mono" style={{ fontSize: "0.6rem", color: "var(--ink-faint)", letterSpacing: "0.08em" }}>
          {a.source}{a.published_at ? " · " + fmtDateTime(a.published_at) : ""}
        </span>

        {analyzed && (
          <p style={{ fontSize: "0.95rem", color: "var(--ink-soft)", lineHeight: 1.55 }}>
            {a.summary}
          </p>
        )}
      </div>

      {analyzed && a.insight && (
        <p style={{
          margin: "1.1rem 1.5rem 0", fontSize: "0.9rem", fontStyle: "italic",
          color: "var(--ink)", borderLeft: "2px solid var(--accent)", paddingLeft: "0.8rem",
        }}>
          {a.insight}
        </p>
      )}

      <div style={{ flex: 1 }} />

      {analyzed ? (
        <div style={{ padding: "1.2rem 1.5rem", marginTop: "1.2rem", borderTop: "1px solid var(--rule)", display: "flex", flexDirection: "column", gap: "0.8rem" }}>
          <SentimentMeter score={a.sentiment_score} />
          <MetaRow label="Impact" value={a.impact} color={IMPACT_COLOR[a.impact]} />
          <MetaRow label="Risk" value={a.risk_level} color={IMPACT_COLOR[a.risk_level]} />
          {a.key_topics && a.key_topics.length > 0 && (
            <div style={{ display: "flex", flexWrap: "wrap", gap: "0.4rem", marginTop: "0.2rem" }}>
              {a.key_topics.slice(0, 5).map((topic, i) => (
                <span key={i} className="mono"
                  style={{ fontSize: "0.58rem", letterSpacing: "0.06em", color: "var(--ink-faint)", border: "1px solid var(--rule)", padding: "0.18em 0.55em" }}>
                  {topic}
                </span>
              ))}
            </div>
          )}
          {onViewAnalysis && (
            <button
              onClick={() => onViewAnalysis(a)}
              className="mono"
              style={{
                marginTop: "0.4rem", fontSize: "0.6rem", letterSpacing: "0.12em",
                textTransform: "uppercase", cursor: "pointer", color: "var(--ink)",
                background: "transparent", border: "1px solid var(--ink)",
                padding: "0.5em 0.9em", alignSelf: "flex-start",
                transition: "background 0.2s, color 0.2s",
              }}
              onMouseEnter={(e) => { e.target.style.background = "var(--ink)"; e.target.style.color = "var(--paper)"; }}
              onMouseLeave={(e) => { e.target.style.background = "transparent"; e.target.style.color = "var(--ink)"; }}
            >
              {t("viewAnalysis", lang)}
            </button>
          )}
        </div>
      ) : (
        <div style={{ padding: "1.1rem 1.5rem", marginTop: "1rem", borderTop: "1px solid var(--rule)", display: "flex", flexDirection: "column", gap: "0.7rem" }}>
          <span className="mono" style={{ fontSize: "0.6rem", letterSpacing: "0.14em", textTransform: "uppercase", color: "var(--ink-faint)" }}>
            {t("awaiting", lang)}
          </span>
          {onAnalyze && (
            <button
              onClick={() => onAnalyze(a)}
              disabled={analyzing}
              className="mono"
              style={{
                fontSize: "0.6rem", letterSpacing: "0.12em",
                textTransform: "uppercase", cursor: analyzing ? "wait" : "pointer",
                color: "var(--paper)", background: "var(--accent)",
                border: "1px solid var(--accent)", padding: "0.5em 0.9em",
                alignSelf: "flex-start", opacity: analyzing ? 0.7 : 1,
                transition: "background 0.2s, opacity 0.2s", whiteSpace: "nowrap",
              }}
              onMouseEnter={(e) => { if (!analyzing) e.target.style.background = "var(--accent-deep)"; }}
              onMouseLeave={(e) => { e.target.style.background = "var(--accent)"; }}
            >
              {analyzing ? t("analyzing", lang) : t("analyze", lang)}
            </button>
          )}
        </div>
      )}
    </article>
  );
}
