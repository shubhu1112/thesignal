// NEW FILE: src/components/AnalysisModal.jsx
// Entire file is new. Side-panel overlay showing full analysis incl. impact_reason & risk_reason.

import { useEffect, useState } from "react";
import { pickText, t, fmtDateTime } from "../api/lang.js";
import { content, actions } from "../api/client";

// Resolve a Google-News redirect to the real publisher URL on click (one-time,
// cached server-side), opening the tab synchronously to dodge pop-up blockers.
const isGoogleRedirect = (u) => typeof u === "string" && u.includes("news.google.com");
async function openArticle(e, a) {
  if (!a?.url || !isGoogleRedirect(a.url)) return;
  e.preventDefault();
  const tab = window.open("about:blank", "_blank", "noopener,noreferrer");
  try {
    const { data } = await actions.resolveUrl(a.id);
    const dest = (data && data.url) || a.url;
    if (tab) tab.location.href = dest; else window.location.href = dest;
    a.url = dest;
  } catch {
    if (tab) tab.location.href = a.url;
  }
}

const VERDICT_COLOR = { Bullish: "var(--bull)", Bearish: "var(--bear)", Neutral: "var(--neutral)" };
const LEVEL_COLOR = { high: "var(--accent)", medium: "var(--ink-soft)", low: "var(--ink-faint)" };

function Meter({ score, lang = "en" }) {
  const s = Math.max(-1, Math.min(1, Number(score) || 0));
  const pct = ((s + 1) / 2) * 100;
  const color = s > 0.15 ? "var(--positive)" : s < -0.15 ? "var(--negative)" : "var(--neutral)";
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.4rem" }}>
      <div style={{ display: "flex", justifyContent: "space-between" }}>
        <span className="mono" style={{ fontSize: "0.62rem", letterSpacing: "0.14em", textTransform: "uppercase", color: "var(--ink-faint)" }}>{t("sentiment", lang)}</span>
        <span className="mono" style={{ fontSize: "0.8rem", color, fontWeight: 500 }}>{s > 0 ? "+" : ""}{s.toFixed(2)}</span>
      </div>
      <div style={{ position: "relative", height: 5, background: "var(--rule)", borderRadius: 3 }}>
        <span style={{ position: "absolute", left: "50%", top: -2, width: 1, height: 9, background: "var(--rule-strong)" }} />
        <span style={{ position: "absolute", top: 0, height: 5, borderRadius: 3, background: color, left: s >= 0 ? "50%" : pct + "%", width: Math.abs(pct - 50) + "%" }} />
      </div>
    </div>
  );
}

function Block({ label, level, reason, sentence, lang = "en" }) {
  const c = LEVEL_COLOR[level] || "var(--ink-soft)";
  return (
    <div style={{ borderLeft: `3px solid ${c}`, paddingLeft: "1rem" }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: "0.6rem", marginBottom: "0.4rem" }}>
        <span className="mono" style={{ fontSize: "0.62rem", letterSpacing: "0.16em", textTransform: "uppercase", color: "var(--ink-faint)" }}>{label}</span>
        <span className="mono" style={{ fontSize: "0.74rem", letterSpacing: "0.08em", textTransform: "uppercase", color: c, fontWeight: 500 }}>{level || "—"}</span>
      </div>
      {sentence && <p style={{ fontSize: "0.95rem", color: "var(--ink)", marginBottom: "0.3rem" }}>{sentence}</p>}
      {reason && <p style={{ fontSize: "0.9rem", color: "var(--ink-soft)", fontStyle: "italic" }}>{t("why", lang)}: {reason}</p>}
    </div>
  );
}

