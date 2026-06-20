import { useState, useEffect, useCallback } from "react";
import { Navigate } from "react-router-dom";
import { admin as adminApi, content } from "../api/client";
import { useAuth } from "../api/auth-context.jsx";

const PLAN_OPTIONS = ["free", "pro", "max"];

export default function Admin() {
  const { user, loading: authLoading } = useAuth();

  const [overview, setOverview] = useState(null);
  const [users, setUsers] = useState([]);
  const [userQuery, setUserQuery] = useState("");
  const [meta, setMeta] = useState(null);

  const [working, setWorking] = useState("");      // which long action is running
  const [toast, setToast] = useState("");
  const [toastKind, setToastKind] = useState("ok"); // ok | err
  const [cfg, setCfg] = useState({});               // runtime config panel values
  const [delFilters, setDelFilters] = useState({
    source: "", category: "", region: "", unanalyzed_only: false,
  });

  const flash = (msg, kind = "ok") => { setToast(msg); setToastKind(kind); };

  const loadOverview = useCallback(async () => {
    try {
      const [{ data: ov }, { data: mt }] = await Promise.all([
        adminApi.overview(),
        content.meta().catch(() => ({ data: null })),
      ]);
      setOverview(ov);
      setMeta(mt);
    } catch (e) {
      flash(e?.response?.data?.detail || "Could not load overview.", "err");
    }
  }, []);

  const loadUsers = useCallback(async () => {
    try {
      const { data } = await adminApi.users(userQuery);
      setUsers(data.users || []);
    } catch (e) {
      flash(e?.response?.data?.detail || "Could not load users.", "err");
    }
  }, [userQuery]);

  const loadConfig = useCallback(async () => {
    try { const { data } = await adminApi.config(); setCfg(data.config || {}); }
    catch { /* config panel is optional */ }
  }, []);

  useEffect(() => {
    if (user?.is_admin) { loadOverview(); loadUsers(); loadConfig(); }
  }, [user, loadOverview, loadUsers, loadConfig]);

  if (authLoading) return null;
  if (!user?.is_admin) return <Navigate to="/" replace />;

  // ── long-running actions ────────────────────────────────────────────────
  const pullNews = async () => {
    setWorking("pull"); flash("");
    try {
      const { data } = await adminApi.pullNews({});
      flash(`Pulled ${data.pulled ?? 0} new article(s) · ` +
            `${data.fetched ?? 0} fetched · ${data.duplicates ?? 0} duplicates skipped`);
      await loadOverview();
    } catch (e) {
      flash(e?.response?.data?.detail || "Pull failed.", "err");
    } finally { setWorking(""); }
  };

  const runAnalysis = async () => {
    setWorking("analyze"); flash("");
    try {
      const { data } = await adminApi.runAnalysis();
      flash(`Analyzed ${data.analyzed} article(s) · ${data.total_tokens} tokens · ` +
            `${data.failures} failure(s)`);
      await loadOverview();
    } catch (e) {
      flash(e?.response?.data?.detail || "Analysis failed.", "err");
    } finally { setWorking(""); }
  };

  const analyzeBatch = async () => {
    setWorking("analyzeBatch"); flash("");
    try {
      const { data } = await adminApi.analyzeUnanalyzed(500);
      flash(`Analyzed ${data.analyzed} un-analyzed article(s) · ${data.total_tokens} tokens`);
      await loadOverview();
    } catch (e) {
      flash(e?.response?.data?.detail || "Batch analysis failed.", "err");
    } finally { setWorking(""); }
  };

  const resetAll = async () => {
    if (!window.confirm("Delete ALL articles? This cannot be undone.")) return;
    setWorking("reset"); flash("");
    try {
      await adminApi.reset();
      flash("All articles deleted.");
      await loadOverview();
    } catch (e) {
      flash(e?.response?.data?.detail || "Reset failed.", "err");
    } finally { setWorking(""); }
  };

  const deleteBy = async () => {
    const filters = {
      source: delFilters.source.trim() || null,
      category: delFilters.category.trim() || null,
      region: delFilters.region.trim() || null,
      unanalyzed_only: delFilters.unanalyzed_only,
    };
    if (!filters.source && !filters.category && !filters.region && !filters.unanalyzed_only) {
      flash("Set at least one filter before deleting.", "err");
      return;
    }
    if (!window.confirm("Delete articles matching these filters?")) return;
    setWorking("deleteBy"); flash("");
    try {
      const { data } = await adminApi.deleteBy(filters);
      flash(`Deleted ${data.deleted ?? "matching"} article(s) · ${data.articles_remaining} remain`);
      await loadOverview();
    } catch (e) {
      flash(e?.response?.data?.detail || "Targeted delete failed.", "err");
    } finally { setWorking(""); }
  };

  // ── user management ─────────────────────────────────────────────────────
  const changePlan = async (email, plan) => {
    try { await adminApi.setPlan(email, plan); await loadUsers(); flash(`${email} → ${plan}`); }
    catch (e) { flash(e?.response?.data?.detail || "Plan change failed.", "err"); }
  };
  const toggleAdmin = async (email, value) => {
    try { await adminApi.setAdmin(email, value); await loadUsers(); flash(`${email} admin = ${value}`); }
    catch (e) { flash(e?.response?.data?.detail || "Admin toggle failed.", "err"); }
  };
  const toggleActive = async (email, value) => {
    try { await adminApi.setActive(email, value); await loadUsers(); flash(`${email} active = ${value}`); }
    catch (e) { flash(e?.response?.data?.detail || "Active toggle failed.", "err"); }
  };

  // ── extended admin powers ───────────────────────────────────────────────
  const reanalyzeAll = async () => {
    if (!window.confirm("Re-analyze the most recent 500 articles (overwrites existing analysis)?")) return;
    setWorking("reanalyzeAll"); flash("");
    try {
      const { data } = await adminApi.reanalyzeAll(500);
      flash(`Re-analyzed ${data.reanalyzed} of ${data.scanned} · ${data.total_tokens} tokens · ${data.failures} failure(s)`);
      await loadOverview();
    } catch (e) {
      flash(e?.response?.data?.detail || "Bulk re-analysis failed.", "err");
    } finally { setWorking(""); }
  };

  const saveConfig = async () => {
    setWorking("config"); flash("");
    try {
      const patch = {
        ANALYZE_LIMIT: cfg.ANALYZE_LIMIT != null ? Number(cfg.ANALYZE_LIMIT) : undefined,
        ANALYZE_CATEGORY: cfg.ANALYZE_CATEGORY || undefined,
        CACHE_MAX_AGE_HOURS: cfg.CACHE_MAX_AGE_HOURS != null ? Number(cfg.CACHE_MAX_AGE_HOURS) : undefined,
        GROQ_MODEL: cfg.GROQ_MODEL || undefined,
      };
      const { data } = await adminApi.setConfig(patch);
      flash(`Config updated: ${Object.keys(data.applied || {}).join(", ") || "no changes"}`);
    } catch (e) {
      flash(e?.response?.data?.detail || "Config update failed.", "err");
    } finally { setWorking(""); }
  };

  const busy = !!working;

  return (
    <div className="container" style={{ padding: "2rem 0 4rem", maxWidth: 1080 }}>
      {/* header */}
      <div style={{ textAlign: "center", marginBottom: "1.6rem" }}>
        <p className="kicker" style={{ marginBottom: "0.5rem" }}>Control Room</p>
        <h1 style={{ fontFamily: "var(--serif-display)", fontWeight: 900,
          fontSize: "clamp(1.8rem,4vw,2.8rem)", letterSpacing: "-0.02em" }}>
          Admin Dashboard
        </h1>
        <hr className="hairline-strong" style={{ width: 60, margin: "1rem auto" }} />
        <p className="mono" style={{ fontSize: "0.66rem", letterSpacing: "0.12em",
          textTransform: "uppercase", color: "var(--accent)" }}>
          {user.email}
        </p>
      </div>

      {toast && (
        <p className="mono" style={{
          textAlign: "center", fontSize: "0.72rem", letterSpacing: "0.04em",
          marginBottom: "1.2rem",
          color: toastKind === "err" ? "var(--negative)" : "var(--positive)",
        }}>{toast}</p>
      )}

      {/* ── system stats ─────────────────────────────────────────────── */}
      <Section title="System Overview">
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(150px,1fr))", gap: "1rem" }}>
          <Stat label="Articles" value={overview?.total_articles ?? "—"} />
          <Stat label="Analyzed" value={overview ? `${overview.analyzed} (${overview.analyzed_pct}%)` : "—"} />
          <Stat label="Un-analyzed" value={overview?.unanalyzed ?? "—"} />
          <Stat label="Users" value={overview?.total_users ?? "—"} />
          <Stat label="Admins" value={overview?.admins ?? "—"} />
          <Stat label="API tokens used" value={overview?.total_tokens ?? "—"} />
        </div>
        <div className="mono" style={{ fontSize: "0.66rem", color: "var(--ink-faint)", marginTop: "1rem", display: "flex", gap: "1.4rem", flexWrap: "wrap" }}>
          <span>Last pull: {fmt(overview?.last_pull)}</span>
          <span>Last analysis: {fmt(overview?.last_analysis)}</span>
          <span>Model: {meta?.model || overview?.analysis_model || "unknown"}</span>
        </div>
      </Section>

      {/* ── pipeline controls ─────────────────────────────────────────── */}
      <Section title="Pipeline Controls">
        <div style={{ display: "flex", gap: "0.7rem", flexWrap: "wrap" }}>
          <button className="btn" onClick={pullNews} disabled={busy}>
            {working === "pull" ? <span className="spinner" /> : "Pull News"}
          </button>
          <button className="btn" onClick={runAnalysis} disabled={busy}>
            {working === "analyze" ? <span className="spinner" /> : "Run Analysis (latest 5)"}
          </button>
          <button className="btn-ghost btn" onClick={analyzeBatch} disabled={busy}>
            {working === "analyzeBatch" ? <span className="spinner" /> : "Analyze Un-analyzed (500)"}
          </button>
          <button className="btn-ghost btn" onClick={reanalyzeAll} disabled={busy}>
            {working === "reanalyzeAll" ? <span className="spinner" /> : "Re-analyze Latest (500)"}
          </button>
        </div>
        <p className="mono" style={{ fontSize: "0.64rem", color: "var(--ink-faint)", marginTop: "0.8rem" }}>
          Pull News runs the full Signal pipeline (RSS + Google News + GDELT + open-source APIs).
          Run Analysis scores the 5 latest un-analyzed stories across all categories; Analyze
          Un-analyzed clears the backlog; Re-analyze Latest refreshes existing results. These can
          take a few minutes.
        </p>
      </Section>

      {/* ── configuration ─────────────────────────────────────────────── */}
      <Section title="Configuration">
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(160px,1fr))", gap: "0.7rem", alignItems: "end" }}>
          <Field label="Analyze limit" value={cfg.ANALYZE_LIMIT ?? ""}
            onChange={(v) => setCfg((c) => ({ ...c, ANALYZE_LIMIT: v }))} placeholder="5" />
          <Field label="Default category" value={cfg.ANALYZE_CATEGORY ?? ""}
            onChange={(v) => setCfg((c) => ({ ...c, ANALYZE_CATEGORY: v }))} placeholder="technology" />
          <Field label="Cache max age (h)" value={cfg.CACHE_MAX_AGE_HOURS ?? ""}
            onChange={(v) => setCfg((c) => ({ ...c, CACHE_MAX_AGE_HOURS: v }))} placeholder="6" />
          <Field label="Groq model" value={cfg.GROQ_MODEL ?? ""}
            onChange={(v) => setCfg((c) => ({ ...c, GROQ_MODEL: v }))} placeholder="llama-3.3-70b-versatile" />
        </div>
        <div style={{ display: "flex", gap: "0.7rem", marginTop: "1rem" }}>
          <button className="btn" onClick={saveConfig} disabled={busy}>
            {working === "config" ? <span className="spinner" /> : "Save Config"}
          </button>
        </div>
        <p className="mono" style={{ fontSize: "0.62rem", color: "var(--ink-faint)", marginTop: "0.7rem" }}>
          Live, in-process tuning for this session. Persist permanent changes in backend/.env.
        </p>
      </Section>

      {/* ── content breakdown ─────────────────────────────────────────── */}
      <Section title="Content Breakdown">
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "1.4rem" }}>
          <MiniTable title="By Category" rows={(overview?.by_category || []).slice(0, 12)}
            cols={["category", "count"]} />
          <MiniTable title="By Region" rows={(overview?.by_region || [])}
            cols={["region", "count"]} />
        </div>
        <div style={{ marginTop: "1.4rem" }}>
          <MiniTable title="Top Sources" rows={(overview?.top_sources || []).slice(0, 12)}
            cols={["source", "count"]} />
        </div>
      </Section>

      {/* ── data cleanup ──────────────────────────────────────────────── */}
      <Section title="Data Cleanup">
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(160px,1fr))", gap: "0.7rem", alignItems: "end" }}>
          <Field label="Source" value={delFilters.source}
            onChange={(v) => setDelFilters((f) => ({ ...f, source: v }))} placeholder="e.g. arXiv" />
          <Field label="Category" value={delFilters.category}
            onChange={(v) => setDelFilters((f) => ({ ...f, category: v }))} placeholder="e.g. science" />
          <Field label="Region" value={delFilters.region}
            onChange={(v) => setDelFilters((f) => ({ ...f, region: v }))} placeholder="e.g. Unknown" />
          <label className="mono" style={{ fontSize: "0.66rem", display: "flex", alignItems: "center", gap: "0.4rem", paddingBottom: "0.5rem" }}>
            <input type="checkbox" checked={delFilters.unanalyzed_only}
              onChange={(e) => setDelFilters((f) => ({ ...f, unanalyzed_only: e.target.checked }))} />
            Un-analyzed only
          </label>
        </div>
        <div style={{ display: "flex", gap: "0.7rem", marginTop: "1rem", flexWrap: "wrap" }}>
          <button className="btn-ghost btn" onClick={deleteBy} disabled={busy}>
            {working === "deleteBy" ? <span className="spinner" /> : "Delete Matching"}
          </button>
          <button className="btn-ghost btn" onClick={resetAll} disabled={busy}
            style={{ borderColor: "var(--negative)", color: "var(--negative)" }}>
            {working === "reset" ? <span className="spinner" /> : "Delete ALL Articles"}
          </button>
        </div>
      </Section>

      {/* ── user management ───────────────────────────────────────────── */}
      <Section title="User Management">
        <div style={{ display: "flex", gap: "0.6rem", marginBottom: "1rem" }}>
          <input className="mono" value={userQuery}
            onChange={(e) => setUserQuery(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && loadUsers()}
            placeholder="Search email…"
            style={inputStyle} />
          <button className="btn-ghost btn" onClick={loadUsers}>Search</button>
        </div>
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem" }}>
            <thead>
              <tr style={{ borderBottom: "2px solid var(--ink)", textAlign: "left" }}>
                <Th>Email</Th><Th>Plan</Th><Th>Admin</Th><Th>Active</Th><Th>Last login</Th>
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id} style={{ borderBottom: "1px solid var(--rule)" }}>
                  <td style={td}>{u.email}</td>
                  <td style={td}>
                    <select value={u.plan} onChange={(e) => changePlan(u.email, e.target.value)}
                      className="mono" style={{ ...inputStyle, padding: "0.25rem 0.4rem" }}>
                      {PLAN_OPTIONS.map((p) => <option key={p} value={p}>{p}</option>)}
                    </select>
                  </td>
                  <td style={td}>
                    <Toggle on={u.is_admin} onClick={() => toggleAdmin(u.email, !u.is_admin)} />
                  </td>
                  <td style={td}>
                    <Toggle on={u.is_active} onClick={() => toggleActive(u.email, !u.is_active)} label={u.is_active ? "active" : "off"} />
                  </td>
                  <td style={{ ...td, color: "var(--ink-faint)", fontFamily: "var(--mono)", fontSize: "0.66rem" }}>
                    {fmt(u.last_login_at)}
                  </td>
                </tr>
              ))}
              {users.length === 0 && (
                <tr><td style={{ ...td, color: "var(--ink-faint)" }} colSpan={5}>No users found.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </Section>
    </div>
  );
}

