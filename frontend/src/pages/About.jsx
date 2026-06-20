import { useEffect } from "react";
import { Link, useLocation } from "react-router-dom";

function Stat({ value, label }) {
  return (
    <div style={{ textAlign: "center", padding: "0 1rem" }}>
      <div style={{ fontFamily: "var(--serif-display)", fontWeight: 900, fontSize: "clamp(2.2rem, 5vw, 3.4rem)", lineHeight: 1, color: "var(--ink)" }}>
        {value}
      </div>
      <div className="mono" style={{ fontSize: "0.6rem", letterSpacing: "0.16em", textTransform: "uppercase", color: "var(--ink-faint)", marginTop: "0.5rem" }}>
        {label}
      </div>
    </div>
  );
}

function Step({ n, title, body }) {
  return (
    <div style={{ display: "flex", gap: "1.2rem", alignItems: "flex-start" }}>
      <div style={{ flexShrink: 0, fontFamily: "var(--serif-display)", fontWeight: 900, fontSize: "2.4rem", lineHeight: 1, color: "var(--accent)", opacity: 0.85, minWidth: "2.2rem" }}>
        {n}
      </div>
      <div>
        <h4 style={{ fontSize: "1.15rem", marginBottom: "0.4rem" }}>{title}</h4>
        <p style={{ fontSize: "0.96rem", color: "var(--ink-soft)", lineHeight: 1.6 }}>{body}</p>
      </div>
    </div>
  );
}

function Value({ title, body }) {
  return (
    <div style={{ background: "var(--paper-raised)", border: "1px solid var(--rule)", padding: "1.6rem", transition: "transform 0.3s, box-shadow 0.3s, border-color 0.3s" }}
      onMouseEnter={(e) => { e.currentTarget.style.transform = "translateY(-4px)"; e.currentTarget.style.boxShadow = "var(--shadow-md)"; e.currentTarget.style.borderColor = "var(--rule-strong)"; }}
      onMouseLeave={(e) => { e.currentTarget.style.transform = "translateY(0)"; e.currentTarget.style.boxShadow = "none"; e.currentTarget.style.borderColor = "var(--rule)"; }}>
      <h4 style={{ fontSize: "1.1rem", marginBottom: "0.5rem" }}>{title}</h4>
      <p style={{ fontSize: "0.94rem", color: "var(--ink-soft)", lineHeight: 1.6 }}>{body}</p>
    </div>
  );
}

