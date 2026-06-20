// ─────────────────────────────────────────────────────────────────────────────
// Language layer — single source of truth for everything language-related.
//
// There are TWO separate language concepts in this app; keep them distinct:
//
//   1. DISPLAY language  (`lang`, "en" | "hi")
//      Which language the ANALYSIS prose is shown in. Hindi values live in the
//      article's `*_hi` fields; `pickText` returns them when lang === "hi" and a
//      translation exists, otherwise it falls back to English. So Hindi is a
//      graceful enhancement: older un-translated articles simply show English.
//
//   2. SOURCE language   (the article's detected `language`, e.g. "en", "hi",
//      "es", "ja", …) — used only by the feed's language FILTER chips. This is
//      about which outlet/language a story was published in, NOT how we display
//      the analysis. `LANG_LABEL` / `LANG_EN_NAME` drive those chips.
// ─────────────────────────────────────────────────────────────────────────────

// ── 1) DISPLAY language ──────────────────────────────────────────────────────

// Languages the analysis can be DISPLAYED in (drives the en/hi toggle).
export const DISPLAY_LANGS = [
  { code: "en", label: "EN", name: "English" },
  { code: "hi", label: "हिं", name: "Hindi" },
];

// pickText(article, "summary", lang) → the Hindi value when lang==="hi" and a
// non-empty `summary_hi` exists, otherwise the English `summary`.
export function pickText(obj, field, lang) {
  if (!obj) return "";
  if (lang === "hi") {
    const hi = obj[field + "_hi"];
    if (hi && String(hi).trim()) return hi;
  }
  return obj[field] || "";
}

// UI label dictionary so static chrome (headers, buttons) can switch language
// too. Falls back to English, then to the raw key, so a missing translation is
// never fatal.
const UI = {
  en: {
    sent: "Sent", sentiment: "Sentiment", impact: "Impact", risk: "Risk",
    viewAnalysis: "View Analysis →", awaiting: "Awaiting analysis",
    analyze: "Analyze →", analyzing: "Analyzing…",
    summary: "Summary", takeaway: "Investor Takeaway",
    companies: "Companies", topics: "Topics", why: "Why",
    category: "Category", q: "Search",
    readArticle: "Read full article →", published: "Published",
    region: "Region", language: "Language", source: "Source",
  },
  hi: {
    sent: "भाव", sentiment: "भावना", impact: "प्रभाव", risk: "जोखिम",
    viewAnalysis: "विश्लेषण देखें →", awaiting: "विश्लेषण प्रतीक्षित",
    analyze: "विश्लेषण करें →", analyzing: "विश्लेषण हो रहा…",
    summary: "सारांश", takeaway: "निवेशक सलाह",
    companies: "कंपनियाँ", topics: "विषय", why: "कारण",
    category: "श्रेणी", q: "खोजें",
    readArticle: "पूरा लेख पढ़ें →", published: "प्रकाशित",
    region: "क्षेत्र", language: "भाषा", source: "स्रोत",
  },
};

export function t(key, lang) {
  return (UI[lang] && UI[lang][key]) || UI.en[key] || key;
}

// ── 2) SOURCE language (feed filter chips) ───────────────────────────────────

// Code → native-script label shown ON the chip.
export const LANG_LABEL = {
  en: "English", "en-US": "English (US)", "en-GB": "English (UK)",
  "en-IN": "English (IN)", "en-AU": "English (AU)", "en-CA": "English (CA)",
  "en-SG": "English (SG)", "en-NG": "English (NG)", "en-ZA": "English (ZA)",
  "en-IE": "English (IE)", "en-PH": "English (PH)",
  hi: "हिंदी", bn: "বাংলা", ta: "தமிழ்", te: "తెలుగు",
  gu: "ગુજરાતી", kn: "ಕನ್ನಡ", ml: "മലയാളം", pa: "ਪੰਜਾਬੀ", mr: "मराठी",
  es: "Español", fr: "Français", de: "Deutsch", pt: "Português", it: "Italiano",
  ar: "العربية", zh: "中文", ja: "日本語", ko: "한국어", ru: "Русский",
  uk: "Українська", nl: "Nederlands", pl: "Polski", sv: "Svenska",
  id: "Bahasa", th: "ไทย", vi: "Tiếng Việt",
};

// Code → ENGLISH name, shown on hover (so non-readers can still tell them apart).
export const LANG_EN_NAME = {
  en: "English", "en-US": "English (United States)", "en-GB": "English (United Kingdom)",
  "en-IN": "English (India)", "en-AU": "English (Australia)", "en-CA": "English (Canada)",
  "en-SG": "English (Singapore)", "en-NG": "English (Nigeria)", "en-ZA": "English (South Africa)",
  "en-IE": "English (Ireland)", "en-PH": "English (Philippines)",
  hi: "Hindi", bn: "Bengali", ta: "Tamil", te: "Telugu", gu: "Gujarati",
  kn: "Kannada", ml: "Malayalam", pa: "Punjabi", mr: "Marathi",
  es: "Spanish", fr: "French", de: "German", pt: "Portuguese", it: "Italian",
  ar: "Arabic", zh: "Chinese", ja: "Japanese", ko: "Korean", ru: "Russian",
  uk: "Ukrainian", nl: "Dutch", pl: "Polish", sv: "Swedish",
  id: "Indonesian", th: "Thai", vi: "Vietnamese",
};

// Resolve a (possibly unknown) language code to its chip label + hover name,
// degrading gracefully: an unseen code shows itself rather than breaking.
export function langLabel(code) {
  return LANG_LABEL[code] || code || "Unknown";
}
export function langName(code) {
  return LANG_EN_NAME[code] || LANG_LABEL[code] || code || "Unknown";
}

// ── shared date formatting ───────────────────────────────────────────────────

// Format a timestamp as "9 Jun 2026, 16:30" (24-hour, local time). Returns ""
// for missing/invalid values so callers can guard cleanly.
export function fmtDateTime(value) {
  if (!value) return "";
  const d = new Date(value);
  if (isNaN(d)) return "";
  const date = d.toLocaleDateString("en-GB", {
    day: "numeric", month: "short", year: "numeric",
  });
  const time = d.toLocaleTimeString("en-GB", {
    hour: "2-digit", minute: "2-digit", hour12: false,
  });
  return `${date}, ${time}`;
}
