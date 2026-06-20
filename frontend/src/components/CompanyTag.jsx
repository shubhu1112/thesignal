// Company tag that links to the company's official website (opens in a new tab).
// Hovering reveals a popover with a short description for context.
//
// `meta` is the directory entry { name, website, blurb } when available; the
// component degrades gracefully when only a name is known.
import { useRef, useState } from "react";

function hostLabel(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

export default function CompanyTag({ name, meta }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState("bottom"); // flip up if near viewport bottom
  const wrapRef = useRef(null);
  const closeTimer = useRef(null);

  const website = meta?.website || "";
  const blurb = meta?.blurb || "";
  const host = hostLabel(website);

  const show = () => {
    clearTimeout(closeTimer.current);
    const el = wrapRef.current;
    if (el) {
      const rect = el.getBoundingClientRect();
      const roomBelow = window.innerHeight - rect.bottom;
      setPos(roomBelow < 180 ? "top" : "bottom");
    }
    setOpen(true);
  };
  const hide = () => {
    closeTimer.current = setTimeout(() => setOpen(false), 90);
  };

  const sharedStyle = {
    fontSize: "0.6rem", letterSpacing: "0.05em",
    color: "var(--accent)", background: "transparent",
    border: "1px solid var(--accent)", padding: "0.18em 0.6em",
    transition: "background 0.2s, color 0.2s", whiteSpace: "nowrap",
    display: "inline-flex", alignItems: "center", gap: "0.3em",
  };

  // hover styling shared by both the link and the non-link fallback
  const hoverIn = (e) => { e.currentTarget.style.background = "var(--accent)"; e.currentTarget.style.color = "var(--paper)"; };
  const hoverOut = (e) => { e.currentTarget.style.background = "transparent"; e.currentTarget.style.color = "var(--accent)"; };

  return (
    <span
      ref={wrapRef}
      style={{ position: "relative", display: "inline-flex" }}
      onMouseEnter={show}
      onMouseLeave={hide}
    >
      {website ? (
        <a
          href={website}
          target="_blank"
          rel="noreferrer"
          className="mono"
          style={{ ...sharedStyle, cursor: "pointer" }}
          onMouseEnter={hoverIn}
          onMouseLeave={hoverOut}
          title={"Open " + name + (host ? " (" + host + ")" : "") + " website"}
        >
          {name} <span aria-hidden="true">↗</span>
        </a>
      ) : (
        // no website known yet — render a non-clickable chip so it doesn't
        // look broken; hover still shows the description.
        <span
          className="mono"
          style={{ ...sharedStyle, cursor: "default", opacity: 0.85 }}
          title={name + " — website not available yet"}
        >
          {name}
        </span>
      )}

      {open && (
        <div
          onMouseEnter={show}
          onMouseLeave={hide}
          role="dialog"
          style={{
            position: "absolute", left: 0, zIndex: 60, width: 252,
            [pos === "bottom" ? "top" : "bottom"]: "calc(100% + 8px)",
            background: "var(--paper-raised)", border: "1px solid var(--ink)",
            boxShadow: "var(--shadow-md)", padding: "0.85rem 0.95rem",
            animation: "fadein 0.14s ease both",
          }}
        >
          <p className="mono" style={{ fontSize: "0.58rem", letterSpacing: "0.16em", textTransform: "uppercase", color: "var(--ink-faint)", marginBottom: "0.35rem" }}>
            Company
          </p>
          <p style={{ fontFamily: "var(--serif-display)", fontSize: "1.02rem", lineHeight: 1.15, marginBottom: "0.4rem" }}>
            {name}
          </p>
          <p style={{ fontSize: "0.82rem", color: "var(--ink-soft)", lineHeight: 1.45, marginBottom: website ? "0.55rem" : 0 }}>
            {blurb || "No description available yet — run analysis to enrich this company."}
          </p>
          {website && (
            <span className="mono" style={{ fontSize: "0.62rem", letterSpacing: "0.06em", color: "var(--accent)" }}>
              {host} ↗ &nbsp;<span style={{ color: "var(--ink-faint)" }}>— click tag to open</span>
            </span>
          )}
        </div>
      )}
    </span>
  );
}
