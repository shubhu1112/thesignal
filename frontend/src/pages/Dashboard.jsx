import { useEffect, useState, useCallback, useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { content, actions } from "../api/client";
import { useAuth } from "../api/auth-context.jsx";
import ArticleRow from "../components/ArticleRow.jsx";
import StatBar from "../components/StatBar.jsx";
import AnalysisModal from "../components/AnalysisModal.jsx";  // analysis modal
import FilterBar from "../components/FilterBar.jsx";
import { langLabel, langName } from "../api/lang.js";

const DEFAULT_FILTERS = {
  q: "",
  fields: ["title", "description", "summary", "companies", "key_topics"],
  companies: [],
  companyMode: "any",   // "any" (OR) | "all" (AND)
  sentiment: "",
  impact: "",
  date: "",             // YYYY-MM-DD — filters by published_at date
  region: "",           // "" | "Indian" | "International"
  subCategory: "",      // "" | a sub-category name — chip filter
};

// Only these categories render full article rows on the desk. Every other
// category shows its sub-category names only (a teaser to subscribe).
const NEWS_CATEGORIES = new Set(["technology", "business"]);

export default function Dashboard() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [sections, setSections] = useState([]);
  const [stats, setStats] = useState(null);
  const [meta, setMeta] = useState(null);
  const [companies, setCompanies] = useState([]);     // [{name, website, blurb, count}]
  const [loading, setLoading] = useState(true);
  const [activeCat, setActiveCat] = useState(null);
  const [toast, setToast] = useState("");

  const [filters, setFilters] = useState(DEFAULT_FILTERS);
  const [selected, setSelected] = useState(null);   // which article the modal shows (null = closed)
  const [analyzingId, setAnalyzingId] = useState(null);  // article id being analyzed via per-card button
  const lang = "en";  // analysis display language (Hindi toggle removed from UI)

  // NEW: when a date is picked, we pull that day's stories straight from the DB
  // (analyzed + not) via /api/by-date, instead of filtering the loaded feed.
  const [dateArticles, setDateArticles] = useState(null);  // null = no date active
  const [dateLoading, setDateLoading] = useState(false);
  // Desk performance: cap rows rendered per sub-section; "Show more" reveals +100.
  const PAGE_SIZE = 40;
  const [visibleCounts, setVisibleCounts] = useState({});   // sub_category -> count
  // NEW: clickable region filter on the desk (server-side). "all" = no filter.
  const [regionFilter, setRegionFilter] = useState("all");
  const [regions, setRegions] = useState([]);   // [{region, count}]
  // NEW: clickable language filter on the desk (server-side).
  const [languageFilter, setLanguageFilter] = useState("all");
  const [languages, setLanguages] = useState([]);  // [{language, count}]

  // name(lower) -> {name, website, blurb} for hover cards
  const companyMeta = useMemo(() => {
    const m = {};
    for (const c of companies) m[c.name.toLowerCase()] = c;
    return m;
  }, [companies]);

  const activeCompanySet = useMemo(() => new Set(filters.companies), [filters.companies]);

  // Sections depend on the active region/language filters, so they refetch when
  // those change. This is the only call that needs to re-run on filtering.
  const loadSections = useCallback(async () => {
    setLoading(true);
    try {
      const sub = await content.bySubcategory(regionFilter, languageFilter);
      const secs = sub.data.sections || [];
      setSections(secs);
      if (secs.length && !activeCat) setActiveCat(secs[0].category);
    } catch {
      setToast("Could not load the desk. Is the backend running?");
    } finally { setLoading(false); }
  }, [activeCat, regionFilter, languageFilter]);

  // "Chrome" = stats, meta, company directory, and the region/language chips.
  // These do NOT change when you filter, so they load once on mount (and after a
  // pull/analyze), not on every filter toggle. Keeps filtering snappy at scale.
  const loadChrome = useCallback(async () => {
    try {
      const [st, mt, co, rg, lg] = await Promise.all([
        content.stats(), content.meta(),
        content.companies().catch(() => ({ data: { companies: [], directory: [] } })),
        content.regions().catch(() => ({ data: { regions: [] } })),
        content.languages().catch(() => ({ data: { languages: [] } })),
      ]);
      setStats(st.data);
      setMeta(mt.data);
      setRegions(rg.data.regions || []);
      setLanguages(lg.data.languages || []);
      const dir = co.data.directory
        || (co.data.companies || []).map((n) => ({ name: n, website: "", blurb: "", count: 0 }));
      setCompanies(dir);
    } catch { /* chrome is non-critical; sections still render */ }
  }, []);

  // Full refresh (used after Pull/Analyze): reload everything.
  const load = useCallback(async () => {
    await Promise.all([loadSections(), loadChrome()]);
  }, [loadSections, loadChrome]);

  // On mount: load chrome once. On filter change: only sections re-run.
  useEffect(() => { loadChrome(); }, [loadChrome]);          // eslint-disable-line
  useEffect(() => { loadSections(); }, [regionFilter, languageFilter]); // eslint-disable-line

  // Fetch the selected day's stories directly from the DB. Runs whenever the
  // date filter changes; clears back to the normal feed when the date is removed.
  useEffect(() => {
    let cancelled = false;
    if (!filters.date) { setDateArticles(null); setDateLoading(false); return; }
    setDateLoading(true);
    content.byDate(filters.date)
      .then(({ data }) => { if (!cancelled) setDateArticles(data.articles || []); })
      .catch(() => { if (!cancelled) setDateArticles([]); })
      .finally(() => { if (!cancelled) setDateLoading(false); });
    return () => { cancelled = true; };
  }, [filters.date]);

  // Pull News / Run Analysis moved to the admin dashboard; users only read here.

  // replace an article (matched by url) wherever it appears in the loaded trees
  const patchArticle = useCallback((updated) => {
    const swap = (arr) => arr.map((x) => (x.url === updated.url ? updated : x));
    setSections((secs) => secs.map((sec) => ({
      ...sec,
      sub_sections: (sec.sub_sections || []).map((ss) => ({
        ...ss, articles: swap(ss.articles || []),
      })),
    })));
    setDateArticles((da) => (da ? swap(da) : da));
  }, []);

  // analyze a single article on demand (per-card button)
  const analyzeOne = async (article) => {
    if (!article?.id) {
      setToast("This article can't be analyzed individually yet — try Pull News again.");
      return;
    }
    setAnalyzingId(article.id); setToast("");
    try {
      const { data } = await actions.analyzeOne(article.id);
      if (data?.article) {
        patchArticle(data.article);
        setToast("Analyzed: " + (data.article.title || "article"));
      }
    } catch (err) {
      setToast(err?.response?.data?.detail || "Could not analyze that article.");
    } finally { setAnalyzingId(null); }
  };

  // When a date is active, group that day's DB results into the same
  // {category -> sub_sections -> articles} shape the feed uses, so all the
  // downstream rendering (filters, rows, sections) works unchanged.
  const dateSections = useMemo(() => {
    if (!dateArticles) return null;
    const tree = {};
    for (const a of dateArticles) {
      const cat = a.category || "General News";
      const sub = a.sub_category || "General News";
      tree[cat] = tree[cat] || {};
      tree[cat][sub] = tree[cat][sub] || [];
      tree[cat][sub].push(a);
    }
    return Object.entries(tree).map(([category, subs]) => ({
      category,
      count: Object.values(subs).reduce((n, arr) => n + arr.length, 0),
      sub_sections: Object.entries(subs).map(([sub_category, articles]) => ({
        sub_category, count: articles.length, articles,
      })),
    })).sort((a, b) => b.count - a.count);
  }, [dateArticles]);

  // the live list of category sections — date results take over when present
  const activeSections = dateSections || sections;

  const current = activeSections.find((s) => s.category === activeCat) || activeSections[0];

  // total articles available in the active category (pre-filter), for the "x / y" readout
  const totalAll = useMemo(
    () => (current?.sub_sections || []).reduce((n, s) => n + s.articles.length, 0),
    [current]
  );

  const filteredSubs = useMemo(() => {
    if (!current?.sub_sections) return [];
    const f = filters;
    const q = f.q.trim().toLowerCase();
    const hasQuery = q.length > 0;

    // build the searchable haystack only from the selected fields (only ever
    // called when there's an active query, so it's off the hot path otherwise)
    const haystack = (a) =>
      f.fields.map((field) => {
        const val = a[field];
        if (Array.isArray(val)) return val.join(" ");
        return val || "";
      }).join(" ").toLowerCase();

    const matches = (a) => {
      // cheap discrete checks first; the string search runs last and only if set
      if (f.companies.length) {
        const arts = a.companies || [];
        const ok = f.companyMode === "all"
          ? f.companies.every((c) => arts.includes(c))
          : f.companies.some((c) => arts.includes(c));
        if (!ok) return false;
      }
      if (f.sentiment && a.sentiment !== f.sentiment) return false;
      if (f.impact && a.impact !== f.impact) return false;
      if (f.region && a.news_region !== f.region) return false;
      if (f.subCategory && (a.sub_category || "General News") !== f.subCategory) return false;
      // NOTE: the date filter is handled server-side via /api/by-date — when a
      // date is picked the list already contains only that day's stories, so we
      // do not re-filter by date here (avoids UTC-vs-local boundary mismatches).
      if (hasQuery && !haystack(a).includes(q)) return false;
      return true;
    };

    // Parse each published_at exactly once into a numeric epoch, then sort on the
    // cached number. Avoids re-constructing Date objects inside every comparison.
    const ts = (a) => {
      const t = Date.parse(a.published_at || "");
      return Number.isNaN(t) ? 0 : t;
    };
    const sortArticles = (x, y) => ts(y) - ts(x);

    const isGeneral = (name) => (name || "").trim().toLowerCase().includes("general");
    const showsNews = NEWS_CATEGORIES.has((current.category || "").toLowerCase());

    const mapped = current.sub_sections
      .map((sub) => ({ ...sub, articles: sub.articles.filter(matches).sort(sortArticles) }));

    // News categories (tech/business): only keep subs that have matching stories.
    // Other categories: keep every sub so its NAME shows (rows hidden in render),
    // but still respect an active sub-category chip selection.
    const kept = showsNews
      ? mapped.filter((sub) => sub.articles.length > 0)
      : mapped.filter((sub) => !filters.subCategory || sub.sub_category === filters.subCategory);

    // newest timestamp within a section (articles already sorted, so [0])
    const newestTs = (sub) => (sub.articles[0] ? ts(sub.articles[0]) : 0);

    return kept.sort((a, b) => {
      // push the "General" (un-analyzed) section to the bottom
      const ag = isGeneral(a.sub_category) ? 1 : 0;
      const bg = isGeneral(b.sub_category) ? 1 : 0;
      if (ag !== bg) return ag - bg;
      // otherwise: the section with the most RECENT story comes first
      return newestTs(b) - newestTs(a);
    });
  }, [current, filters]);

  // does the active category render full article rows?
  const showsNews = NEWS_CATEGORIES.has((current?.category || "").toLowerCase());

  // sub-category names available in the active category (for the chip filter),
  // sorted by story count desc, General pushed last.
  const subCategoryOptions = useMemo(() => {
    const subs = current?.sub_sections || [];
    return [...subs]
      .sort((a, b) => {
        const ag = (a.sub_category || "").toLowerCase().includes("general") ? 1 : 0;
        const bg = (b.sub_category || "").toLowerCase().includes("general") ? 1 : 0;
        if (ag !== bg) return ag - bg;
        return b.count - a.count;
      })
      .map((s) => ({ name: s.sub_category, count: s.count }));
  }, [current]);

  const totalShown = filteredSubs.reduce((n, s) => n + s.articles.length, 0);

  // true when a filter other than the date is narrowing results (for messaging)
  const anyOtherFilterActive =
    !!(filters.q || filters.companies.length || filters.sentiment ||
       filters.impact || filters.region);

  return (
    <main>
      <StatBar stats={stats} meta={meta} />

      <div className="container" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "1rem", padding: "1.4rem 1.5rem", flexWrap: "wrap" }}>
        <div>
          <p className="kicker">The Desk - Live Feed</p>
          <h2 style={{ fontSize: "1.7rem", marginTop: "0.2rem" }}>Today's Analyzed Headlines</h2>
        </div>
        <div style={{ display: "flex", gap: "0.7rem", alignItems: "center", flexWrap: "wrap" }}>
          {/* Region chips — server-side filter; news_region is tagged at pull time. */}
          <div style={{ display: "inline-flex", gap: "0.4rem", flexWrap: "wrap" }}>
            {[{ region: "all", count: null }, ...regions].map(({ region, count }) => {
              const active = regionFilter === region;
              return (
                <button key={region} onClick={() => setRegionFilter(region)}
                  className="mono" aria-pressed={active}
                  title={region === "all" ? "All regions" : `Show ${region} news`}
                  style={{
                    fontSize: "0.64rem", letterSpacing: "0.06em", padding: "0.4em 0.7em",
                    cursor: "pointer", border: "1px solid var(--rule-strong)",
                    background: active ? "var(--accent)" : "var(--paper-raised)",
                    color: active ? "var(--paper)" : "var(--ink-soft)",
                    transition: "background 0.18s, color 0.18s",
                  }}>
                  {region === "all" ? "All" : region}
                  {count != null && <span style={{ opacity: 0.6, marginLeft: "0.3em" }}>{count}</span>}
                </button>
              );
            })}
          </div>

          {/* Language chips — server-side filter by detected language. */}
          <div style={{ display: "inline-flex", gap: "0.4rem", flexWrap: "wrap" }}>
            {[{ language: "all", count: null }, ...languages].map(({ language: lc, count }) => {
              const active = languageFilter === lc;
              return (
                <button key={lc} onClick={() => setLanguageFilter(lc)}
                  className="mono" aria-pressed={active}
                  title={lc === "all" ? "All languages" : `Show ${langName(lc)} news`}
                  style={{
                    fontSize: "0.64rem", letterSpacing: "0.06em", padding: "0.4em 0.7em",
                    cursor: "pointer", border: "1px solid var(--rule-strong)",
                    background: active ? "var(--accent)" : "var(--paper-raised)",
                    color: active ? "var(--paper)" : "var(--ink-soft)",
                    transition: "background 0.18s, color 0.18s",
                  }}>
                  {lc === "all" ? "All" : langLabel(lc)}
                  {count != null && <span style={{ opacity: 0.6, marginLeft: "0.3em" }}>{count}</span>}
                </button>
              );
            })}
          </div>
        </div>
      </div>

      {toast && (
        <div className="container" style={{ paddingBottom: "0.5rem" }}>
          <p className="mono" style={{ fontSize: "0.7rem", color: "var(--positive)", letterSpacing: "0.05em" }}>{toast}</p>
        </div>
      )}

      <div className="container"><hr className="hairline-strong" /></div>

      {loading ? (
        <div style={{ display: "grid", placeItems: "center", padding: "5rem" }}>
          <span className="spinner" style={{ width: 28, height: 28 }} />
        </div>
      ) : sections.length === 0 ? (
        <EmptyState isAdmin={user?.is_admin} />
      ) : (
        <>
          <div className="container" style={{ display: "flex", gap: "1.4rem", padding: "1.2rem 1.5rem 0.6rem", flexWrap: "wrap" }}>
            {activeSections.map((s) => (
              <button key={s.category} onClick={() => { setActiveCat(s.category); setFilters((f) => ({ ...f, subCategory: "" })); }}
                className="mono"
                style={{
                  background: "none", border: "none", cursor: "pointer",
                  fontSize: "0.74rem", letterSpacing: "0.12em", textTransform: "uppercase",
                  color: current?.category === s.category ? "var(--accent)": "var(--ink-soft)",
                  borderBottom: current?.category === s.category ? "2px solid var(--accent)" : "2px solid transparent",
                  paddingBottom: "0.35rem", transition: "color 0.2s, border-color 0.2s",
                }}>
                {s.category} <span style={{ color: "var(--ink-faint)" }}>- {s.count}</span>
              </button>
            ))}
          </div>

          <FilterBar
            value={filters}
            onChange={setFilters}
            directory={companies}
            totalShown={totalShown}
            totalAll={totalAll}
            subCategories={subCategoryOptions}
          />

          <div className="container" style={{ padding: "2rem 1.5rem 4rem" }}>
            {dateLoading ? (
              <div style={{ display: "grid", placeItems: "center", padding: "3rem" }}>
                <span className="spinner" style={{ width: 24, height: 24 }} />
              </div>
            ) : !showsNews ? (
              /* locked category — no sub-category list in the body, just the
                 centered subscribe card. Sub-categories remain in the FilterBar. */
              <SubscribeTeaser
                category={current?.category}
                onSubscribe={() => navigate("/pricing")}
              />
            ) : filteredSubs.length === 0 ? (
              <p style={{ textAlign: "center", color: "var(--ink-soft)", fontStyle: "italic", padding: "3rem 0" }}>
                {filters.date
                  ? `No stories published on ${filters.date}${anyOtherFilterActive ? " match these filters" : ""}.`
                  : "No stories match these filters."}
              </p>
            ) : (
              <>
                {filteredSubs.map((sub) => (
                  <section key={sub.sub_category} style={{ marginBottom: "2.6rem" }}>
                    <div style={{ display: "flex", alignItems: "baseline", gap: "1rem", marginBottom: "1rem" }}>
                      <h3 style={{ fontSize: "1.45rem" }}>{sub.sub_category}</h3>
                      <hr className="hairline" style={{ flex: 1 }} />
                      <span className="mono" style={{ fontSize: "0.64rem", color: "var(--ink-faint)", letterSpacing: "0.1em" }}>
                        {sub.articles.length} {sub.articles.length === 1 ? "story" : "stories"}
                      </span>
                    </div>
                    <div style={{ display: "flex", flexDirection: "column", gap: "0.9rem" }}>
                      {(() => {
                        const cap = visibleCounts[sub.sub_category] || PAGE_SIZE;
                        const shown = sub.articles.slice(0, cap);
                        return shown.map((a, i) => (
                          <div key={a.url} className="rise" style={{ animationDelay: Math.min(i * 0.03, 0.4) + "s" }}>
                            <ArticleRow
                              a={a}
                              lang={lang}
                              companyMeta={companyMeta}
                              onViewAnalysis={setSelected}
                              onAnalyze={analyzeOne}
                              analyzing={analyzingId === a.id}
                            />
                          </div>
                        ));
                      })()}
                    </div>
                    {sub.articles.length > (visibleCounts[sub.sub_category] || PAGE_SIZE) && (
                      <div style={{ textAlign: "center", marginTop: "1.2rem" }}>
                        <button className="btn-ghost btn"
                          onClick={() => setVisibleCounts((v) => ({
                            ...v,
                            [sub.sub_category]: (v[sub.sub_category] || PAGE_SIZE) + PAGE_SIZE,
                          }))}>
                          Show more ({sub.articles.length - (visibleCounts[sub.sub_category] || PAGE_SIZE)} more)
                        </button>
                      </div>
                    )}
                  </section>
                ))}

                {user?.plan === "free" && (
                  <SubscribeTeaser onSubscribe={() => navigate("/pricing")} />
                )}
              </>
            )}
          </div>
        </>
      )}

      {selected && <AnalysisModal article={selected} lang={lang} onClose={() => setSelected(null)} />}
    </main>
  );
}


