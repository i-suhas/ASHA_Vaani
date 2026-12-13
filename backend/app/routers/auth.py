from __future__ import annotations

import hmac
import logging
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import OtpChallenge, User, now
from ..security import (
    audit,
    client_ip,
    current_user,
    issue_session,
    normalise_phone,
    phone_hash,
    rate_limited,
    refresh_session,
    revoke_session,
)
from ..services import otp
from .common import user_out

router = APIRouter(prefix="/api/auth", tags=["auth"])
log = logging.getLogger("asha.auth")


@router.get("/config")
def auth_config():
    """Public, non-secret configuration the PWA needs to render the sign-in screen."""
    s = settings()
    return {
        "provider": s.auth_provider,
        "dev_mode": s.auth_provider == "dev",
        "demo_logins": [demo_login_out(k, v) for k, v in sorted(DEMO_LOGINS.items())]
        if s.auth_provider == "dev" and s.env != "production"
        else [],
        "resend_seconds": s.otp_resend_seconds,
        "otp_ttl_seconds": s.otp_ttl_seconds,
        "country_codes": [{"code": "+91", "label": "India (+91)"}, {"code": "+977", "label": "Nepal (+977)"}, {"code": "+880", "label": "Bangladesh (+880)"}],
        "firebase": {"apiKey": s.firebase_web_api_key, "authDomain": s.firebase_auth_domain, "projectId": s.firebase_project_id, "appId": s.firebase_app_id}
        if s.auth_provider == "firebase"
        else None,
    }


class OtpRequestIn(BaseModel):
    country_code: str = "+91"
    phone: str = Field(min_length=6, max_length=20)


# Fixed demo accounts for the demo/hackathon environment (ENV=development/demo, AUTH_PROVIDER=dev).
# One login ID per role with a shared role PIN — never available in production, where real phone + OTP is used.
DEMO_LOGINS: dict[str, dict] = {
    "ASHA-LKO-017": {"role": "asha", "label": "Savitri (Lucknow, UP)", "phone": "9800000002", "pin": "1111"},
    "ANM-LKO-005": {"role": "anm", "label": "Nirmala (Lucknow, UP)", "phone": "9800000003", "pin": "2222"},
    "ADM-LKO-001": {"role": "admin", "label": "Block admin (Lucknow, UP)", "phone": "9800000001", "pin": "3333"},
}


def demo_login_out(login_id: str, v: dict) -> dict:
    return {"login_id": login_id, "label": v["label"], "role": v["role"]}


class DemoLoginIn(BaseModel):
    login_id: str = Field(min_length=4, max_length=40)
    pin: str = Field(pattern=r"^\d{4,8}$")


@router.post("/demo/login")
def demo_login(body: DemoLoginIn, request: Request, db: Session = Depends(get_db)):
    """One-tap demo sign-in: fixed demo ID + shared role PIN, only in the demo environment (synthetic data)."""
    s = settings()
    if s.env == "production" or s.auth_provider != "dev":
        raise HTTPException(403, "Demo sign-in is only available in the demo environment")
    if rate_limited(f"demologin:{client_ip(request)}", 30):
        raise HTTPException(429, "Too many attempts. Wait a minute and try again.")
    info = DEMO_LOGINS.get(body.login_id.strip().upper())
    if not info or not hmac.compare_digest(info["pin"], body.pin):
        audit(db, "otp_failed", request=request)
        raise HTTPException(401, "Wrong demo ID or PIN. Check the PIN shown on the sign-in screen.")
    phone = normalise_phone("+91", info["phone"])
    user = db.scalar(select(User).where(User.phone_hash == phone_hash(phone)))
    if not user or user.status == "disabled":
        raise HTTPException(500, "Demo users are not seeded yet. Run: python -m app.cli seed-demo …")
    user.name = info["label"]  # keep the display name in step with the demo roster
    tokens = issue_session(db, user, request.headers.get("user-agent"))
    audit(db, "login", user, request=request)
    return {**tokens, "user": user_out(db, user)}


def _rate_check(db: Session, ph: str, ip: str):
    s = settings()
    hour_ago = now() - timedelta(hours=1)
    n_phone = db.scalar(select(func.count()).select_from(OtpChallenge).where(OtpChallenge.phone_hash == ph, OtpChallenge.created_at > hour_ago))
    n_ip = db.scalar(select(func.count()).select_from(OtpChallenge).where(OtpChallenge.ip == ip, OtpChallenge.created_at > hour_ago))
    if n_phone >= s.otp_max_requests_per_hour or n_ip >= s.otp_max_requests_per_hour * 4:
        raise HTTPException(429, "Too many code requests. Try again in an hour.")
    last = db.scalar(select(OtpChallenge).where(OtpChallenge.phone_hash == ph).order_by(OtpChallenge.created_at.desc()).limit(1))
    if last and (now() - last.created_at).total_seconds() < s.otp_resend_seconds:
        wait = int(s.otp_resend_seconds - (now() - last.created_at).total_seconds())
        raise HTTPException(429, f"Wait {wait} s before requesting another code")


