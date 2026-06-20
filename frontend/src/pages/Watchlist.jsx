import { useState, useEffect, useCallback } from "react";
import { watchlist as wlApi } from "../api/client";

export default function Watchlist() {
  const [catalog, setCatalog] = useState([]);
  const [symbols, setSymbols] = useState([]);
  const [quotes, setQuotes] = useState([]);
  const [loading, setLoading] = useState(true);
  const [picking, setPicking] = useState(false);
  const [marketFilter, setMarketFilter] = useState("All");
  const [err, setErr] = useState("");

  const load = useCallback(async () => {
    setLoading(true); setErr("");
    try {
      const [c, w] = await Promise.all([wlApi.catalog(), wlApi.list()]);
      setCatalog(c.data.catalog || []);
      setSymbols(w.data.symbols || []);
      setQuotes(w.data.quotes || []);
    } catch {
      setErr("Could not load watchlist. Is the backend running?");
    } finally { setLoading(false); }
  }, []);

  useEffect(() => { load(); }, [load]);

  const add = async (sym, label) => {
    await wlApi.add(sym, label); await load();
  };
  const remove = async (id) => {
    await wlApi.remove(id); await load();
  };

  const followed = new Set(symbols.map((s) => s.symbol));
  const markets = ["All", ...Array.from(new Set(catalog.map((c) => c.market)))];
  const filtered = catalog.filter((c) =>
    marketFilter === "All" || c.market === marketFilter);

  const quoteBySym = {};
  for (const q of quotes) quoteBySym[q.symbol] = q;

  return (
    <div className="container" style={{ padding: "2rem 0 4rem", maxWidth: 920 }}>
      <div style={{ textAlign: "center", marginBottom: "1.6rem" }}>
        <p className="kicker" style={{ marginBottom: "0.5rem" }}>Markets</p>
        <h1 style={{ fontFamily: "var(--serif-display)", fontWeight: 900,
          fontSize: "clamp(1.8rem,4vw,2.8rem)", letterSpacing: "-0.02em" }}>
          Your Watchlist
        </h1>
        <hr className="hairline-strong" style={{ width: 60, margin: "1rem auto" }} />
        <p style={{ fontFamily: "var(--serif-body)", fontStyle: "italic",
          color: "var(--ink-soft)" }}>
          Live stock prices — NSE, BSE & forex. Quotes are ~15 min delayed.
        </p>
      </div>

      {err && <p className="mono" style={{ color: "var(--accent)", textAlign: "center",
        fontSize: "0.8rem" }}>{err}</p>}

      {/* your tracked quotes */}
      <section style={{ background: "var(--paper-raised)",
        border: "1px solid var(--rule-strong)", padding: "1.6rem", marginBottom: "1.4rem" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h2 style={{ fontSize: "1.2rem" }}>Tracked ({symbols.length})</h2>
          <button className="btn" onClick={() => setPicking((p) => !p)}>
            {picking ? "Done" : "+ Add stocks"}
          </button>
        </div>

        {loading ? (
          <div style={{ textAlign: "center", padding: "2rem" }}><span className="spinner" /></div>
        ) : symbols.length === 0 ? (
          <p className="mono" style={{ color: "var(--ink-faint)", fontSize: "0.82rem",
            padding: "1rem 0" }}>No stocks yet — add some below.</p>
        ) : (
          <table style={{ width: "100%", borderCollapse: "collapse", marginTop: "1rem",
            fontSize: "0.9rem" }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--rule-strong)" }}>
                {["Symbol", "Price", "Change", "% Change", ""].map((h) => (
                  <th key={h} className="mono" style={{ textAlign: h === "Symbol" ? "left" : "right",
                    padding: "0.5rem", fontSize: "0.6rem", letterSpacing: "0.12em",
                    textTransform: "uppercase", color: "var(--ink-faint)" }}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {symbols.map((s) => {
                const q = quoteBySym[s.symbol];
                const up = q && q.percent_change >= 0;
                return (
                  <tr key={s.id} style={{ borderBottom: "1px solid var(--rule)" }}>
                    <td style={{ padding: "0.7rem 0.5rem" }}>
                      <div style={{ fontWeight: 600 }}>{s.label || s.symbol}</div>
                      <code style={{ fontSize: "0.7rem", color: "var(--ink-faint)" }}>{s.symbol}</code>
                    </td>
                    <td style={{ textAlign: "right", padding: "0.7rem 0.5rem" }}>
                      {q ? q.price.toLocaleString() : "—"}
                    </td>
                    <td style={{ textAlign: "right", padding: "0.7rem 0.5rem",
                      color: q ? (up ? "var(--accent-2, green)" : "var(--accent)") : "var(--ink-faint)" }}>
                      {q ? (up ? "+" : "") + q.change : "—"}
                    </td>
                    <td style={{ textAlign: "right", padding: "0.7rem 0.5rem",
                      color: q ? (up ? "var(--accent-2, green)" : "var(--accent)") : "var(--ink-faint)" }}>
                      {q ? (up ? "+" : "") + q.percent_change + "%" : "—"}
                    </td>
                    <td style={{ textAlign: "right", padding: "0.7rem 0.5rem" }}>
                      <button className="mono" onClick={() => remove(s.id)}
                        style={{ fontSize: "0.6rem", letterSpacing: "0.1em", textTransform: "uppercase",
                          background: "none", border: "none", color: "var(--accent)", cursor: "pointer" }}>
                        Remove
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>

      {/* catalog picker */}
      {picking && (
        <section style={{ background: "var(--paper-raised)",
          border: "1px solid var(--rule-strong)", padding: "1.6rem" }}>
          <h2 style={{ fontSize: "1.1rem", marginBottom: "0.8rem" }}>Add from catalog</h2>
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "1rem" }}>
            {markets.map((m) => (
              <button key={m} onClick={() => setMarketFilter(m)} className="mono"
                style={{ fontSize: "0.62rem", letterSpacing: "0.08em", textTransform: "uppercase",
                  padding: "0.4em 0.8em", cursor: "pointer", border: "1px solid var(--rule-strong)",
                  background: marketFilter === m ? "var(--ink)" : "var(--paper)",
                  color: marketFilter === m ? "var(--paper)" : "var(--ink-soft)" }}>
                {m}
              </button>
            ))}
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill,minmax(200px,1fr))",
            gap: "0.5rem" }}>
            {filtered.map((c) => {
              const have = followed.has(c.symbol);
              return (
                <button key={c.symbol} disabled={have}
                  onClick={() => add(c.symbol, c.label)}
                  style={{ textAlign: "left", padding: "0.6rem 0.8rem",
                    border: "1px solid var(--rule-strong)",
                    background: have ? "var(--rule)" : "var(--paper)",
                    cursor: have ? "default" : "pointer", opacity: have ? 0.5 : 1 }}>
                  <div style={{ fontWeight: 600, fontSize: "0.85rem" }}>{c.label}</div>
                  <code style={{ fontSize: "0.68rem", color: "var(--ink-faint)" }}>
                    {c.symbol} · {c.market}
                  </code>
                  {have && <span className="mono" style={{ fontSize: "0.58rem",
                    color: "var(--accent)", display: "block" }}>following</span>}
                </button>
              );
            })}
          </div>
        </section>
      )}
    </div>
  );
}
