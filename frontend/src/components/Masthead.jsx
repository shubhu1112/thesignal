import { Link, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../api/auth-context.jsx";
import MarketTicker from "./MarketTicker.jsx";  // NEW: market ticker component

export default function Masthead() {
  const { user, logout } = useAuth();
  const loc = useLocation();
  const nav = useNavigate();

  const today = new Date().toLocaleDateString("en-US", {
    weekday: "long", year: "numeric", month: "long", day: "numeric",
  });

  return (
    <>
      {/* NEW: live market ticker strip, sits above the header */}
      <MarketTicker />

      <header style={{ background: "var(--paper)", borderBottom: "2px solid var(--ink)", position: "sticky", top: 0, zIndex: 50, backdropFilter: "blur(6px)" }}>
        <div className="container">
          {/* top ribbon */}
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "0.5rem 0", borderBottom: "1px solid var(--rule)" }}>
            <span className="mono" style={{ fontSize: "0.62rem", letterSpacing: "0.18em", textTransform: "uppercase", color: "var(--ink-faint)" }}>
              {today}
            </span>
            <span className="mono" style={{ fontSize: "0.62rem", letterSpacing: "0.18em", textTransform: "uppercase", color: "var(--ink-faint)" }}>
              AI Analysis · Groq Llama
            </span>
          </div>

          {/* masthead title */}
          <div style={{ textAlign: "center", padding: "1rem 0 0.6rem" }}>
            <Link to="/">
              <h1 style={{ fontFamily: "var(--serif-display)", fontWeight: 900, fontSize: "clamp(2rem, 5vw, 3.4rem)", letterSpacing: "-0.02em", lineHeight: 1 }}>
                The&nbsp;Signal
              </h1>
            </Link>
            <p style={{ fontFamily: "var(--mono)", fontSize: "0.6rem", letterSpacing: "0.35em", textTransform: "uppercase", color: "var(--accent)", marginTop: "0.4rem" }}>
              Intelligence-Driven Market News
            </p>
          </div>

          {/* nav row */}
          <nav className="masthead-nav" style={{ display: "flex", justifyContent: "center", alignItems: "center", gap: "1.6rem", padding: "0.5rem 0", borderTop: "1px solid var(--rule)", flexWrap: "wrap" }}>
            <NavLink to="/" active={loc.pathname === "/"}>The Desk</NavLink>
            <NavLink to="/analytics" active={loc.pathname.startsWith("/analytics")}>Analytics</NavLink>
            <NavLink to="/watchlist" active={loc.pathname === "/watchlist"}>Watchlist</NavLink>
            <NavLink to="/pricing" active={loc.pathname === "/pricing"}>Subscribe</NavLink>
            <NavLink to="/api-keys" active={loc.pathname === "/api-keys"}>API</NavLink>
            <NavLink to="/settings" active={loc.pathname === "/settings"}>Settings</NavLink>
            {user?.is_admin && (
              <NavLink to="/admin" active={loc.pathname === "/admin"}>Admin</NavLink>
            )}
            <NavLink to="/about" active={loc.pathname === "/about" && loc.hash !== "#careers"}>About Us</NavLink>
            <NavLink to="/about#careers" active={loc.pathname === "/about" && loc.hash === "#careers"}>Careers</NavLink>
            <span className="nav-spacer" style={{ flex: 1 }} />
            <span className="mono hide-mobile" style={{ fontSize: "0.64rem", letterSpacing: "0.1em", color: "var(--ink-soft)" }}>
              {user?.email}
            </span>
            <span className="mono pill-plan" style={{ fontSize: "0.58rem", letterSpacing: "0.16em", textTransform: "uppercase", padding: "0.25em 0.7em", border: "1px solid var(--accent)", color: "var(--accent)" }}>
              {user?.plan}
            </span>
            <button
              onClick={() => { logout(); nav("/login"); }}
              className="mono"
              style={{ fontSize: "0.62rem", letterSpacing: "0.14em", textTransform: "uppercase", background: "none", border: "none", color: "var(--ink-soft)", cursor: "pointer", borderBottom: "1px solid transparent", transition: "border-color 0.2s" }}
              onMouseEnter={(e) => (e.target.style.borderColor = "var(--ink)")}
              onMouseLeave={(e) => (e.target.style.borderColor = "transparent")}
            >
              Sign out
            </button>
          </nav>
        </div>
      </header>
    </>
  );
}

function NavLink({ to, active, children }) {
  return (
    <Link
      to={to}
      className="mono"
      style={{
        fontSize: "0.7rem", letterSpacing: "0.16em", textTransform: "uppercase",
        color: active ? "var(--accent)" : "var(--ink)",
        borderBottom: active ? "2px solid var(--accent)" : "2px solid transparent",
        paddingBottom: "0.2rem", transition: "color 0.2s, border-color 0.2s",
      }}
    >
      {children}
    </Link>
  );
}