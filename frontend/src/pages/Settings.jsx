import { useState, useEffect, useCallback } from "react";
import { personalization, content } from "../api/client";
import { useAuth } from "../api/auth-context.jsx";

export default function Settings() {
  const { user } = useAuth();
  const allowed = user?.plan && user.plan !== "free";

  const [companies, setCompanies] = useState([]);
  const [allCompanies, setAllCompanies] = useState([]);
  const [input, setInput] = useState("");
  const [digest, setDigest] = useState({ enabled: false, channel: "email", whatsapp_number: "" });
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const load = useCallback(async () => {
    try {
      const [c, d, co] = await Promise.all([
        personalization.getCompanies(),
        personalization.getDigest(),
        content.companies().catch(() => ({ data: { companies: [] } })),
      ]);
      setCompanies(c.data.companies || []);
      setDigest({ enabled: d.data.enabled, channel: d.data.channel || "email",
        whatsapp_number: d.data.whatsapp_number || "" });
      setAllCompanies((co.data.companies || []).slice(0, 200));
    } catch { /* ignore */ }
  }, []);
  useEffect(() => { load(); }, [load]);

  const flash = (m) => { setMsg(m); setTimeout(() => setMsg(""), 2500); };

  const addCompany = (name) => {
    const n = (name || input).trim();
    if (n && !companies.includes(n)) setCompanies([...companies, n]);
    setInput("");
  };
  const removeCompany = (n) => setCompanies(companies.filter((c) => c !== n));

  const saveCompanies = async () => {
    setErr("");
    try { await personalization.setCompanies(companies); flash("Companies saved."); }
    catch (e) { setErr(e?.response?.data?.detail || "Could not save."); }
  };

  const saveDigest = async () => {
    setErr("");
    try { await personalization.setDigest(digest); flash("Digest preferences saved."); }
    catch (e) { setErr(e?.response?.data?.detail || "Could not save."); }
  };

  const sendNow = async () => {
    setErr("");
    try { const r = await personalization.sendDigestNow();
      flash(`Digest ${r.data.status} (${r.data.articles} stories).`); }
    catch (e) { setErr(e?.response?.data?.detail || "Could not send."); }
  };

  return (
    <div className="container" style={{ padding: "2rem 0 4rem", maxWidth: 760 }}>
      <div style={{ textAlign: "center", marginBottom: "1.6rem" }}>
        <p className="kicker">Personalization</p>
        <h1 style={{ fontFamily: "var(--serif-display)", fontWeight: 900,
          fontSize: "clamp(1.8rem,4vw,2.6rem)" }}>Settings</h1>
        <hr className="hairline-strong" style={{ width: 60, margin: "1rem auto" }} />
      </div>

      {msg && <p className="mono" style={{ color: "var(--accent-2, green)", textAlign: "center",
        fontSize: "0.78rem" }}>{msg}</p>}
      {err && <p className="mono" style={{ color: "var(--accent)", textAlign: "center",
        fontSize: "0.78rem" }}>{err}</p>}

      {/* subscription note */}
      {!allowed && (
        <div style={{ background: "var(--paper-raised)", border: "1px solid var(--accent)",
          padding: "1rem 1.2rem", marginBottom: "1.4rem" }}>
          <p className="mono" style={{ fontSize: "0.66rem", letterSpacing: "0.1em",
            textTransform: "uppercase", color: "var(--accent)", marginBottom: "0.3rem" }}>
            Subscription feature
          </p>
          <p style={{ fontSize: "0.9rem", color: "var(--ink-soft)" }}>
            Personalizing companies and the daily digest are available on Pro & Max plans.
            Upgrade to follow companies and get news on email or WhatsApp.
          </p>
        </div>
      )}

      {/* companies */}
      <section style={{ background: "var(--paper-raised)", border: "1px solid var(--rule-strong)",
        padding: "1.6rem", marginBottom: "1.4rem", opacity: allowed ? 1 : 0.6 }}>
        <h2 style={{ fontSize: "1.15rem", marginBottom: "0.8rem" }}>Companies you follow</h2>
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.8rem" }}>
          {companies.map((c) => (
            <span key={c} className="mono" style={{ fontSize: "0.72rem", padding: "0.3em 0.7em",
              border: "1px solid var(--rule-strong)", background: "var(--paper)" }}>
              {c} <button onClick={() => removeCompany(c)} disabled={!allowed}
                style={{ background: "none", border: "none", color: "var(--accent)",
                  cursor: "pointer", marginLeft: 4 }}>×</button>
            </span>
          ))}
          {companies.length === 0 && <span className="mono" style={{ fontSize: "0.78rem",
            color: "var(--ink-faint)" }}>None yet.</span>}
        </div>
        <div style={{ display: "flex", gap: "0.5rem" }}>
          <input list="company-list" value={input} onChange={(e) => setInput(e.target.value)}
            disabled={!allowed} placeholder="Add a company…"
            onKeyDown={(e) => e.key === "Enter" && addCompany()}
            style={{ flex: 1, padding: "0.6rem", background: "var(--paper)",
              border: "1px solid var(--rule-strong)", color: "var(--ink)" }} />
          <datalist id="company-list">
            {allCompanies.map((c) => <option key={c} value={c} />)}
          </datalist>
          <button className="btn" onClick={() => addCompany()} disabled={!allowed}>Add</button>
          <button className="btn btn-ghost" onClick={saveCompanies} disabled={!allowed}>Save</button>
        </div>
      </section>

      {/* digest */}
      <section style={{ background: "var(--paper-raised)", border: "1px solid var(--rule-strong)",
        padding: "1.6rem", opacity: allowed ? 1 : 0.6 }}>
        <h2 style={{ fontSize: "1.15rem", marginBottom: "0.8rem" }}>Daily digest</h2>
        <label style={{ display: "flex", alignItems: "center", gap: "0.6rem", marginBottom: "1rem" }}>
          <input type="checkbox" checked={digest.enabled} disabled={!allowed}
            onChange={(e) => setDigest({ ...digest, enabled: e.target.checked })} />
          <span style={{ fontSize: "0.92rem" }}>Email me a daily digest of my companies' news</span>
        </label>

        <div style={{ display: "flex", gap: "0.6rem", alignItems: "center", marginBottom: "1rem",
          flexWrap: "wrap" }}>
          <span className="mono" style={{ fontSize: "0.6rem", letterSpacing: "0.12em",
            textTransform: "uppercase", color: "var(--ink-faint)" }}>Channel</span>
          {[["email", "Email"], ["whatsapp", "WhatsApp (soon)"]].map(([k, label]) => (
            <button key={k} onClick={() => setDigest({ ...digest, channel: k })}
              disabled={!allowed} className="mono"
              style={{ fontSize: "0.66rem", padding: "0.4em 0.9em", cursor: "pointer",
                border: "1px solid var(--rule-strong)",
                background: digest.channel === k ? "var(--ink)" : "var(--paper)",
                color: digest.channel === k ? "var(--paper)" : "var(--ink-soft)" }}>
              {label}
            </button>
          ))}
        </div>

        {digest.channel === "whatsapp" && (
          <div style={{ marginBottom: "1rem" }}>
            <input value={digest.whatsapp_number} disabled={!allowed}
              onChange={(e) => setDigest({ ...digest, whatsapp_number: e.target.value })}
              placeholder="WhatsApp number (e.g. +91…)"
              style={{ width: "100%", padding: "0.6rem", background: "var(--paper)",
                border: "1px solid var(--rule-strong)", color: "var(--ink)" }} />
            <p className="mono" style={{ fontSize: "0.62rem", color: "var(--ink-faint)",
              marginTop: "0.4rem" }}>
              WhatsApp delivery is coming soon — preferences are saved now, email still works.
            </p>
          </div>
        )}

        <div style={{ display: "flex", gap: "0.5rem" }}>
          <button className="btn" onClick={saveDigest} disabled={!allowed}>Save preferences</button>
          <button className="btn btn-ghost" onClick={sendNow} disabled={!allowed || !digest.enabled}>
            Send now (test)
          </button>
        </div>
      </section>
    </div>
  );
}
