import { useState, useEffect, useCallback } from "react";
import { keys as keysApi } from "../api/client";
import { useAuth } from "../api/auth-context.jsx";

export default function ApiKeys() {
  const { user } = useAuth();
  const [list, setList] = useState([]);
  const [tier, setTier] = useState("free");
  const [limit, setLimit] = useState(100);
  const [newKey, setNewKey] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const { data } = await keysApi.list();
      setList(data.keys || []);
      setTier(data.tier);
      setLimit(data.daily_limit);
    } catch (e) {
      setError(e?.response?.data?.detail || "Could not load keys.");
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const generate = async () => {
    setBusy(true); setError(""); setNewKey(null);
    try {
      const { data } = await keysApi.create("default");
      setNewKey(data.api_key);
      await load();
    } catch (e) {
      setError(e?.response?.data?.detail || "Could not create key.");
    } finally { setBusy(false); }
  };

  const revoke = async (id) => {
    try { await keysApi.revoke(id); await load(); }
    catch (e) { setError(e?.response?.data?.detail || "Revoke failed."); }
  };

  return (
    <div className="container" style={{ padding: "2rem 0 4rem", maxWidth: 880 }}>
      <div style={{ textAlign: "center", marginBottom: "2rem" }}>
        <p className="kicker" style={{ marginBottom: "0.5rem" }}>Developer Access</p>
        <h1 style={{ fontFamily: "var(--serif-display)", fontWeight: 900,
          fontSize: "clamp(1.8rem,4vw,2.8rem)", letterSpacing: "-0.02em" }}>
          Signal API
        </h1>
        <hr className="hairline-strong" style={{ width: 60, margin: "1rem auto" }} />
        <p style={{ fontFamily: "var(--serif-body)", fontStyle: "italic",
          color: "var(--ink-soft)" }}>
          Pull AI-analyzed news — sentiment, impact, risk & company insights — into your product.
        </p>
        <p className="mono" style={{ fontSize: "0.66rem", letterSpacing: "0.12em",
          textTransform: "uppercase", color: "var(--accent)", marginTop: "0.8rem" }}>
          10 free calls · Subscribe for analyzed-news endpoints & higher limits
        </p>
      </div>

      {error && (
        <div className="mono" style={{ color: "var(--accent)", fontSize: "0.8rem",
          textAlign: "center", marginBottom: "1rem" }}>{error}</div>
      )}

      {/* keys panel */}
      <section style={{ background: "var(--paper-raised)",
        border: "1px solid var(--rule-strong)", padding: "1.8rem", marginBottom: "1.6rem" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h2 style={{ fontSize: "1.2rem" }}>Your API keys</h2>
          <span className="mono" style={{ fontSize: "0.58rem", letterSpacing: "0.16em",
            textTransform: "uppercase", padding: "0.25em 0.7em",
            border: "1px solid var(--accent)", color: "var(--accent)" }}>
            {tier} · {limit}/day
          </span>
        </div>

        <button className="btn" onClick={generate} disabled={busy}
          style={{ marginTop: "1rem" }}>
          {busy ? <span className="spinner" /> : "Generate new key"}
        </button>

        {newKey && (
          <div style={{ marginTop: "1rem", padding: "1rem",
            background: "var(--paper)", border: "1px solid var(--accent)" }}>
            <p className="mono" style={{ fontSize: "0.62rem", letterSpacing: "0.14em",
              textTransform: "uppercase", color: "var(--ink-soft)", marginBottom: "0.4rem" }}>
              Copy this now — shown only once
            </p>
            <code className="mono" style={{ wordBreak: "break-all", color: "var(--accent)",
              fontSize: "0.85rem" }}>{newKey}</code>
          </div>
        )}

        <table style={{ width: "100%", borderCollapse: "collapse", marginTop: "1.4rem",
          fontSize: "0.85rem" }}>
          <thead>
            <tr style={{ borderBottom: "1px solid var(--rule-strong)" }}>
              {["Prefix", "Label", "Status", "Last used", ""].map((h) => (
                <th key={h} className="mono" style={{ textAlign: "left", padding: "0.5rem",
                  fontSize: "0.6rem", letterSpacing: "0.14em", textTransform: "uppercase",
                  color: "var(--ink-faint)" }}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {list.length === 0 && (
              <tr><td colSpan={5} className="mono" style={{ padding: "1rem",
                color: "var(--ink-faint)", fontSize: "0.78rem" }}>
                No keys yet. Generate one to start pulling data.
              </td></tr>
            )}
            {list.map((k) => (
              <tr key={k.id} style={{ borderBottom: "1px solid var(--rule)" }}>
                <td style={{ padding: "0.6rem 0.5rem" }}><code>{k.prefix}…</code></td>
                <td style={{ padding: "0.6rem 0.5rem" }}>{k.label}</td>
                <td style={{ padding: "0.6rem 0.5rem", color: k.active ? "var(--ink)" : "var(--ink-faint)" }}>
                  {k.active ? "active" : "revoked"}
                </td>
                <td style={{ padding: "0.6rem 0.5rem", color: "var(--ink-soft)" }}>
                  {k.last_used_at ? new Date(k.last_used_at).toLocaleDateString() : "—"}
                </td>
                <td style={{ padding: "0.6rem 0.5rem", textAlign: "right" }}>
                  {k.active && (
                    <button className="mono" onClick={() => revoke(k.id)}
                      style={{ fontSize: "0.62rem", letterSpacing: "0.12em",
                        textTransform: "uppercase", background: "none", border: "none",
                        color: "var(--accent)", cursor: "pointer" }}>
                      Revoke
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <Explorer />
      <Docs />
    </div>
  );
}

function Explorer() {
  const [apiKey, setApiKey] = useState("");
  const [category, setCategory] = useState("");
  const [q, setQ] = useState("");
  const [result, setResult] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const run = async () => {
    setErr(""); setResult(null); setBusy(true);
    try {
      const params = new URLSearchParams({ apikey: apiKey, limit: 10 });
      if (category) params.set("category", category);
      if (q) params.set("q", q);
      const res = await fetch(`/v1/articles?${params}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Request failed");
      setResult(data);
    } catch (e) { setErr(e.message); }
    finally { setBusy(false); }
  };

  const cats = ["technology", "business", "world", "sports", "politics",
    "entertainment", "health", "science", "environment", "food"];

  return (
    <section style={{ background: "var(--paper-raised)",
      border: "1px solid var(--rule-strong)", padding: "1.8rem", marginBottom: "1.6rem" }}>
      <h2 style={{ fontSize: "1.2rem", marginBottom: "0.3rem" }}>Try it live</h2>
      <p style={{ color: "var(--ink-soft)", fontSize: "0.85rem", marginBottom: "1rem" }}>
        Paste a key and pull real data — the same call your customers make.
      </p>
      <input className="input" placeholder="Your API key (sk_live_…)" value={apiKey}
        onChange={(e) => setApiKey(e.target.value)}
        style={{ width: "100%", padding: "0.6rem", marginBottom: "0.6rem",
          background: "var(--paper)", border: "1px solid var(--rule-strong)",
          color: "var(--ink)", fontFamily: "var(--mono)", fontSize: "0.82rem" }} />
      <div style={{ display: "flex", gap: "0.6rem", flexWrap: "wrap" }}>
        <select value={category} onChange={(e) => setCategory(e.target.value)}
          style={{ flex: 1, minWidth: 140, padding: "0.6rem", background: "var(--paper)",
            border: "1px solid var(--rule-strong)", color: "var(--ink)" }}>
          <option value="">any category</option>
          {cats.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <input placeholder="search title…" value={q} onChange={(e) => setQ(e.target.value)}
          style={{ flex: 1, minWidth: 140, padding: "0.6rem", background: "var(--paper)",
            border: "1px solid var(--rule-strong)", color: "var(--ink)" }} />
        <button className="btn" onClick={run} disabled={busy || !apiKey}>
          {busy ? <span className="spinner" /> : "Fetch"}
        </button>
      </div>
      {err && <p className="mono" style={{ color: "var(--accent)", fontSize: "0.78rem",
        marginTop: "0.6rem" }}>{err}</p>}
      {result && (
        <div style={{ marginTop: "1rem" }}>
          <p className="mono" style={{ fontSize: "0.66rem", letterSpacing: "0.12em",
            textTransform: "uppercase", color: "var(--ink-faint)" }}>
            {result.count} results · {result.calls_today}/{result.limit} calls today
          </p>
          <ul style={{ listStyle: "none", padding: 0, marginTop: "0.5rem" }}>
            {result.articles.map((a, i) => (
              <li key={i} style={{ padding: "0.5rem 0", borderBottom: "1px solid var(--rule)",
                fontSize: "0.88rem" }}>
                <a href={a.url} target="_blank" rel="noreferrer"
                  style={{ color: "var(--ink)" }}>{a.title}</a>
                <span className="mono" style={{ fontSize: "0.6rem", marginLeft: "0.6rem",
                  color: "var(--accent)", textTransform: "uppercase" }}>{a.category}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function Docs() {
  return (
    <section style={{ background: "var(--paper-raised)",
      border: "1px solid var(--rule-strong)", padding: "1.8rem" }}>
      <h2 style={{ fontSize: "1.2rem", marginBottom: "0.6rem" }}>API reference</h2>
      <p style={{ color: "var(--ink-soft)", fontSize: "0.85rem", marginBottom: "0.8rem" }}>
        Send your key as <code>?apikey=</code> or the <code>X-API-Key</code> header.
      </p>
      <pre className="mono" style={{ background: "var(--paper)",
        border: "1px solid var(--rule)", padding: "1rem", fontSize: "0.78rem",
        overflowX: "auto", whiteSpace: "pre-wrap" }}>
{`curl "https://your-domain.com/v1/articles?category=technology&limit=20" \\
  -H "X-API-Key: sk_live_your_key_here"`}
      </pre>
      <p style={{ color: "var(--ink-soft)", fontSize: "0.8rem", marginTop: "0.8rem" }}>
        Params: category, source, q (title search), limit (max 200), offset.
      </p>
    </section>
  );
}
