"""Email sending. In production, fills SMTP_* in config from your provider
(Gmail app password, SendGrid, Mailgun, AWS SES, etc.). In DEV (SMTP_HOST empty)
the OTP is printed to the server console so you can test without a mail server.

This module never hard-codes credentials; it reads them from config/env.
"""
import smtplib
from email.mime.text import MIMEText

from . import config


def send_otp_email(to_email: str, code: str) -> None:
    subject = "Your News Analyzer login code"
    body = (
        f"Your one-time login code is: {code}\n\n"
        f"It expires in {config.OTP_EXPIRE_MINUTES} minutes.\n"
        f"If you didn't request this, you can ignore this email."
    )

    # DEV fallback: no SMTP configured -> print to console.
    if not config.SMTP_HOST:
        print("=" * 60)
        print(f"[DEV OTP] To: {to_email}")
        print(f"[DEV OTP] Code: {code}  (expires in {config.OTP_EXPIRE_MINUTES}m)")
        print("=" * 60)
        return

    msg = MIMEText(body)
    msg["Subject"] = subject
    msg["From"] = config.SMTP_FROM
    msg["To"] = to_email

    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT) as server:
        server.starttls()
        if config.SMTP_USER:
            server.login(config.SMTP_USER, config.SMTP_PASSWORD)
        server.send_message(msg)


def send_email(to_email: str, subject: str, body: str) -> bool:
    """Generic email sender used by the daily digest. Returns True if sent (or
    printed in DEV). Never raises — digest sending should not crash the app."""
    if not config.SMTP_HOST:
        print("=" * 60)
        print(f"[DEV EMAIL] To: {to_email}")
        print(f"[DEV EMAIL] Subject: {subject}")
        print(f"[DEV EMAIL] Body:\n{body[:500]}")
        print("=" * 60)
        return True
    try:
        msg = MIMEText(body, "plain", "utf-8")
        msg["Subject"] = subject
        msg["From"] = config.SMTP_FROM
        msg["To"] = to_email
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT) as server:
            server.starttls()
            if config.SMTP_USER:
                server.login(config.SMTP_USER, config.SMTP_PASSWORD)
            server.send_message(msg)
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[email] send failed to {to_email}: {exc}")
        return False
