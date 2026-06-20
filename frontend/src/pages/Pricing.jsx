import { useEffect, useState } from "react";
import { content, actions } from "../api/client";
import { useAuth } from "../api/auth-context.jsx";

export default function Pricing() {
  const { user, refreshUser } = useAuth();
  const [plans, setPlans] = useState({});
  const [busy, setBusy] = useState("");
  const [toast, setToast] = useState("");

  useEffect(() => {
    content.plans().then(({ data }) => setPlans(data.plans || {})).catch(() => {});
  }, []);

  const choose = async (key) => {
    setBusy(key); setToast("");
    try {
      const { data } = await actions.subscribe(key);
      if (data.status === "active") {
        await refreshUser();
        setToast(`You're now on the ${key} plan.`);
      } else if (data.status === "payment_required") {
        setToast("Paid plans need checkout — wire your payment provider to finish this.");
      }
    } catch (err) {
      setToast(err?.response?.data?.detail || "Could not change plan.");
    } finally { setBusy(""); }
  };

  const order = ["free", "pro", "max"];

  return (
    <main className="container" style={{ padding: "3rem 1.5rem 5rem" }}>
      <div style={{ textAlign: "center", marginBottom: "3rem" }}>
        <p className="kicker">Subscriptions</p>
        <h2 style={{ fontSize: "clamp(2rem, 4vw, 2.8rem)", margin: "0.6rem 0" }}>
          Choose your level of coverage
        </h2>
        <p style={{ color: "var(--ink-soft)", fontStyle: "italic", fontSize: "1.1rem" }}>
          Higher tiers unlock more categories — including Technology — and analyze more stories per run.
        </p>
      </div>

      {toast && (
        <p className="mono" style={{ textAlign: "center", color: "var(--accent)", marginBottom: "2rem", fontSize: "0.74rem", letterSpacing: "0.05em" }}>
          {toast}
        </p>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: "1.6rem", alignItems: "stretch" }}>
        {order.filter((k) => plans[k]).map((key) => {
          const p = plans[key];
          const isCurrent = user?.plan === key;
          const featured = key === "pro";
          return (
            <div key={key}
              style={{
                background: featured ? "var(--ink)" : "var(--paper-raised)",
                color: featured ? "var(--paper)" : "var(--ink)",
                border: `1px solid ${featured ? "var(--ink)" : "var(--rule-strong)"}`,
                padding: "2rem 1.7rem", display: "flex", flexDirection: "column", gap: "1.2rem",
                position: "relative", boxShadow: featured ? "var(--shadow-lg)" : "var(--shadow-sm)",
                transition: "transform 0.3s",
              }}
              onMouseEnter={(e) => (e.currentTarget.style.transform = "translateY(-6px)")}
              onMouseLeave={(e) => (e.currentTarget.style.transform = "translateY(0)")}
            >
              {featured && (
                <span className="mono" style={{ position: "absolute", top: "-0.7rem", left: "1.7rem", background: "var(--accent)", color: "var(--paper)", fontSize: "0.56rem", letterSpacing: "0.18em", textTransform: "uppercase", padding: "0.3em 0.8em" }}>
                  Most Popular
                </span>
              )}
              <div>
                <p className="mono" style={{ fontSize: "0.66rem", letterSpacing: "0.2em", textTransform: "uppercase", color: featured ? "rgba(247,244,238,0.6)" : "var(--ink-faint)" }}>
                  {p.name}
                </p>
                <div style={{ display: "flex", alignItems: "baseline", gap: "0.3rem", marginTop: "0.6rem" }}>
                  <span style={{ fontFamily: "var(--serif-display)", fontSize: "3rem", fontWeight: 900 }}>
                    ${p.price_usd}
                  </span>
                  <span className="mono" style={{ fontSize: "0.7rem", opacity: 0.6 }}>/mo</span>
                </div>
              </div>

              <hr style={{ border: "none", height: 1, background: featured ? "rgba(247,244,238,0.2)" : "var(--rule)" }} />

              <ul style={{ listStyle: "none", display: "flex", flexDirection: "column", gap: "0.7rem", fontSize: "0.95rem", flex: 1 }}>
                <li>✦ Analyze <strong>{p.analyze_limit}</strong> stories per run</li>
                <li>✦ Categories: {p.categories.join(", ")}</li>
                <li>✦ {key === "free" ? "Business only" : key === "pro" ? "Includes Technology" : "All categories"}</li>
              </ul>

              <button
                className={featured ? "btn" : "btn btn-ghost"}
                style={featured ? { background: "var(--accent)", borderColor: "var(--accent)" } : {}}
                disabled={isCurrent || busy === key}
                onClick={() => choose(key)}
              >
                {isCurrent ? "Current plan" : busy === key ? <span className="spinner" /> : `Choose ${p.name}`}
              </button>
            </div>
          );
        })}
      </div>

      <p style={{ textAlign: "center", marginTop: "2.5rem", color: "var(--ink-faint)", fontSize: "0.84rem", fontStyle: "italic" }}>
        Paid plans require connecting a payment provider (Stripe / Razorpay). The free plan activates instantly.
      </p>
    </main>
  );
}
