"""Sessions, role checks, catchment (village-level) access control, rate limiting and redacted audit logging."""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import Assignment, AuditLog, AuthSession, User, now

# ───────────────────────── phone numbers ─────────────────────────

COUNTRY_RULES = {
    "+91": re.compile(r"^[6-9]\d{9}$"),  # India mobile numbers
}


def normalise_phone(country_code: str, number: str) -> str:
    cc = country_code.strip()
    if not re.fullmatch(r"\+\d{1,3}", cc):
        raise HTTPException(422, "Country code must look like +91")
    digits = re.sub(r"\D", "", number)
    if cc == "+91" and len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    rule = COUNTRY_RULES.get(cc, re.compile(r"^\d{6,14}$"))
    if not rule.fullmatch(digits):
        raise HTTPException(422, "Enter a valid mobile number" + (" (10 digits starting with 6–9)" if cc == "+91" else ""))
    return cc + digits


def phone_hash(e164: str) -> str:
    return hmac.new(settings().secret_key.encode(), e164.encode(), hashlib.sha256).hexdigest()


def mask_phone(e164: str | None) -> str | None:
    return None if not e164 else e164[:3] + " ••••• " + e164[-3:]


# ───────────────────────── sessions ─────────────────────────


def issue_session(db: Session, user: User, user_agent: str | None) -> dict:
    refresh = secrets.token_urlsafe(48)
    s = AuthSession(user_id=user.id, refresh_hash=hashlib.sha256(refresh.encode()).hexdigest(), user_agent=(user_agent or "")[:200],
                    expires_at=now() + timedelta(days=settings().refresh_ttl_days))
    db.add(s)
    db.flush()
    user.last_login_at = now()
    return {"access_token": access_token(user, s.id), "refresh_token": refresh, "expires_in": settings().access_ttl_min * 60}


def access_token(user: User, sid: uuid.UUID) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=settings().access_ttl_min)
    return jwt.encode({"sub": str(user.id), "sid": str(sid), "role": user.role, "exp": exp, "typ": "access"}, settings().secret_key, algorithm="HS256")


def refresh_session(db: Session, refresh: str) -> dict:
    h = hashlib.sha256(refresh.encode()).hexdigest()
    s = db.scalar(select(AuthSession).where(AuthSession.refresh_hash == h))
    if not s or s.revoked_at or s.expires_at < now():
        raise HTTPException(401, "Session expired — sign in again")
    user = db.get(User, s.user_id)
    if not user or user.status == "disabled":
        raise HTTPException(401, "Account disabled")
    # rotate refresh token
    new_refresh = secrets.token_urlsafe(48)
    s.refresh_hash = hashlib.sha256(new_refresh.encode()).hexdigest()
    return {"access_token": access_token(user, s.id), "refresh_token": new_refresh, "expires_in": settings().access_ttl_min * 60}


def revoke_session(db: Session, sid: str):
    s = db.get(AuthSession, uuid.UUID(sid))
    if s and not s.revoked_at:
        s.revoked_at = now()


def decode_access(token: str) -> dict:
    try:
        claims = jwt.decode(token, settings().secret_key, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Session expired")
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid session")
    if claims.get("typ") != "access":
        raise HTTPException(401, "Invalid session")
    return claims


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise HTTPException(401, "Sign in required")
    claims = decode_access(auth.split(" ", 1)[1])
    s = db.get(AuthSession, uuid.UUID(claims["sid"]))
    if not s or s.revoked_at:
        raise HTTPException(401, "Session ended")
    user = db.get(User, uuid.UUID(claims["sub"]))
    if not user or user.status == "disabled":
        raise HTTPException(401, "Account disabled")
    request.state.user = user
    request.state.sid = claims["sid"]
    return user


def active_user(user: User = Depends(current_user)) -> User:
    if user.status != "active" or not user.role:
        raise HTTPException(403, "Your account is waiting for an administrator to assign your role and villages")
    return user


def require(*roles: str):
    def dep(user: User = Depends(active_user)) -> User:
        if user.role not in roles:
            raise HTTPException(403, "Your role cannot do this")
        return user

    return dep


# ───────────────────────── catchment ─────────────────────────


def village_ids(db: Session, user: User) -> set[uuid.UUID] | None:
    """Villages this user may see. None = all (administrator)."""
    if user.role == "admin":
        return None
    return set(db.scalars(select(Assignment.village_id).where(Assignment.user_id == user.id)))


def assert_village(db: Session, user: User, village_id: uuid.UUID):
    allowed = village_ids(db, user)
    if allowed is not None and village_id not in allowed:
        raise HTTPException(403, "This record is outside your assigned villages")


# ───────────────────────── rate limiting (per process) ─────────────────────────

_hits: dict[str, deque] = defaultdict(deque)


def rate_limited(key: str, limit: int, window_s: int = 60) -> bool:
    q = _hits[key]
    t = time.monotonic()
    while q and t - q[0] > window_s:
        q.popleft()
    if len(q) >= limit:
        return True
    q.append(t)
    return False


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for") if settings().trust_proxy else None
    return (fwd.split(",")[0].strip() if fwd else request.client.host if request.client else "unknown")[:64]


# ───────────────────────── audit ─────────────────────────

_REDACT = re.compile(r"(\+?\d[\d\s-]{8,}\d)")


def redact(v):
    if isinstance(v, str):
        return _REDACT.sub("[redacted-number]", v)[:300]
    if isinstance(v, dict):
        return {k: ("[redacted]" if k in {"name", "phone", "transcript", "rch_id", "body", "note", "address"} else redact(x)) for k, x in v.items()}
    if isinstance(v, list):
        return [redact(x) for x in v][:50]
    return v


def audit(db: Session, action: str, actor: User | None = None, entity: str | None = None, entity_id=None, request: Request | None = None, **detail):
    db.add(AuditLog(actor_id=actor.id if actor else None, action=action, entity=entity, entity_id=str(entity_id) if entity_id else None,
                    ip=client_ip(request) if request else None, detail=redact(detail)))
