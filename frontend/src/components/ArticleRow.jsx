// Row-style article card (horizontal). Shows analysis inline along the row.
import CompanyTag from "./CompanyTag.jsx";
import { pickText, t, fmtDateTime } from "../api/lang.js";
import { actions } from "../api/client.js";

// A stored URL that still points at Google News needs lazy resolution on click.
const isGoogleRedirect = (u) => typeof u === "string" && u.includes("news.google.com");

// Open an article link. If it's still a Google-News redirect, resolve it to the
// real publisher URL first (one-time, cached server-side), then navigate. We
// open the tab synchronously so the browser doesn't block the pop-up, and just
// point it at the resolved URL once we have it.
async function openArticle(e, a) {
  if (!a?.url) return;
  if (!isGoogleRedirect(a.url)) return;       // already real → let the <a> work
  e.preventDefault();
  const tab = window.open("about:blank", "_blank", "noopener,noreferrer");
  try {
    const { data } = await actions.resolveUrl(a.id);
    const dest = (data && data.url) || a.url;
    if (tab) tab.location.href = dest;
    else window.location.href = dest;
    a.url = dest;                              // update in-place so next click is instant
  } catch {
    if (tab) tab.location.href = a.url;        // fall back to the redirect (still works)
  }
}

const VERDICT_COLOR = { Bullish: "var(--bull)", Bearish: "var(--bear)", Neutral: "var(--neutral)" };
const IMPACT_COLOR = { high: "var(--accent)", medium: "var(--ink-soft)", low: "var(--ink-faint)" };

// Region signs shown on the card (hover shows the full region name).
const REGION_SIGN = {
  "India": "🇮🇳", "Asia": "🌏", "North America": "🌎", "South America": "🌎",
  "Europe": "🇪🇺", "Africa": "🌍", "Oceania": "🦘", "Middle East": "🕌",
};

// Detected-language code -> short display label (hover shows full name via title).
const LANG_NAME = {
  en: "EN", "en-US": "EN-US", "en-GB": "EN-UK", "en-IN": "EN-IN",
  "en-AU": "EN-AU", "en-CA": "EN-CA", "en-SG": "EN-SG", "en-NG": "EN-NG",
  "en-ZA": "EN-ZA", "en-IE": "EN-IE", "en-PH": "EN-PH",
  hi: "हिं", bn: "বাং", ta: "தமி", te: "తెలు", gu: "ગુજ",
  kn: "ಕನ್ನ", ml: "മല", pa: "ਪੰਜਾ", ar: "عربي", zh: "中文", ja: "日本",
  ko: "한국", ru: "Рус",
};

function Verdict({ direction }) {
  const c = VERDICT_COLOR[direction] || "var(--neutral)";
  return (
    <span style={{
      fontFamily: "var(--mono)", fontSize: "0.58rem", letterSpacing: "0.16em",
      textTransform: "uppercase", color: "var(--paper)", background: c,
      padding: "0.3em 0.65em", whiteSpace: "nowrap",
    }}>{direction}</span>
  );
}

function ScorePill({ score }) {
  const s = Math.max(-1, Math.min(1, Number(score) || 0));
  const color = s > 0.15 ? "var(--positive)" : s < -0.15 ? "var(--negative)" : "var(--neutral)";
  return (
    <span className="mono" style={{ fontSize: "0.72rem", color, fontWeight: 500 }}>
      {s > 0 ? "+" : ""}{s.toFixed(2)}
    </span>
  );
}

