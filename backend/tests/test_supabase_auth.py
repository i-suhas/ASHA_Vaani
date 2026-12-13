"""Supabase Auth adapter: token exchange with issuer/audience/expiry checks, subject linking, no role escalation."""
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.config import settings
from app.services import otp
from conftest import new_phone

URL = "https://demo-project.supabase.co"
SECRET = "test-supabase-jwt-secret-at-least-32-chars!!"


@pytest.fixture
def supa(monkeypatch):
    s = settings()
    monkeypatch.setattr(s, "auth_provider", "supabase")
    monkeypatch.setattr(s, "supabase_url", URL)
    monkeypatch.setattr(s, "supabase_jwt_secret", SECRET)
    return s


def tok(sub="sub-1", phone=None, aud="authenticated", iss=URL + "/auth/v1", exp=600, key=SECRET, alg="HS256", **extra):
    claims = {"sub": sub, "aud": aud, "iss": iss, "exp": int(time.time()) + exp, "role": "authenticated", **extra}
    if phone:
        claims["phone"] = phone.lstrip("+")
    return jwt.encode(claims, key, algorithm=alg, headers={"kid": "k1"} if alg != "HS256" else None)


def verify(client, token):
    return client.post("/api/auth/otp/verify", json={"supabase_access_token": token})


def test_exchange_creates_pending_user_and_ignores_role_claims(client, supa):
    ph = "+91" + new_phone()
    r = verify(client, tok(sub="s-new", phone=ph, app_metadata={"role": "admin"}, user_metadata={"role": "admin"}))
    assert r.status_code == 200, r.text
    u = r.json()["user"]
    assert u["role"] is None and u["status"] == "pending"  # token claims never grant a role
    # same subject again → same account
    assert verify(client, tok(sub="s-new", phone=ph)).json()["user"]["id"] == u["id"]


def test_rejects_bad_audience_issuer_expiry_signature(client, supa):
    ph = "+91" + new_phone()
    assert verify(client, tok(phone=ph, aud="anon")).status_code == 401
    assert verify(client, tok(phone=ph, iss="https://evil.example/auth/v1")).status_code == 401
    assert verify(client, tok(phone=ph, exp=-120)).status_code == 401
    assert verify(client, tok(phone=ph, key="wrong-secret-wrong-secret-wrong-secret!")).status_code == 401
    assert verify(client, tok(phone=ph, alg="HS512")).status_code == 401
    assert client.post("/api/auth/otp/verify", json={}).status_code == 422


def test_phone_linked_to_other_subject_is_refused(client, supa):
    ph = "+91" + new_phone()
    assert verify(client, tok(sub="s-a", phone=ph)).status_code == 200
    assert verify(client, tok(sub="s-b", phone=ph)).status_code == 409


def test_token_without_phone_needs_existing_link(client, supa):
    assert verify(client, tok(sub="never-seen")).status_code == 401


def test_jwks_rs256_path(client, supa, monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    class FakeJWKS:
        def get_signing_key_from_jwt(self, t):
            return type("K", (), {"key": key.public_key()})()

    monkeypatch.setattr(otp, "_jwks_client", FakeJWKS())
    ph = "+91" + new_phone()
    assert verify(client, tok(sub="s-rs", phone=ph, key=key, alg="RS256")).status_code == 200
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert verify(client, tok(sub="s-rs2", phone="+91" + new_phone(), key=other, alg="RS256")).status_code == 401


def test_not_configured_is_503(client, supa, monkeypatch):
    monkeypatch.setattr(supa, "supabase_url", "")
    assert verify(client, tok(phone="+91" + new_phone())).status_code == 503
