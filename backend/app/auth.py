"""Passwordless email-OTP authentication.

Flow:
  1. POST /api/auth/request-otp {email}  -> generates a code, emails it,
     stores only its hash with an expiry.
  2. POST /api/auth/verify-otp {email, code} -> checks hash + expiry + attempts,
     creates the user on first successful login, returns a JWT.

Security:
  - OTP codes are hashed (bcrypt) at rest; plaintext only exists in the email.
  - Codes expire and have an attempt cap to resist brute force.
  - JWTs are signed with config.JWT_SECRET (set a strong value in env).
  - Accounts are created only when a real person verifies an OTP.
"""
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlmodel import Session, select

from . import config
from .db import get_session
from .emailer import send_otp_email
from .models import OtpCode, User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/auth/verify-otp", auto_error=True)


# ── OTP helpers ──────────────────────────────────────────────────────────────
def _generate_code() -> str:
    # numeric code, zero-padded to OTP_LENGTH
    upper = 10 ** config.OTP_LENGTH
    return str(secrets.randbelow(upper)).zfill(config.OTP_LENGTH)


def _hash_code(code: str) -> str:
    return bcrypt.hashpw(code.encode(), bcrypt.gensalt()).decode()


def _check_code(code: str, code_hash: str) -> bool:
    try:
        return bcrypt.checkpw(code.encode(), code_hash.encode())
    except (ValueError, AttributeError):
        return False


def issue_otp(session: Session, email: str) -> None:
    """Create + email a fresh OTP, invalidating any prior unconsumed codes."""
    email = email.strip().lower()
    # invalidate old codes for this email
    old = session.exec(
        select(OtpCode).where(OtpCode.email == email, OtpCode.consumed == False)  # noqa: E712
    ).all()
    for o in old:
        o.consumed = True
        session.add(o)

    code = _generate_code()
    rec = OtpCode(
        email=email,
        code_hash=_hash_code(code),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=config.OTP_EXPIRE_MINUTES),
    )
    session.add(rec)
    session.commit()
    send_otp_email(email, code)


def verify_otp(session: Session, email: str, code: str) -> User:
    """Validate a code; on success return (creating if needed) the User."""
    email = email.strip().lower()
    rec = session.exec(
        select(OtpCode)
        .where(OtpCode.email == email, OtpCode.consumed == False)  # noqa: E712
        .order_by(OtpCode.created_at.desc())
    ).first()

    if rec is None:
        raise HTTPException(status_code=400, detail="Request a code first")

    now = datetime.now(timezone.utc)
    expires = rec.expires_at if rec.expires_at.tzinfo else rec.expires_at.replace(tzinfo=timezone.utc)
    if now > expires:
        raise HTTPException(status_code=400, detail="Code expired — request a new one")
    if rec.attempts >= config.OTP_MAX_ATTEMPTS:
        raise HTTPException(status_code=429, detail="Too many attempts — request a new code")

    if not _check_code(code, rec.code_hash):
        rec.attempts += 1
        session.add(rec)
        session.commit()
        raise HTTPException(status_code=400, detail="Incorrect code")

    rec.consumed = True
    session.add(rec)

    user = session.exec(select(User).where(User.email == email)).first()
    if user is None:
        user = User(email=email, plan=config.DEFAULT_PLAN, is_verified=True)
    user.is_verified = True
    user.last_login_at = now
    # Auto-promote configured admin emails (and give them the top plan so no
    # plan-gating ever blocks an admin action).
    if email in config.ADMIN_EMAILS:
        user.is_admin = True
        user.plan = "max"
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


# ── JWT ──────────────────────────────────────────────────────────────────────
def create_access_token(subject: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=config.ACCESS_TOKEN_EXPIRE_MINUTES
    )
    return jwt.encode({"sub": subject, "exp": expire},
                      config.JWT_SECRET, algorithm=config.JWT_ALGORITHM)


def decode_token(token: str):
    try:
        payload = jwt.decode(token, config.JWT_SECRET, algorithms=[config.JWT_ALGORITHM])
        return payload.get("sub")
    except jwt.PyJWTError:
        return None


def get_current_user(token: str = Depends(oauth2_scheme),
                     session: Session = Depends(get_session)) -> User:
    cred_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    email = decode_token(token)
    if not email:
        raise cred_exc
    user = session.exec(select(User).where(User.email == email)).first()
    if user is None or not user.is_active:
        raise cred_exc
    return user


def require_admin(current: User = Depends(get_current_user)) -> User:
    """Dependency that allows only admin accounts through. Used to gate every
    admin-dashboard endpoint (Pull News, Run Analysis, user management, etc.)."""
    if not current.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return current


# ── plan helpers ─────────────────────────────────────────────────────────────
def plan_of(user: User) -> dict:
    return config.PLANS.get(user.plan, config.PLANS[config.DEFAULT_PLAN])


def plan_limit(user: User) -> int:
    return plan_of(user)["analyze_limit"]


def allowed_categories(user: User):
    return plan_of(user)["categories"]
