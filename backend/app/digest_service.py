"""Daily digest service.

Builds a personalized news digest for each user from their followed
(personalized) companies and sends it. Email is live (via emailer.send_email);
WhatsApp is stubbed for later (needs a paid Twilio/Meta API).

Call run_daily_digests(session) from a scheduler (cron) once a day.
"""
from datetime import datetime, timedelta

from sqlmodel import Session, select

from .models import Article, User
from . import emailer


def _recent_company_articles(session: Session, companies: list[str],
                             hours: int = 24, limit: int = 15) -> list[Article]:
    if not companies:
        return []
    since = datetime.utcnow() - timedelta(hours=hours)
    stmt = (select(Article)
            .where(Article.analyzed == True)  # noqa: E712
            .where(Article.published_at.is_not(None))
            .where(Article.published_at >= since)
            .order_by(Article.published_at.desc()))
    rows = session.exec(stmt).all()
    wanted = {c.lower() for c in companies}
    out = []
    for a in rows:
        names = {c.lower() for c in (a.companies or [])}
        if names & wanted:
            out.append(a)
        if len(out) >= limit:
            break
    return out


def build_digest_text(user: User, articles: list[Article]) -> str:
    lines = [f"Your Signal daily digest — {datetime.utcnow():%d %b %Y}", ""]
    if not articles:
        lines.append("No fresh stories on your followed companies in the last 24h.")
        return "\n".join(lines)
    lines.append(f"Following: {', '.join(user.personalized_companies or [])}")
    lines.append("")
    for a in articles:
        lines.append(f"• {a.title}")
        if a.sentiment or a.impact:
            lines.append(f"  [{a.sentiment or '—'} · impact {a.impact or '—'}]")
        lines.append(f"  {a.url}")
        lines.append("")
    return "\n".join(lines)


def _send_whatsapp_stub(number: str, text: str) -> bool:
    # STUB: WhatsApp delivery needs a paid Twilio/Meta Cloud API account.
    # Wire it here later: twilio_client.messages.create(...). For now, log it.
    print(f"[whatsapp-stub] would send to {number}: {len(text)} chars "
          f"(WhatsApp delivery not yet enabled)")
    return False


def send_digest_for_user(session: Session, user: User) -> dict:
    """Build and send one user's digest. Returns a status dict."""
    if not user.digest_enabled:
        return {"email": user.email, "status": "disabled"}
    arts = _recent_company_articles(session, user.personalized_companies or [])
    text = build_digest_text(user, arts)
    subject = f"Signal digest — {len(arts)} stories on your companies"

    if user.digest_channel == "whatsapp" and user.whatsapp_number:
        ok = _send_whatsapp_stub(user.whatsapp_number, text)
        channel = "whatsapp"
    else:
        ok = emailer.send_email(user.email, subject, text)
        channel = "email"

    if ok:
        user.digest_last_sent_at = datetime.utcnow()
        session.add(user)
        session.commit()
    return {"email": user.email, "status": "sent" if ok else "failed",
            "channel": channel, "articles": len(arts)}


def run_daily_digests(session: Session) -> dict:
    """Send digests to every user who has it enabled. For a daily scheduler."""
    users = session.exec(select(User).where(User.digest_enabled == True)).all()  # noqa: E712
    results = [send_digest_for_user(session, u) for u in users]
    sent = sum(1 for r in results if r["status"] == "sent")
    print(f"[digest] processed {len(results)} user(s), {sent} sent")
    return {"processed": len(results), "sent": sent, "results": results}