// ── small presentational helpers ────────────────────────────────────────────
function Section({ title, children }) {
  return (
    <section style={{ marginBottom: "2rem", border: "1px solid var(--rule-strong)", padding: "1.4rem", background: "var(--paper-raised)" }}>
      <h2 className="mono" style={{ fontSize: "0.72rem", letterSpacing: "0.16em", textTransform: "uppercase", color: "var(--accent)", marginBottom: "1rem" }}>
        {title}
      </h2>
      {children}
    </section>
  );
}

function Stat({ label, value }) {
  return (
    <div style={{ border: "1px solid var(--rule)", padding: "0.9rem" }}>
      <div className="mono" style={{ fontSize: "0.6rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--ink-faint)" }}>{label}</div>
      <div style={{ fontFamily: "var(--serif-display)", fontWeight: 900, fontSize: "1.5rem", marginTop: "0.3rem" }}>{value}</div>
    </div>
  );
}

function MiniTable({ title, rows, cols }) {
  return (
    <div>
      <div className="mono" style={{ fontSize: "0.62rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--ink-faint)", marginBottom: "0.5rem" }}>{title}</div>
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.74rem" }}>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} style={{ borderBottom: "1px solid var(--rule)" }}>
              <td style={{ padding: "0.3rem 0.2rem" }}>{r[cols[0]]}</td>
              <td style={{ padding: "0.3rem 0.2rem", textAlign: "right", fontFamily: "var(--mono)", color: "var(--ink-soft)" }}>{r[cols[1]]}</td>
            </tr>
          ))}
          {rows.length === 0 && <tr><td style={{ padding: "0.3rem", color: "var(--ink-faint)" }}>—</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

function Field({ label, value, onChange, placeholder }) {
  return (
    <label style={{ display: "block" }}>
      <span className="mono" style={{ fontSize: "0.6rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--ink-faint)", display: "block", marginBottom: "0.3rem" }}>{label}</span>
      <input className="mono" value={value} placeholder={placeholder}
        onChange={(e) => onChange(e.target.value)} style={inputStyle} />
    </label>
  );
}

function Toggle({ on, onClick, label }) {
  return (
    <button onClick={onClick} className="mono"
      style={{
        fontSize: "0.6rem", letterSpacing: "0.1em", textTransform: "uppercase",
        padding: "0.2em 0.6em", cursor: "pointer",
        border: `1px solid ${on ? "var(--accent)" : "var(--rule-strong)"}`,
        background: on ? "var(--accent)" : "var(--paper)",
        color: on ? "var(--paper)" : "var(--ink-soft)",
      }}>
      {label || (on ? "yes" : "no")}
    </button>
  );
}

function Th({ children }) {
  return <th className="mono" style={{ padding: "0.5rem 0.4rem", fontSize: "0.6rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--ink-faint)" }}>{children}</th>;
}

const td = { padding: "0.55rem 0.4rem", verticalAlign: "middle" };
const inputStyle = {
  width: "100%", fontSize: "0.74rem", padding: "0.4rem 0.5rem",
  border: "1px solid var(--rule-strong)", background: "var(--paper)",
  color: "var(--ink)", fontFamily: "var(--mono)",
};

function fmt(iso) {
  if (!iso) return "never";
  try {
    return new Date(iso).toLocaleString("en-US", {
      month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
    });
  } catch { return iso; }
}
