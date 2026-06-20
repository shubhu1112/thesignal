// Big advanced filter + sort bar for the desk.
//
// State shape (owned by Dashboard, passed in as `value` + `onChange`):
//   {
//     q: string,                 // free-text query
//     fields: string[],          // which fields q matches against
//     companies: string[],       // selected company names (multi)
//     companyMode: "any"|"all",  // OR vs AND across selected companies
//     sentiment: ""|"positive"|"neutral"|"negative",
//     impact: ""|"high"|"medium"|"low",
//   }
import { useMemo, useRef, useState, useEffect } from "react";

const FIELD_OPTIONS = [
  { k: "title", label: "Headline" },
  { k: "description", label: "Description" },
  { k: "summary", label: "Summary" },
  { k: "companies", label: "Companies" },
  { k: "key_topics", label: "Topics" },
  { k: "source", label: "Source" },
  { k: "sub_category", label: "Sub-cat" },
  { k: "insight", label: "Insight" },
];

const chipBase = {
  fontFamily: "var(--mono)", fontSize: "0.6rem", letterSpacing: "0.06em",
  textTransform: "uppercase", padding: "0.3em 0.7em", cursor: "pointer",
  border: "1px solid var(--rule-strong)", background: "var(--paper-raised)",
  color: "var(--ink-soft)", transition: "all 0.18s", whiteSpace: "nowrap",
};
const chipOn = { ...chipBase, background: "var(--ink)", color: "var(--paper)", borderColor: "var(--ink)" };
const chipAccent = { ...chipBase, background: "var(--accent)", color: "var(--paper)", borderColor: "var(--accent)" };