// FIXED: added onViewAnalysis to the props so the View Analysis button works
export default function ArticleRow({ a, onViewAnalysis, onAnalyze, analyzing = false, companyMeta = {}, lang = "en" }) {
  const analyzed = a.summary && a.summary !== "No analysis";
  const title = pickText(a, "title", lang) || a.title;
  const summary = pickText(a, "summary", lang);
  // build a quick lookup from the article's own company_info, fall back to the
  // global directory passed from the dashboard.
  const localInfo = {};
  for (const ci of a.company_info || []) {
    if (ci && ci.name) localInfo[ci.name.toLowerCase()] = ci;
  }
  const metaFor = (name) =>
    localInfo[name.toLowerCase()] || companyMeta[name.toLowerCase()] || null;
  return (
    <article
      className="article-row card-hover"
      style={{
        background: "var(--paper-raised)", border: "1px solid var(--rule)",
        padding: "1.3rem 1.5rem",
      }}
      onMouseEnter={(e) => {
        e.currentTarget.style.borderColor = "var(--rule-strong)";
        e.currentTarget.style.boxShadow = "var(--shadow-md)";
        e.currentTarget.style.transform = "translateX(3px)";
      }}
      onMouseLeave={(e) => {
        e.currentTarget.style.borderColor = "var(--rule)";
        e.currentTarget.style.boxShadow = "none";
        e.currentTarget.style.transform = "translateX(0)";
      }}
    >
      {/* left: headline + meta */}
      <div style={{ minWidth: 0 }}>
        <div style={{ display: "flex", alignItems: "baseline", gap: "0.8rem", marginBottom: "0.4rem", flexWrap: "wrap" }}>
          <span className="kicker">{a.sub_category || a.category}</span>
          {a.news_region && a.news_region !== "Unknown" && (
            <span className="mono" title={`Region: ${a.news_region}`} style={{
              fontSize: "0.52rem", letterSpacing: "0.1em", textTransform: "uppercase",
              padding: "0.18em 0.5em", border: "1px solid var(--rule-strong)",
              borderRadius: "2px", color: "var(--ink-soft)", cursor: "help",
              display: "inline-flex", alignItems: "center", gap: "0.3em",
            }}>
              {REGION_SIGN[a.news_region] || "🌐"} {a.news_region}
            </span>
          )}
          {a.language && (
            <span className="mono" title={`Language: ${LANG_NAME[a.language] || a.language}`} style={{
              fontSize: "0.52rem", letterSpacing: "0.1em", textTransform: "uppercase",
              padding: "0.18em 0.5em", border: "1px solid var(--rule-strong)",
              borderRadius: "2px", color: "var(--ink-soft)", cursor: "help",
            }}>
              {LANG_NAME[a.language] || a.language}
            </span>
          )}
          {analyzed && (
            <span className="mono" style={{
              fontSize: "0.52rem", letterSpacing: "0.1em", textTransform: "uppercase",
              padding: "0.18em 0.55em", borderRadius: "2px",
              background: "var(--positive, #2a6147)", color: "#fff",
              display: "inline-flex", alignItems: "center", gap: "0.3em",
            }}>
              ✓ Analyzed
            </span>
          )}
          <span className="mono" style={{ fontSize: "0.58rem", color: "var(--ink-faint)", letterSpacing: "0.08em" }}>
            {a.source}{a.published_at ? " · " + fmtDateTime(a.published_at) : ""}
          </span>
        </div>

        <h3 style={{ fontSize: "1.18rem", lineHeight: 1.2, marginBottom: "0.5rem" }}>
          <a href={a.url} target="_blank" rel="noreferrer"
             onClick={(e) => openArticle(e, a)}
             style={{ borderBottom: "1px solid transparent", transition: "border-color 0.2s" }}
             onMouseEnter={(e) => (e.target.style.borderColor = "var(--accent)")}
             onMouseLeave={(e) => (e.target.style.borderColor = "transparent")}>
            {title}
          </a>
        </h3>

        {analyzed && summary && (
          <p style={{ fontSize: "0.92rem", color: "var(--ink-soft)", lineHeight: 1.5, marginBottom: "0.6rem" }}>
            {summary}
          </p>
        )}

        {/* company tags — click opens the company's website, hover shows info */}
        {a.companies?.length > 0 && (
          <div style={{ display: "flex", flexWrap: "wrap", gap: "0.4rem", marginTop: "0.4rem" }}>
            {a.companies.map((c, i) => (
              <CompanyTag
                key={i}
                name={c}
                meta={metaFor(c)}
              />
            ))}
          </div>
        )}
      </div>

      {/* right: analysis readout */}
      <div className="article-aside">
        {analyzed ? (
          <>
            <Verdict direction={a.stock_direction} />
            <div style={{ display: "flex", alignItems: "baseline", gap: "0.4rem" }}>
              <span className="mono" style={{ fontSize: "0.54rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--ink-faint)" }}>{t("sent", lang)}</span>
              <ScorePill score={a.sentiment_score} />
            </div>
            <span className="mono" style={{ fontSize: "0.58rem", textTransform: "uppercase", letterSpacing: "0.06em", color: IMPACT_COLOR[a.impact] || "var(--ink-soft)" }}>
              {t("impact", lang)}: {a.impact}
            </span>
            <span className="mono" style={{ fontSize: "0.58rem", textTransform: "uppercase", letterSpacing: "0.06em", color: IMPACT_COLOR[a.risk_level] || "var(--ink-soft)" }}>
              {t("risk", lang)}: {a.risk_level}
            </span>
            <button
              onClick={() => onViewAnalysis?.(a)}
              className="mono"
              style={{
                marginTop: "0.4rem", fontSize: "0.58rem", letterSpacing: "0.12em",
                textTransform: "uppercase", cursor: "pointer", color: "var(--ink)",
                background: "transparent", border: "1px solid var(--ink)",
                padding: "0.4em 0.8em", transition: "background 0.2s, color 0.2s",
              }}
              onMouseEnter={(e) => { e.target.style.background = "var(--ink)"; e.target.style.color = "var(--paper)"; }}
              onMouseLeave={(e) => { e.target.style.background = "transparent"; e.target.style.color = "var(--ink)"; }}
            >
              {t("viewAnalysis", lang)}
            </button>
          </>
        ) : (
          <>
            <span className="mono" style={{ fontSize: "0.58rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--ink-faint)" }}>
              {t("awaiting", lang)}
            </span>
            <button
              onClick={() => onAnalyze?.(a)}
              disabled={analyzing}
              className="mono"
              style={{
                marginTop: "0.2rem", fontSize: "0.58rem", letterSpacing: "0.12em",
                textTransform: "uppercase", cursor: analyzing ? "wait" : "pointer",
                color: "var(--paper)", background: "var(--accent)",
                border: "1px solid var(--accent)", padding: "0.4em 0.9em",
                opacity: analyzing ? 0.7 : 1,
                transition: "background 0.2s, opacity 0.2s", whiteSpace: "nowrap",
              }}
              onMouseEnter={(e) => { if (!analyzing) e.target.style.background = "var(--accent-deep)"; }}
              onMouseLeave={(e) => { e.target.style.background = "var(--accent)"; }}
            >
              {analyzing ? t("analyzing", lang) : t("analyze", lang)}
            </button>
          </>
        )}
      </div>
    </article>
  );
}