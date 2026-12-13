"""OTP providers. Firebase Phone Auth (OTP sent by Firebase from the browser, ID token verified here),
Twilio Verify (OTP sent and checked by Twilio through this server), and a clearly labelled DEV provider for
local development and automated tests only (random code written to the server log; refused in production)."""
from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import timedelta

import httpx
from fastapi import HTTPException

from ..config import settings
from ..models import now

log = logging.getLogger("asha.otp")


class OtpError(HTTPException):
    pass


# ───────── Firebase ─────────
_fb_app = None


def firebase_verify(id_token: str) -> str:
    """Returns the verified E.164 phone number from a Firebase ID token."""
    global _fb_app
    s = settings()
    if not s.firebase_project_id:
        raise OtpError(503, "Firebase is not configured on the server (FIREBASE_PROJECT_ID)")
    try:
        import firebase_admin
        from firebase_admin import auth as fb_auth

        if _fb_app is None:
            _fb_app = firebase_admin.initialize_app(options={"projectId": s.firebase_project_id}, name="asha-vaani")
        claims = fb_auth.verify_id_token(id_token, app=_fb_app, check_revoked=False)
    except OtpError:
        raise
    except Exception as e:  # invalid / expired token, or Google certs unreachable
        log.warning("firebase token rejected: %s", e.__class__.__name__)
        raise OtpError(401, "Phone verification failed — request a new code")
    phone = claims.get("phone_number")
    if not phone:
        raise OtpError(401, "This sign-in did not verify a phone number")
    return phone


# ───────── Twilio Verify ─────────


def _twilio():
    s = settings()
    if not (s.twilio_account_sid and s.twilio_auth_token and s.twilio_verify_service_sid):
        raise OtpError(503, "Twilio Verify is not configured on the server")
    return s


def twilio_send(phone: str, client: httpx.Client | None = None):
    s = _twilio()
    c = client or httpx.Client(timeout=15)
    try:
        r = c.post(f"https://verify.twilio.com/v2/Services/{s.twilio_verify_service_sid}/Verifications",
                   auth=(s.twilio_account_sid, s.twilio_auth_token), data={"To": phone, "Channel": "sms"})
    except httpx.HTTPError:
        raise OtpError(504, "SMS provider unreachable — try again")
    if r.status_code >= 400:
        log.warning("twilio send failed %s", r.status_code)
        raise OtpError(502, "Could not send the code. Check the number or try later.")


def twilio_check(phone: str, code: str, client: httpx.Client | None = None) -> bool:
    s = _twilio()
    c = client or httpx.Client(timeout=15)
    try:
        r = c.post(f"https://verify.twilio.com/v2/Services/{s.twilio_verify_service_sid}/VerificationCheck",
                   auth=(s.twilio_account_sid, s.twilio_auth_token), data={"To": phone, "Code": code})
    except httpx.HTTPError:
        raise OtpError(504, "SMS provider unreachable — try again")
    if r.status_code == 404:
        return False  # expired or already used
    if r.status_code >= 400:
        raise OtpError(502, "Verification service error")
    return r.json().get("status") == "approved"


# ───────── DEV (local + tests only) ─────────


def dev_code() -> str:
    if settings().is_production:
        raise OtpError(403, "Development sign-in is disabled in production")
    return f"{secrets.randbelow(1_000_000):06d}"


def code_hash(code: str) -> str:
    return hashlib.sha256((settings().secret_key + code).encode()).hexdigest()


def expiry():
    return now() + timedelta(seconds=settings().otp_ttl_seconds)


# ───────── Supabase Auth (token exchange) ─────────
# The browser signs in with Supabase phone OTP; the server verifies the Supabase access token and issues its own session.
# Roles NEVER come from the token (user_metadata / app_metadata are ignored): they stay in our users table (no self-escalation).
_jwks_client = None


def supabase_verify(token: str) -> tuple[str, str | None]:
    """Returns (subject, E.164 phone or None) from a verified Supabase access token."""
    import jwt

    global _jwks_client
    s = settings()
    if not s.supabase_url:
        raise OtpError(503, "Supabase is not configured on the server (SUPABASE_URL)")
    issuer = s.supabase_url.rstrip("/") + "/auth/v1"
    try:
        alg = jwt.get_unverified_header(token).get("alg")
        if alg == "HS256":
            if not s.supabase_jwt_secret:
                raise OtpError(401, "Legacy HS256 Supabase tokens need SUPABASE_JWT_SECRET")
            key = s.supabase_jwt_secret
        elif alg in ("RS256", "ES256"):
            if _jwks_client is None:
                _jwks_client = jwt.PyJWKClient(issuer + "/.well-known/jwks.json", cache_keys=True, lifespan=600)
            key = _jwks_client.get_signing_key_from_jwt(token).key
        else:
            raise OtpError(401, "Unsupported token algorithm")
        claims = jwt.decode(token, key, algorithms=[alg], audience=s.supabase_jwt_audience, issuer=issuer,
                            options={"require": ["exp", "sub", "iss", "aud"]}, leeway=30)
    except OtpError:
        raise
    except Exception as e:  # bad signature, expired, wrong audience/issuer, JWKS unreachable
        log.warning("supabase token rejected: %s", e.__class__.__name__)
        raise OtpError(401, "Sign-in could not be verified — sign in again")
    phone = claims.get("phone") or None
    if phone and not str(phone).startswith("+"):
        phone = "+" + str(phone)  # Supabase stores phone without '+'
    return str(claims["sub"]), phone