@router.post("/otp/request")
def otp_request(body: OtpRequestIn, request: Request, db: Session = Depends(get_db)):
    s = settings()
    phone = normalise_phone(body.country_code, body.phone)
    ph, ip = phone_hash(phone), client_ip(request)
    _rate_check(db, ph, ip)
    ch = OtpChallenge(phone_hash=ph, ip=ip, provider=s.auth_provider, expires_at=otp.expiry())
    out: dict = {"provider": s.auth_provider, "phone": phone, "resend_in": s.otp_resend_seconds, "expires_in": s.otp_ttl_seconds}
    if s.auth_provider in ("firebase", "supabase"):
        out["client_side"] = True  # the browser asks Firebase / Supabase to send the SMS
    elif s.auth_provider == "twilio":
        otp.twilio_send(phone)
    elif s.auth_provider == "dev":
        code = otp.dev_code()
        ch.code_hash = otp.code_hash(code)
        log.warning("DEV SIGN-IN CODE for %s••%s: %s (development mode only)", phone[:3], phone[-2:], code)
        if s.env in ("development", "test", "demo"):
            out["dev_code"] = code  # shown on screen only in development/test/demo (synthetic data), clearly labelled
    else:
        raise HTTPException(500, "Unknown AUTH_PROVIDER")
    db.add(ch)
    audit(db, "otp_request", request=request, provider=s.auth_provider)
    return out


class OtpVerifyIn(BaseModel):
    country_code: str = "+91"
    phone: str | None = None
    code: str | None = Field(default=None, pattern=r"^\d{4,8}$")
    firebase_id_token: str | None = None
    supabase_access_token: str | None = Field(default=None, max_length=8000)


@router.post("/otp/verify")
def otp_verify(body: OtpVerifyIn, request: Request, db: Session = Depends(get_db)):
    s = settings()
    if s.auth_provider == "firebase":
        if not body.firebase_id_token:
            raise HTTPException(422, "firebase_id_token required")
        phone = otp.firebase_verify(body.firebase_id_token)
    elif s.auth_provider == "supabase":
        if not body.supabase_access_token:
            raise HTTPException(422, "supabase_access_token required")
        subject, phone = otp.supabase_verify(body.supabase_access_token)
        linked = db.scalar(select(User).where(User.auth_subject == subject))
        if linked:
            phone = linked.phone or phone
        if not phone:
            raise HTTPException(401, "This sign-in did not verify a phone number")
    else:
        if not body.phone or not body.code:
            raise HTTPException(422, "phone and code required")
        phone = normalise_phone(body.country_code, body.phone)
        ph = phone_hash(phone)
        ch = db.scalar(select(OtpChallenge).where(OtpChallenge.phone_hash == ph, OtpChallenge.verified_at.is_(None)).order_by(OtpChallenge.created_at.desc()).limit(1))
        if not ch or ch.expires_at < now():
            raise HTTPException(401, "The code has expired. Request a new one.")
        if ch.attempts >= s.otp_max_verify_attempts:
            raise HTTPException(429, "Too many wrong attempts. Request a new code.")
        ch.attempts += 1
        ok = otp.twilio_check(phone, body.code) if s.auth_provider == "twilio" else hmac.compare_digest(ch.code_hash or "", otp.code_hash(body.code))
        if not ok:
            audit(db, "otp_failed", request=request)
            db.commit()
            raise HTTPException(401, "Wrong code")
        ch.verified_at = now()

    ph = phone_hash(phone)
    user = db.scalar(select(User).where(User.phone_hash == ph))
    if not user:
        boot = {p.strip() for p in s.bootstrap_admin_phones.split(",") if p.strip()}
        user = User(phone_hash=ph, phone=phone, role="admin" if phone in boot else None, status="active" if phone in boot else "pending")
        db.add(user)
        db.flush()
        audit(db, "user_created", user, "user", user.id, request, role=user.role)
    if s.auth_provider == "supabase":
        if user.auth_subject and user.auth_subject != subject:
            raise HTTPException(409, "This phone number is linked to a different sign-in account")
        user.auth_subject = subject
    if user.status == "disabled":
        raise HTTPException(403, "This account is disabled")
    tokens = issue_session(db, user, request.headers.get("user-agent"))
    audit(db, "login", user, request=request)
    return {**tokens, "user": user_out(db, user)}


class RefreshIn(BaseModel):
    refresh_token: str


@router.post("/refresh")
def refresh(body: RefreshIn, db: Session = Depends(get_db)):
    return refresh_session(db, body.refresh_token)


@router.post("/logout")
def logout(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    revoke_session(db, request.state.sid)
    audit(db, "logout", user, request=request)
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return user_out(db, user)


class MeIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    preferred_lang: str | None = Field(default=None, pattern="^(hi|kn|te|mr|en)$")
    preferred_locale: str | None = Field(default=None, max_length=35, description="BCP-47 tag, or 'auto' for location-based")


@router.patch("/me")
def update_me(body: MeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.name:
        user.name = body.name.strip()
    if body.preferred_lang:
        user.preferred_lang = body.preferred_lang
    if body.preferred_locale is not None:
        from ..services.languages import canonical_locale, valid_locale

        if body.preferred_locale == "auto":
            user.preferred_locale = None
        elif valid_locale(body.preferred_locale):
            user.preferred_locale = canonical_locale(body.preferred_locale)
        else:
            raise HTTPException(422, "Not a valid language tag. Use a BCP-47 tag such as kn-IN, ta-IN or hi-IN.")
    return user_out(db, user)