export default function AnalysisModal({ article, onClose, lang = "en" }) {
  // The feed passes a LEAN row (no reasoning text / company_info / _hi fields).
  // On open, fetch the full detail row by id and merge it in. We start from the
  // lean row so the modal renders instantly, then fills in the heavy fields.
  const [full, setFull] = useState(article);

  useEffect(() => {
    setFull(article);                       // reset to lean row when target changes
    const id = article?.id;
    if (!id) return;
    let cancelled = false;
    content.article(id)
      .then(({ data }) => { if (!cancelled && data?.article) setFull(data.article); })
      .catch(() => { /* keep lean row on failure */ });
    return () => { cancelled = true; };
  }, [article]);

  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => { document.removeEventListener("keydown", onKey); document.body.style.overflow = ""; };
  }, [onClose]);

  if (!article) return null;
  const a = full || article;
  const vColor = VERDICT_COLOR[a.stock_direction] || "var(--neutral)";
  // localized prose (Hindi when toggled and available, else English)
  const L = {
    title: pickText(a, "title", lang) || a.title,
    summary: pickText(a, "summary", lang),
    insight: pickText(a, "insight", lang),
    risk: pickText(a, "risk", lang),
    impact_reason: pickText(a, "impact_reason", lang),
    risk_reason: pickText(a, "risk_reason", lang),
    stock_reasoning: pickText(a, "stock_reasoning", lang),
  };

  return (
    <div
      onClick={onClose}
      style={{
        position: "fixed", inset: 0, zIndex: 100, background: "rgba(26,23,20,0.45)",
        backdropFilter: "blur(4px)", display: "flex", alignItems: "center",
        justifyContent: "center", padding: "2.5vh 1rem",
        animation: "fadein 0.2s ease both",
      }}
    >
      <style>{`
        @keyframes fadein { from { opacity: 0 } to { opacity: 1 } }
        @keyframes popin { from { transform: translateY(14px) scale(0.98); opacity: 0 } to { transform: translateY(0) scale(1); opacity: 1 } }
      `}</style>
      <aside
        onClick={(e) => e.stopPropagation()}
        style={{
          width: "min(880px, 100%)", maxHeight: "95vh",
          display: "flex", flexDirection: "column",
          /* glassmorphism */
          background: "rgba(255, 253, 248, 0.72)",
          backdropFilter: "blur(22px) saturate(140%)",
          WebkitBackdropFilter: "blur(22px) saturate(140%)",
          border: "1px solid rgba(255,255,255,0.5)",
          borderRadius: 16,
          boxShadow: "0 24px 70px rgba(26,23,20,0.28), inset 0 1px 0 rgba(255,255,255,0.6)",
          animation: "popin 0.26s cubic-bezier(0.2,0.8,0.2,1) both",
          overflow: "hidden",
        }}
      >
        {/* header */}
        <div style={{ flexShrink: 0, background: "rgba(255,253,248,0.55)", borderBottom: "1px solid var(--rule)", padding: "1.1rem 1.5rem", display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "1rem" }}>
          <div>
            <p className="kicker">{a.sub_category || a.category} · Analysis</p>
            <span className="mono" style={{ fontSize: "0.6rem", color: "var(--ink-faint)", letterSpacing: "0.08em" }}>
              {a.source}{a.published_at ? " · " + fmtDateTime(a.published_at) : ""}
              {a.news_region && a.news_region !== "Unknown" ? " · " + a.news_region : ""}
            </span>
          </div>
          <button onClick={onClose} className="mono"
            style={{ background: "none", border: "1px solid var(--rule-strong)", cursor: "pointer", fontSize: "0.7rem", padding: "0.4em 0.7em", color: "var(--ink-soft)", letterSpacing: "0.1em", borderRadius: 6 }}>
            ESC ✕
          </button>
        </div>

        {/* body — compact two-column layout so it fits without page scroll */}
        <div style={{ padding: "1.3rem 1.5rem", display: "flex", flexDirection: "column", gap: "1.1rem", overflowY: "auto" }}>
          <h2 style={{ fontSize: "1.35rem", lineHeight: 1.18 }}>
            <a href={a.url} target="_blank" rel="noreferrer" onClick={(e) => openArticle(e, a)} style={{ borderBottom: "1px solid var(--rule-strong)" }}>{L.title}</a>
          </h2>

          {/* verdict banner */}
          <div style={{ display: "flex", alignItems: "center", gap: "1rem", padding: "0.8rem 1.1rem", background: "var(--ink)", color: "var(--paper)", borderRadius: 10 }}>
            <span style={{ fontFamily: "var(--mono)", fontSize: "0.62rem", letterSpacing: "0.16em", textTransform: "uppercase", color: "var(--paper)", background: vColor, padding: "0.35em 0.8em", borderRadius: 4 }}>
              {a.stock_direction}
            </span>
            <span style={{ fontSize: "0.92rem", fontStyle: "italic" }}>{L.stock_reasoning}</span>
          </div>

          {a.summary && a.summary !== "No analysis" && (
            <div>
              <p className="mono" style={{ fontSize: "0.62rem", letterSpacing: "0.16em", textTransform: "uppercase", color: "var(--ink-faint)", marginBottom: "0.4rem" }}>{t("summary", lang)}</p>
              <p style={{ fontSize: "0.98rem", lineHeight: 1.55 }}>{L.summary}</p>
            </div>
          )}

          {a.insight && (
            <div style={{ background: "rgba(255,253,248,0.6)", border: "1px solid var(--rule)", padding: "0.85rem 1.1rem", borderLeft: "3px solid var(--accent)", borderRadius: 8 }}>
              <p className="mono" style={{ fontSize: "0.6rem", letterSpacing: "0.16em", textTransform: "uppercase", color: "var(--accent)", marginBottom: "0.35rem" }}>{t("takeaway", lang)}</p>
              <p style={{ fontSize: "0.94rem", fontStyle: "italic" }}>{L.insight}</p>
            </div>
          )}

          <Meter score={a.sentiment_score} lang={lang} />

          {/* impact + risk side by side to save vertical space */}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: "1rem 1.4rem" }}>
            <Block label={t("impact", lang)} level={a.impact} reason={L.impact_reason} lang={lang} />
            <Block label={t("risk", lang)} level={a.risk_level} reason={L.risk_reason} sentence={L.risk} lang={lang} />
          </div>

          {(a.companies?.length > 0 || a.key_topics?.length > 0) && (
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: "1rem 1.4rem" }}>
              {a.companies?.length > 0 && (
                <div>
                  <p className="mono" style={{ fontSize: "0.62rem", letterSpacing: "0.16em", textTransform: "uppercase", color: "var(--ink-faint)", marginBottom: "0.4rem" }}>{t("companies", lang)}</p>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: "0.4rem" }}>
                    {a.companies.map((c, i) => (
                      <span key={i} className="mono" style={{ fontSize: "0.66rem", color: "var(--accent)", border: "1px solid var(--accent)", padding: "0.2em 0.65em", borderRadius: 4 }}>{c}</span>
                    ))}
                  </div>
                </div>
              )}

              {a.key_topics?.length > 0 && (
                <div>
                  <p className="mono" style={{ fontSize: "0.62rem", letterSpacing: "0.16em", textTransform: "uppercase", color: "var(--ink-faint)", marginBottom: "0.4rem" }}>{t("topics", lang)}</p>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: "0.4rem" }}>
                    {a.key_topics.map((topic, i) => (
                      <span key={i} className="mono" style={{ fontSize: "0.62rem", color: "var(--ink-faint)", border: "1px solid var(--rule)", padding: "0.2em 0.6em", borderRadius: 4 }}>{topic}</span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </aside>
    </div>
  );
}