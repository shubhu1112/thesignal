import { useState, useRef, useEffect } from "react";
import { auth as authApi } from "../api/client";
import { useAuth } from "../api/auth-context.jsx";

export default function Login() {
  const { login } = useAuth();
  const [step, setStep] = useState("email");   // "email" | "code"
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const codeRef = useRef(null);

  useEffect(() => { if (step === "code" && codeRef.current) codeRef.current.focus(); }, [step]);

  const sendOtp = async (e) => {
    e.preventDefault();
    setError(""); setBusy(true);
    try {
      const { data } = await authApi.requestOtp(email);
      setInfo(`Code sent to ${email}. Expires in ${data.expires_in_minutes} min.`);
      setStep("code");
    } catch (err) {
      setError(err?.response?.data?.detail || "Could not send code.");
    } finally { setBusy(false); }
  };

  const verify = async (e) => {
    e.preventDefault();
    setError(""); setBusy(true);
    try {
      const { data } = await authApi.verifyOtp(email, code);
      await login(data.access_token);
      // App router redirects to "/" once user is set
    } catch (err) {
      setError(err?.response?.data?.detail || "Invalid code.");
    } finally { setBusy(false); }
  };

  return (
    <div style={{ minHeight: "100vh", display: "grid", gridTemplateColumns: "1fr", placeItems: "center", padding: "2rem 1.5rem" }}>
      <div className="rise" style={{ width: "100%", maxWidth: 460 }}>

        {/* masthead lockup */}
        <div style={{ textAlign: "center", marginBottom: "2.4rem" }}>
          <p className="kicker" style={{ marginBottom: "0.6rem" }}>Est. 2026 · AI Newsroom</p>
          <h1 style={{ fontFamily: "var(--serif-display)", fontWeight: 900, fontSize: "3rem", letterSpacing: "-0.02em", lineHeight: 0.95 }}>
            The&nbsp;Signal
          </h1>
          <hr className="hairline-strong" style={{ width: 60, margin: "1.1rem auto" }} />
          <p style={{ fontFamily: "var(--serif-body)", fontStyle: "italic", color: "var(--ink-soft)", fontSize: "1.05rem" }}>
            Where the day's news meets the machine's read.
          </p>
        </div>

        <div style={{ background: "var(--paper-raised)", border: "1px solid var(--rule-strong)", boxShadow: "var(--shadow-md)", padding: "2.2rem" }}>
          <h2 style={{ fontSize: "1.4rem", marginBottom: "0.4rem" }}>
            {step === "email" ? "Enter the newsroom" : "Check your inbox"}
          </h2>
          <p style={{ color: "var(--ink-soft)", fontSize: "0.96rem", marginBottom: "1.8rem" }}>
            {step === "email"
              ? "We'll email you a one-time code. No password needed."
              : `We sent a ${6}-digit code to ${email}.`}
          </p>

          {step === "email" ? (
            <form onSubmit={sendOtp}>
              <div className="field">
                <label>Email address</label>
                <input
                  type="email" required autoFocus value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@example.com"
                />
              </div>
              <button className="btn" style={{ width: "100%" }} disabled={busy}>
                {busy ? <span className="spinner" /> : "Send me a code"}
              </button>
            </form>
          ) : (
            <form onSubmit={verify}>
              <div className="field">
                <label>One-time code</label>
                <input
                  ref={codeRef} inputMode="numeric" required value={code}
                  onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
                  placeholder="••••••"
                  style={{ fontFamily: "var(--mono)", letterSpacing: "0.6em", fontSize: "1.4rem", textAlign: "center" }}
                />
              </div>
              <button className="btn" style={{ width: "100%" }} disabled={busy || code.length < 6}>
                {busy ? <span className="spinner" /> : "Verify & enter"}
              </button>
              <button
                type="button"
                onClick={() => { setStep("email"); setCode(""); setError(""); setInfo(""); }}
                className="mono"
                style={{ width: "100%", marginTop: "1rem", background: "none", border: "none", color: "var(--ink-faint)", fontSize: "0.66rem", letterSpacing: "0.12em", textTransform: "uppercase", cursor: "pointer" }}
              >
                ← Use a different email
              </button>
            </form>
          )}

          {info && !error && (
            <p className="mono" style={{ marginTop: "1.2rem", fontSize: "0.72rem", color: "var(--positive)", letterSpacing: "0.04em" }}>
              {info}
            </p>
          )}
          {error && (
            <p className="mono" style={{ marginTop: "1.2rem", fontSize: "0.72rem", color: "var(--negative)", letterSpacing: "0.04em" }}>
              {error}
            </p>
          )}
        </div>

        <p style={{ textAlign: "center", marginTop: "1.6rem", color: "var(--ink-faint)", fontSize: "0.82rem", fontStyle: "italic" }}>
          In development, your code prints to the backend console.
        </p>
      </div>
    </div>
  );
}
