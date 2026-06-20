import { useEffect, useState, useCallback } from "react";
import {
  ResponsiveContainer, BarChart, Bar, PieChart, Pie, Cell,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend,
} from "recharts";
import { analytics, personalization } from "../api/client";
import { useAuth } from "../api/auth-context.jsx";

// Editorial palette (concrete hex; CSS vars don't fill SVG reliably).
const C = {
  ink: "#181512", inkSoft: "#423c34", inkFaint: "#6f665a",
  paper: "#f7f4ee", rule: "#d9d2c5", accent: "#a8331c",
  green: "#2a6147", blue: "#2f5d8a", amber: "#b07c1d", purple: "#6a4a7a",
};
const PIE = [C.accent, C.green, C.blue, C.amber, C.purple, C.inkFaint, C.inkSoft];
const FONT = "'IBM Plex Mono', ui-monospace, monospace";

const TABS = [
  { k: "region", label: "By Region" },
  { k: "category", label: "By Category" },
  { k: "company", label: "Per Company" },
];

export default function Analytics() {
  const { user } = useAuth();
  const [tab, setTab] = useState("region");
  // Bumping this key forces all child views to refetch. We bump it on window
  // focus (so returning to this tab after a Pull shows fresh data) and via the
  // manual Refresh button.
  const [refreshKey, setRefreshKey] = useState(0);
  const [updatedAt, setUpdatedAt] = useState(() => new Date());

  const refresh = () => { setRefreshKey((k) => k + 1); setUpdatedAt(new Date()); };

  useEffect(() => {
    const onFocus = () => refresh();
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, []);

  return (
    <main className="container" style={{ padding: "1.6rem 0 4rem" }}>
      <div style={{ textAlign: "center", marginBottom: "1rem" }}>
        <p className="kicker">Intelligence</p>
        <h2 style={{ fontSize: "1.9rem", marginTop: "0.2rem" }}>Analytics</h2>
        <p style={{ color: "var(--ink-soft)", fontSize: "0.95rem", marginTop: "0.3rem" }}>
          News distribution by region & category, and a deep dive per company.
        </p>
        <div style={{ display: "flex", gap: "0.8rem", justifyContent: "center",
          alignItems: "center", marginTop: "0.6rem" }}>
          <span className="mono" style={{ fontSize: "0.6rem", letterSpacing: "0.1em",
            textTransform: "uppercase", color: "var(--ink-faint)" }}>
            Updated {updatedAt.toLocaleTimeString()}
          </span>
          <button className="mono" onClick={refresh}
            style={{ fontSize: "0.6rem", letterSpacing: "0.12em", textTransform: "uppercase",
              padding: "0.3em 0.8em", cursor: "pointer", border: "1px solid var(--rule-strong)",
              background: "var(--paper)", color: "var(--ink-soft)" }}>
            Refresh
          </button>
        </div>
      </div>

      <div style={{ display: "flex", gap: "1.2rem", justifyContent: "center",
        padding: "0.4rem 0 0.2rem", flexWrap: "wrap" }}>
        {TABS.map((t) => (
          <button key={t.k} onClick={() => setTab(t.k)} className="mono"
            aria-pressed={tab === t.k}
            style={{ fontSize: "0.72rem", letterSpacing: "0.14em", textTransform: "uppercase",
              padding: "0.3em 0", cursor: "pointer", background: "none", border: "none",
              color: tab === t.k ? "var(--accent)" : "var(--ink)",
              borderBottom: tab === t.k ? "2px solid var(--accent)" : "2px solid transparent" }}>
            {t.label}
          </button>
        ))}
      </div>
      <hr className="hairline-strong" style={{ margin: "0.6rem 0 1.6rem" }} />

      {tab === "region" && <RegionView refreshKey={refreshKey} />}
      {tab === "category" && <CategoryView refreshKey={refreshKey} />}
      {tab === "company" && <CompanyView user={user} refreshKey={refreshKey} />}
    </main>
  );
}

function Panel({ title, children }) {
  return (
    <section style={{ background: "var(--paper-raised)", border: "1px solid var(--rule-strong)",
      padding: "1.4rem", marginBottom: "1.4rem" }}>
      <h3 style={{ fontSize: "1.1rem", marginBottom: "1rem" }}>{title}</h3>
      {children}
    </section>
  );
}

function Loading() {
  return <div style={{ textAlign: "center", padding: "3rem" }}><span className="spinner" /></div>;
}

// ── 1) REGION ────────────────────────────────────────────────────────────────
function RegionView({ refreshKey }) {
  const [data, setData] = useState(null);
  useEffect(() => { analytics.historic("all").then((r) => setData(r.data)); }, [refreshKey]);
  if (!data) return <Loading />;
  const region = data.region_split || [];
  const rbc = data.region_by_category || [];
  return (
    <>
      <Panel title="News by Region">
        <ResponsiveContainer width="100%" height={300}>
          <PieChart>
            <Pie data={region} dataKey="count" nameKey="region" cx="50%" cy="50%"
              outerRadius={110} label={(e) => `${e.region}: ${e.count}`}>
              {region.map((_, i) => <Cell key={i} fill={PIE[i % PIE.length]} />)}
            </Pie>
            <Tooltip /><Legend wrapperStyle={{ fontFamily: FONT, fontSize: 11 }} />
          </PieChart>
        </ResponsiveContainer>
      </Panel>
      <Panel title="Region split by category">
        <ResponsiveContainer width="100%" height={360}>
          <BarChart data={rbc} margin={{ top: 8, right: 12, left: -10, bottom: 40 }}>
            <CartesianGrid strokeDasharray="3 3" stroke={C.rule} />
            <XAxis dataKey="category" angle={-35} textAnchor="end" height={60}
              tick={{ fontFamily: FONT, fontSize: 10, fill: C.inkSoft }} />
            <YAxis tick={{ fontFamily: FONT, fontSize: 10, fill: C.inkSoft }} />
            <Tooltip /><Legend wrapperStyle={{ fontFamily: FONT, fontSize: 11 }} />
            <Bar dataKey="Indian" stackId="a" fill={C.accent} />
            <Bar dataKey="International" stackId="a" fill={C.green} />
            <Bar dataKey="Unknown" stackId="a" fill={C.inkFaint} />
          </BarChart>
        </ResponsiveContainer>
      </Panel>
    </>
  );
}

// ── 2) CATEGORY ───────────────────────────────────────────────────────────────
function CategoryView({ refreshKey }) {
  const [data, setData] = useState(null);
  useEffect(() => { analytics.category().then((r) => setData(r.data)); }, [refreshKey]);
  if (!data) return <Loading />;
  const cats = data.category_split || [];
  return (
    <Panel title={`News by Category (${data.total} analyzed)`}>
      <ResponsiveContainer width="100%" height={380}>
        <BarChart data={cats} margin={{ top: 8, right: 12, left: -10, bottom: 50 }}>
          <CartesianGrid strokeDasharray="3 3" stroke={C.rule} />
          <XAxis dataKey="category" angle={-35} textAnchor="end" height={70}
            tick={{ fontFamily: FONT, fontSize: 10, fill: C.inkSoft }} />
          <YAxis tick={{ fontFamily: FONT, fontSize: 10, fill: C.inkSoft }} />
          <Tooltip />
          <Bar dataKey="count" fill={C.accent}>
            {cats.map((_, i) => <Cell key={i} fill={PIE[i % PIE.length]} />)}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </Panel>
  );
}

// ── 3) PER COMPANY ────────────────────────────────────────────────────────────
function CompanyView({ user, refreshKey }) {
  const [companies, setCompanies] = useState([]);
  const [allowed, setAllowed] = useState(false);
  const [selected, setSelected] = useState("");
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    personalization.getCompanies().then((r) => {
      setCompanies(r.data.companies || []);
      setAllowed(r.data.allowed);
      if ((r.data.companies || []).length) setSelected(r.data.companies[0]);
    });
  }, []);

  useEffect(() => {
    if (!selected) { setData(null); return; }
    setLoading(true);
    analytics.company(selected).then((r) => setData(r.data)).finally(() => setLoading(false));
  }, [selected, refreshKey]);

  return (
    <>
      {/* subscription note */}
      {!allowed && (
        <div style={{ background: "var(--paper-raised)", border: "1px solid var(--accent)",
          padding: "1rem 1.2rem", marginBottom: "1.4rem" }}>
          <p className="mono" style={{ fontSize: "0.66rem", letterSpacing: "0.1em",
            textTransform: "uppercase", color: "var(--accent)", marginBottom: "0.3rem" }}>
            Subscription feature
          </p>
          <p style={{ fontSize: "0.9rem", color: "var(--ink-soft)" }}>
            Personalize the companies you follow with a Pro or Max plan. Upgrade to build
            your own per-company intelligence dashboard.
          </p>
        </div>
      )}

      <Panel title="Choose a company">
        {companies.length === 0 ? (
          <p className="mono" style={{ fontSize: "0.82rem", color: "var(--ink-faint)" }}>
            {allowed
              ? "No companies followed yet. Add them on the Companies settings."
              : "Upgrade to follow companies and unlock this dashboard."}
          </p>
        ) : (
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            {companies.map((c) => (
              <button key={c} onClick={() => setSelected(c)} className="mono"
                style={{ fontSize: "0.7rem", padding: "0.4em 0.9em", cursor: "pointer",
                  border: "1px solid var(--rule-strong)",
                  background: selected === c ? "var(--ink)" : "var(--paper)",
                  color: selected === c ? "var(--paper)" : "var(--ink)" }}>
                {c}
              </button>
            ))}
          </div>
        )}
      </Panel>

      {loading && <Loading />}
      {data && !loading && (
        <>
          <Panel title={`${selected} — KPIs`}>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(120px,1fr))",
              gap: "0.8rem" }}>
              {[
                ["Stories", data.total],
                ["Avg sentiment", data.kpis?.avg_sentiment ?? "—"],
                ["% Positive", (data.kpis?.pct_positive ?? 0) + "%"],
                ["High impact", data.kpis?.high_impact ?? 0],
                ["Bullish", data.kpis?.bullish ?? 0],
                ["Bearish", data.kpis?.bearish ?? 0],
              ].map(([k, v]) => (
                <div key={k} style={{ border: "1px solid var(--rule)", padding: "0.8rem",
                  textAlign: "center" }}>
                  <div style={{ fontSize: "1.4rem", fontWeight: 700 }}>{v}</div>
                  <div className="mono" style={{ fontSize: "0.58rem", letterSpacing: "0.1em",
                    textTransform: "uppercase", color: "var(--ink-faint)" }}>{k}</div>
                </div>
              ))}
            </div>
          </Panel>

          <Panel title="Sentiment & impact distribution">
            <ResponsiveContainer width="100%" height={260}>
              <BarChart data={data.impact_breakdown || []}
                margin={{ top: 8, right: 12, left: -10, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke={C.rule} />
                <XAxis dataKey="impact" tick={{ fontFamily: FONT, fontSize: 10, fill: C.inkSoft }} />
                <YAxis tick={{ fontFamily: FONT, fontSize: 10, fill: C.inkSoft }} />
                <Tooltip /><Bar dataKey="count" fill={C.blue} />
              </BarChart>
            </ResponsiveContainer>
          </Panel>

          <Panel title="Recent headlines">
            <ul style={{ listStyle: "none", padding: 0 }}>
              {(data.recent || []).map((a, i) => (
                <li key={i} style={{ padding: "0.5rem 0", borderBottom: "1px solid var(--rule)",
                  fontSize: "0.88rem" }}>
                  <a href={a.url} target="_blank" rel="noreferrer" style={{ color: "var(--ink)" }}>
                    {a.title}
                  </a>
                  <span className="mono" style={{ fontSize: "0.6rem", marginLeft: "0.6rem",
                    color: "var(--ink-faint)" }}>
                    {a.sentiment || "—"} · {a.impact || "—"}
                  </span>
                </li>
              ))}
            </ul>
          </Panel>
        </>
      )}
    </>
  );
}