export default function FilterBar({ value, onChange, directory = [], totalShown, totalAll, subCategories = [] }) {
  const v = value;
  const set = (patch) => onChange({ ...v, ...patch });

  const [advOpen, setAdvOpen] = useState(false);
  const [companyOpen, setCompanyOpen] = useState(false);
  const [companyQuery, setCompanyQuery] = useState("");
  const companyBoxRef = useRef(null);

  // close the company dropdown on outside click
  useEffect(() => {
    if (!companyOpen) return;
    const onDoc = (e) => {
      if (companyBoxRef.current && !companyBoxRef.current.contains(e.target)) setCompanyOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [companyOpen]);

  const toggleField = (k) => {
    const has = v.fields.includes(k);
    const next = has ? v.fields.filter((f) => f !== k) : [...v.fields, k];
    set({ fields: next.length ? next : ["title"] }); // never empty
  };

  const toggleCompany = (name) => {
    const has = v.companies.includes(name);
    set({ companies: has ? v.companies.filter((c) => c !== name) : [...v.companies, name] });
  };

  const filteredDirectory = useMemo(() => {
    const q = companyQuery.trim().toLowerCase();
    const list = q ? directory.filter((d) => d.name.toLowerCase().includes(q)) : directory;
    return list.slice(0, 60);
  }, [directory, companyQuery]);

  const anyActive =
    v.q || v.companies.length || v.sentiment || v.impact || v.date || v.region || v.subCategory ||
    !(v.fields.length === 1 && v.fields[0] === "title");

  const reset = () =>
    onChange({
      q: "", fields: ["title", "description", "summary", "companies", "key_topics"],
      companies: [], companyMode: "any", sentiment: "", impact: "", date: "", region: "", subCategory: "",
    });

  return (
    <div
      className="container"
      style={{
        padding: "0.9rem 1.5rem", borderTop: "1px solid var(--rule)",
        borderBottom: "1px solid var(--rule)",
        display: "flex", flexDirection: "column", gap: "0.8rem",
      }}
    >
      {/* ── row 1: big search ── */}
      <div style={{ display: "flex", gap: "0.7rem", alignItems: "center", flexWrap: "wrap" }}>
        <span className="mono" style={{ fontSize: "0.6rem", letterSpacing: "0.16em", textTransform: "uppercase", color: "var(--ink-faint)" }}>
          Search
        </span>

        <div style={{ position: "relative", flex: "1 1 320px", minWidth: 160 }}>
          <input
            value={v.q}
            onChange={(e) => set({ q: e.target.value })}
            placeholder="Search anything — headlines, companies, topics, summaries…"
            style={{
              width: "100%", fontFamily: "var(--serif-body)", fontSize: "0.95rem",
              padding: "0.6em 2.2em 0.6em 0.9em", background: "var(--paper-raised)",
              border: "1px solid var(--rule-strong)", color: "var(--ink)",
            }}
          />
          {v.q && (
            <button
              onClick={() => set({ q: "" })}
              className="mono"
              style={{ position: "absolute", right: 8, top: "50%", transform: "translateY(-50%)", background: "none", border: "none", cursor: "pointer", color: "var(--ink-faint)", fontSize: "0.9rem" }}
              title="Clear search"
            >
              ✕
            </button>
          )}
        </div>

        <button
          onClick={() => setAdvOpen((o) => !o)}
          style={advOpen ? chipOn : chipBase}
          title="Advanced search options"
        >
          Advanced {advOpen ? "▲" : "▼"}
        </button>

        {anyActive && (
          <button onClick={reset} className="mono"
            style={{ fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase", background: "none", border: "none", color: "var(--accent)", cursor: "pointer" }}>
            Reset all
          </button>
        )}

        <span className="mono" style={{ marginLeft: "auto", fontSize: "0.62rem", color: "var(--ink-faint)", letterSpacing: "0.08em" }}>
          {totalShown}{typeof totalAll === "number" ? ` / ${totalAll}` : ""} shown
        </span>
      </div>

      {/* ── row 2 (collapsible): search-in fields ── */}
      {advOpen && (
        <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", flexWrap: "wrap", paddingLeft: "0.1rem" }}>
          <span className="mono" style={{ fontSize: "0.58rem", letterSpacing: "0.14em", textTransform: "uppercase", color: "var(--ink-faint)" }}>
            Search in
          </span>
          {FIELD_OPTIONS.map((f) => (
            <button key={f.k} onClick={() => toggleField(f.k)}
              style={v.fields.includes(f.k) ? chipAccent : chipBase}>
              {f.label}
            </button>
          ))}
        </div>
      )}

      {/* ── row 3: companies (multi) + sentiment + impact + sort ── */}
      <div style={{ display: "flex", gap: "0.6rem", alignItems: "center", flexWrap: "wrap" }}>
        {/* multi company picker */}
        <div ref={companyBoxRef} style={{ position: "relative" }}>
          <button onClick={() => setCompanyOpen((o) => !o)}
            style={v.companies.length ? chipAccent : chipBase}>
            {v.companies.length ? `${v.companies.length} compan${v.companies.length === 1 ? "y" : "ies"}` : `Companies (${directory.length})`} ▾
          </button>

          {companyOpen && (
            <div style={{
              position: "absolute", top: "calc(100% + 6px)", left: 0, zIndex: 50,
              width: 280, maxHeight: 340, overflowY: "auto", background: "var(--paper-raised)",
              border: "1px solid var(--ink)", boxShadow: "var(--shadow-md)", padding: "0.7rem",
            }}>
              <input
                autoFocus
                value={companyQuery}
                onChange={(e) => setCompanyQuery(e.target.value)}
                placeholder="Filter companies…"
                style={{ width: "100%", fontFamily: "var(--serif-body)", fontSize: "0.85rem", padding: "0.45em 0.6em", background: "var(--paper)", border: "1px solid var(--rule-strong)", color: "var(--ink)", marginBottom: "0.6rem" }}
              />

              {/* AND / OR mode */}
              <div style={{ display: "flex", gap: "0.4rem", marginBottom: "0.6rem" }}>
                <span className="mono" style={{ fontSize: "0.56rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--ink-faint)", alignSelf: "center" }}>Match</span>
                <button onClick={() => set({ companyMode: "any" })} style={v.companyMode === "any" ? chipOn : chipBase}>Any</button>
                <button onClick={() => set({ companyMode: "all" })} style={v.companyMode === "all" ? chipOn : chipBase}>All</button>
              </div>

              {filteredDirectory.length === 0 ? (
                <p style={{ fontSize: "0.8rem", color: "var(--ink-faint)", fontStyle: "italic", padding: "0.3rem" }}>No companies.</p>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: "0.15rem" }}>
                  {filteredDirectory.map((d) => {
                    const on = v.companies.includes(d.name);
                    return (
                      <button key={d.name} onClick={() => toggleCompany(d.name)}
                        style={{
                          display: "flex", alignItems: "center", justifyContent: "space-between",
                          gap: "0.5rem", padding: "0.35em 0.5em", cursor: "pointer", textAlign: "left",
                          background: on ? "var(--ink)" : "transparent",
                          color: on ? "var(--paper)" : "var(--ink)", border: "none",
                          fontFamily: "var(--serif-body)", fontSize: "0.85rem",
                        }}>
                        <span style={{ display: "flex", alignItems: "center", gap: "0.45em", overflow: "hidden" }}>
                          <span className="mono" style={{ fontSize: "0.7rem", opacity: 0.7 }}>{on ? "✓" : "+"}</span>
                          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{d.name}</span>
                        </span>
                        <span className="mono" style={{ fontSize: "0.58rem", color: on ? "rgba(247,244,238,0.6)" : "var(--ink-faint)" }}>{d.count}</span>
                      </button>
                    );
                  })}
                </div>
              )}

              {v.companies.length > 0 && (
                <button onClick={() => set({ companies: [] })} className="mono"
                  style={{ marginTop: "0.6rem", fontSize: "0.6rem", letterSpacing: "0.1em", textTransform: "uppercase", background: "none", border: "none", color: "var(--accent)", cursor: "pointer" }}>
                  Clear selection
                </button>
              )}
            </div>
          )}
        </div>

        {/* sentiment */}
        <select value={v.sentiment} onChange={(e) => set({ sentiment: e.target.value })}
          className="mono" style={selectStyle}>
          <option value="">All sentiment</option>
          <option value="positive">Positive</option>
          <option value="neutral">Neutral</option>
          <option value="negative">Negative</option>
        </select>

        {/* impact */}
        <select value={v.impact} onChange={(e) => set({ impact: e.target.value })}
          className="mono" style={selectStyle}>
          <option value="">All impact</option>
          <option value="high">High impact</option>
          <option value="medium">Medium impact</option>
          <option value="low">Low impact</option>
        </select>

        {/* select date — filters by published date */}
        <div style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem" }}>
          <span className="mono" style={{ fontSize: "0.58rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--ink-faint)" }}>
            Date
          </span>
          <input
            type="date"
            value={v.date || ""}
            onChange={(e) => set({ date: e.target.value })}
            className="mono"
            title="Show only stories published on this date"
            style={{ ...selectStyle, textTransform: "none", padding: "0.42em 0.6em" }}
          />
          {v.date && (
            <button onClick={() => set({ date: "" })} className="mono"
              title="Clear date"
              style={{ background: "none", border: "none", cursor: "pointer", color: "var(--ink-faint)", fontSize: "0.85rem" }}>
              ✕
            </button>
          )}
        </div>
      </div>

      {/* ── row 4: sub-category chips ── */}
      {subCategories.length > 0 && (
        <div style={{ display: "flex", gap: "0.4rem", alignItems: "center", flexWrap: "wrap" }}>
          <span className="mono" style={{ fontSize: "0.58rem", letterSpacing: "0.14em", textTransform: "uppercase", color: "var(--ink-faint)" }}>
            Sub-category
          </span>
          <button
            onClick={() => set({ subCategory: "" })}
            style={!v.subCategory ? chipOn : chipBase}
            title="Show all sub-categories"
          >
            All
          </button>
          {subCategories.map((s) => (
            <button
              key={s.name}
              onClick={() => set({ subCategory: v.subCategory === s.name ? "" : s.name })}
              style={v.subCategory === s.name ? chipAccent : chipBase}
              title={`Filter to ${s.name}`}
            >
              {s.name}{typeof s.count === "number" ? ` (${s.count})` : ""}
            </button>
          ))}
        </div>
      )}

      {/* selected company chips (quick remove) */}
      {v.companies.length > 0 && (
        <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap", alignItems: "center" }}>
          <span className="mono" style={{ fontSize: "0.56rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--ink-faint)" }}>
            {v.companyMode === "all" ? "Must include all:" : "Any of:"}
          </span>
          {v.companies.map((c) => (
            <button key={c} onClick={() => toggleCompany(c)} style={chipAccent} title="Remove">
              {c} ✕
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

const selectStyle = {
  fontSize: "0.62rem", padding: "0.5em 0.7em", letterSpacing: "0.04em",
  textTransform: "uppercase", background: "var(--paper-raised)",
  border: "1px solid var(--rule-strong)", color: "var(--ink)", cursor: "pointer",
};
