from conftest import H, login, new_phone


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["database"] and r.json()["pgvector"]


def test_dev_otp_is_random_and_wrong_code_rejected(client):
    p = new_phone()
    a = client.post("/api/auth/otp/request", json={"phone": p}).json()["dev_code"]
    b = client.post("/api/auth/otp/request", json={"phone": p}).json()["dev_code"]
    assert a.isdigit() and len(a) == 6
    wrong = "000000" if b != "000000" else "111111"
    r = client.post("/api/auth/otp/verify", json={"phone": p, "code": wrong})
    assert r.status_code == 401


def test_invalid_indian_number(client):
    assert client.post("/api/auth/otp/request", json={"phone": "12345"}).status_code == 422
    assert client.post("/api/auth/otp/request", json={"phone": "5123456789"}).status_code == 422


def test_verify_attempt_limit(client):
    from app.config import settings

    p = new_phone()
    client.post("/api/auth/otp/request", json={"phone": p})
    for _ in range(settings().otp_max_verify_attempts):
        client.post("/api/auth/otp/verify", json={"phone": p, "code": "999999"})
    assert client.post("/api/auth/otp/verify", json={"phone": p, "code": "999999"}).status_code == 429


def test_otp_request_rate_limit(client):
    from app.config import settings

    s = settings()
    old = s.otp_max_requests_per_hour
    s.otp_max_requests_per_hour = 2
    try:
        p = new_phone()
        assert client.post("/api/auth/otp/request", json={"phone": p}).status_code == 200
        assert client.post("/api/auth/otp/request", json={"phone": p}).status_code == 200
        assert client.post("/api/auth/otp/request", json={"phone": p}).status_code == 429
    finally:
        s.otp_max_requests_per_hour = old


def test_resend_wait(client):
    from app.config import settings

    s = settings()
    s.otp_resend_seconds = 30
    try:
        p = new_phone()
        client.post("/api/auth/otp/request", json={"phone": p})
        r = client.post("/api/auth/otp/request", json={"phone": p})
        assert r.status_code == 429 and "Wait" in r.json()["detail"]
    finally:
        s.otp_resend_seconds = 0


def test_new_user_is_pending_and_cannot_choose_role(client):
    t = login(client, new_phone())
    assert t["user"]["role"] is None and t["user"]["status"] == "pending"
    assert client.get("/api/auth/me", headers=H(t)).status_code == 200
    assert client.get("/api/patients", headers=H(t)).status_code == 403
    # role is not a field the user can set
    r = client.patch("/api/auth/me", headers=H(t), json={"name": "Me", "role": "admin"})
    assert r.status_code == 200 and r.json()["role"] is None


def test_no_token_and_wrong_role(client, world):
    assert client.get("/api/patients").status_code == 401
    assert client.get("/api/admin/users", headers=H(world.asha)).status_code == 403
    assert client.get("/api/anm/dashboard", headers=H(world.asha)).status_code == 403


def test_refresh_rotates_and_logout_revokes(client):
    t = login(client, new_phone())
    r = client.post("/api/auth/refresh", json={"refresh_token": t["refresh_token"]})
    assert r.status_code == 200
    t2 = r.json()
    assert client.post("/api/auth/refresh", json={"refresh_token": t["refresh_token"]}).status_code == 401  # single use
    assert client.post("/api/auth/logout", headers=H(t2)).status_code == 200
    assert client.get("/api/auth/me", headers=H(t2)).status_code == 401


def test_catchment_isolation(client, world):
    pid = world.patient["id"]
    assert client.get(f"/api/patients/{pid}", headers=H(world.asha)).status_code == 200
    assert client.get(f"/api/patients/{pid}", headers=H(world.asha_b)).status_code in (403, 404)
    names = [p["name"] for p in client.get("/api/patients", headers=H(world.asha_b)).json()]
    assert "Sita Kumari" not in names


def test_phone_is_encrypted_at_rest_and_masked_in_lists(client, world):
    from sqlalchemy import text

    from app.db import engine

    with engine().connect() as c:
        raw = c.execute(text("SELECT phone FROM patients WHERE name='Sita Kumari'")).scalar()
    assert raw.startswith("enc:") and "9123456780" not in raw
    listed = [p for p in client.get("/api/patients", headers=H(world.asha)).json() if p["name"] == "Sita Kumari"][0]
    assert "9123456780" not in str(listed)


def test_audit_log_redacts(client, world):
    from sqlalchemy import text

    from app.db import engine

    with engine().connect() as c:
        rows = c.execute(text("SELECT detail::text FROM audit_logs")).scalars().all()
    assert rows and not any("9123456780" in (r or "") for r in rows)


def test_x_forwarded_for_not_trusted_by_default(client):
    from app.config import settings

    assert settings().trust_proxy is False


def test_rate_limit_is_per_session_not_per_ip(client):
    from app.config import settings
    from app.security import _hits

    s = settings()
    old = s.rate_limit_per_minute
    s.rate_limit_per_minute = 5
    _hits.clear()
    try:
        a, b = login(client, new_phone()), login(client, new_phone())
        codes_a = [client.get("/api/auth/me", headers=H(a)).status_code for _ in range(6)]
        assert codes_a[-1] == 429 and codes_a[0] == 200
        assert client.get("/api/auth/me", headers=H(b)).status_code == 200  # same IP, other session unaffected
    finally:
        s.rate_limit_per_minute = old
        _hits.clear()