export default function About() {
  const { hash } = useLocation();
  useEffect(() => {
    if (hash) {
      const el = document.querySelector(hash);
      if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
    } else {
      window.scrollTo({ top: 0 });
    }
  }, [hash]);
  return (
    <main className="container" style={{ padding: "3rem 1.5rem 5rem" }}>

      {/* hero / lede */}
      <section className="rise" style={{ maxWidth: 760, margin: "0 auto", textAlign: "center" }}>
        <p className="kicker">About The Signal</p>
        <h1 style={{ fontFamily: "var(--serif-display)", fontWeight: 900, fontSize: "clamp(2.4rem, 6vw, 4rem)", letterSpacing: "-0.02em", lineHeight: 1.02, margin: "1rem 0 1.4rem" }}>
          The news, read by a machine that never sleeps.
        </h1>
        <p style={{ fontSize: "1.2rem", fontFamily: "var(--serif-body)", fontStyle: "italic", color: "var(--ink-soft)", lineHeight: 1.6 }}>
          We turn the day's market headlines into clear, structured intelligence —
          sentiment, impact, risk, and a directional read — so you spend less time
          reading and more time deciding.
        </p>
      </section>

      <hr className="hairline-strong" style={{ width: 60, margin: "3rem auto" }} />

      {/* mission */}
      <section style={{ display: "grid", gridTemplateColumns: "1fr", gap: "2rem", maxWidth: 820, margin: "0 auto" }}>
        <div>
          <p className="kicker" style={{ marginBottom: "0.8rem" }}>Our Mission</p>
          <p style={{ fontSize: "1.08rem", lineHeight: 1.7, color: "var(--ink)" }}>
            Financial news moves faster than any person can read it. Hundreds of stories
            break each day across markets, technology, and the global economy — and buried
            inside them are the signals that actually matter. The Signal was built on a
            simple idea: let an AI do the first read. Every article we pull is analyzed,
            classified, and scored, then laid out the way a newsroom editor would arrange
            it — so the important stories rise to the top, and the noise falls away.
          </p>
        </div>
      </section>

      {/* stats band */}
      <section style={{ display: "flex", justifyContent: "center", flexWrap: "wrap", gap: "2.5rem", margin: "3.5rem 0", padding: "2rem 0", borderTop: "1px solid var(--rule)", borderBottom: "1px solid var(--rule)" }}>
        <Stat value="10" label="News Categories" />
        <Stat value="100+" label="Sub-Categories" />
        <Stat value="24/7" label="Always Watching" />
        <Stat value="AI" label="Powered Analysis" />
      </section>

      {/* how it works */}
      <section style={{ maxWidth: 760, margin: "0 auto" }}>
        <p className="kicker" style={{ textAlign: "center", marginBottom: "0.6rem" }}>How It Works</p>
        <h2 style={{ textAlign: "center", fontSize: "2rem", marginBottom: "2.5rem" }}>From headline to insight, in four steps.</h2>
        <div style={{ display: "flex", flexDirection: "column", gap: "1.8rem" }}>
          <Step n="1" title="Gather" body="We pull the latest headlines across business, technology, science, world affairs, and more from trusted news sources, around the clock." />
          <Step n="2" title="Classify" body="A large language model reads each story and files it into a precise sub-category — Stock Market, Cybersecurity, Central Banking — far beyond a broad label." />
          <Step n="3" title="Analyze" body="The same model scores sentiment, gauges market impact and risk, and forms a directional read — with a plain-language reason behind every verdict." />
          <Step n="4" title="Surface" body="Everything is arranged like an editorial desk: the analyzed, high-signal stories on top, organized so you can scan a whole sector in seconds." />
        </div>
      </section>

      {/* values */}
      <section style={{ margin: "4rem auto 0", maxWidth: 980 }}>
        <p className="kicker" style={{ textAlign: "center", marginBottom: "0.6rem" }}>What We Stand For</p>
        <h2 style={{ textAlign: "center", fontSize: "2rem", marginBottom: "2.5rem" }}>Principles behind the product.</h2>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: "1.4rem" }}>
          <Value title="Clarity over noise" body="An analysis is only useful if you can act on it. We favor a clear verdict and one sharp reason over a wall of hedged text." />
          <Value title="Transparency" body="Every score comes with its reasoning. You see not just that impact is high, but why — so you can trust it or challenge it." />
          <Value title="Speed with substance" body="The market doesn't wait. Neither do we — but fast never means shallow. Each story gets a genuine, structured read." />
          <Value title="Built to grow" body="New categories, deeper analysis, more markets. The Signal is designed to expand with the questions you bring to it." />
        </div>
      </section>

      {/* the tech, briefly */}
      <section style={{ maxWidth: 760, margin: "4rem auto 0", textAlign: "center" }}>
        <p className="kicker" style={{ marginBottom: "0.8rem" }}>Under The Hood</p>
        <p style={{ fontSize: "1.02rem", lineHeight: 1.7, color: "var(--ink-soft)" }}>
          The Signal runs on a modern stack — a FastAPI engine orchestrating live news
          feeds and a Llama-class language model for analysis, with everything persisted
          so your desk is always ready when you return. It's the kind of pipeline a
          professional research team would build, made simple enough for a single reader.
        </p>
      </section>

      {/* careers — anchor target for the Careers nav link */}
      <section id="careers" style={{ maxWidth: 760, margin: "4rem auto 0", textAlign: "center", scrollMarginTop: "120px" }}>
        <p className="kicker" style={{ marginBottom: "0.8rem" }}>Careers</p>
        <h2 style={{ fontSize: "2rem", marginBottom: "1rem" }}>Build the desk with us.</h2>
        <p style={{ fontSize: "1.02rem", lineHeight: 1.7, color: "var(--ink-soft)", marginBottom: "1.4rem" }}>
          We're a small team obsessed with turning the firehose of daily news into
          something a reader can actually act on. If you care about markets,
          language models, and clean product design, we'd love to hear from you.
        </p>
        <a href="mailto:careers@thesignal.local" className="btn btn-ghost">Get in touch</a>
      </section>

      {/* closing CTA */}
      <section style={{ textAlign: "center", margin: "4rem auto 0", maxWidth: 620 }}>
        <hr className="hairline-strong" style={{ width: 60, margin: "0 auto 2rem" }} />
        <h2 style={{ fontSize: "2rem", marginBottom: "1rem" }}>Ready to read smarter?</h2>
        <p style={{ color: "var(--ink-soft)", fontSize: "1.05rem", marginBottom: "2rem" }}>
          Head to the desk to see today's analyzed headlines, or explore the plans that fit how you read.
        </p>
        <div style={{ display: "flex", gap: "0.9rem", justifyContent: "center", flexWrap: "wrap" }}>
          <Link to="/" className="btn">Go to The Desk</Link>
          <Link to="/pricing" className="btn btn-ghost">View Plans</Link>
        </div>
      </section>

    </main>
  );
}