function SubscribeTeaser({ onSubscribe, category }) {
  return (
    <div style={{ display: "flex", justifyContent: "center", padding: category ? "2rem 1rem" : "0" }}>
      <div style={{
        marginTop: category ? 0 : "2.5rem", textAlign: "center", padding: "2.6rem 2rem",
        background: "var(--paper-raised)", border: "1px solid var(--rule)",
        borderTop: "3px solid var(--accent)", maxWidth: 560, width: "100%",
        boxShadow: category ? "var(--shadow-lg)" : "none",
      }}>
        <p className="kicker" style={{ marginBottom: "0.6rem" }}>Unlock the full desk</p>
        <h3 style={{ fontSize: "1.6rem", marginBottom: "0.7rem" }}>
          Subscribe to view more than 200 analyzed news in 2 mins
        </h3>
        <p style={{ color: "var(--ink-soft)", maxWidth: 460, margin: "0 auto 1.6rem", fontSize: "1.02rem" }}>
          {category
            ? `Full analyzed ${category} stories are available on a paid plan — sentiment, impact, risk and market signal on every headline.`
            : "You're on the free plan. Upgrade to read full analyzed stories across every category — sentiment, impact, risk and market signal on each headline."}
        </p>
        <button className="btn" onClick={onSubscribe}>Subscribe now</button>
      </div>
    </div>
  );
}


function EmptyState({ isAdmin }) {
  return (
    <div className="container" style={{ textAlign: "center", padding: "5rem 1.5rem" }}>
      <p className="kicker">Nothing on the wire yet</p>
      <h2 style={{ fontSize: "2rem", margin: "0.8rem 0 1rem" }}>The presses are idle.</h2>
      <p style={{ color: "var(--ink-soft)", maxWidth: 460, margin: "0 auto 2rem", fontSize: "1.05rem" }}>
        {isAdmin
          ? "No stories have been pulled yet. Head to the Admin dashboard to pull the latest headlines from the wire and run the AI desk."
          : "Fresh headlines are pulled and analyzed by the editorial desk on a schedule. Check back shortly — new stories appear here automatically."}
      </p>
      {isAdmin && (
        <a className="btn" href="/admin">Go to Admin Dashboard</a>
      )}
    </div>
  );
}