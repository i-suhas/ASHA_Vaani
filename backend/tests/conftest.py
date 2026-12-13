"""Tests run against a real PostgreSQL database (default asha_vaani_test) migrated with Alembic.
External services (Sarvam, OSM, Firebase, LLM) are replaced by recorded-shape mock transports — those tests prove
our request/response handling, NOT that the live service works."""
import os
import subprocess
import sys
import uuid
from pathlib import Path

from cryptography.fernet import Fernet

os.environ.update({
    "ENV": "test",
    "DATABASE_URL": os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://asha:asha@localhost:5432/asha_vaani_test"),
    "SECRET_KEY": "test-secret-key-0123456789-abcdefghijkl",
    "FIELD_ENCRYPTION_KEY": Fernet.generate_key().decode(),
    "AUTH_PROVIDER": "dev",
    "BOOTSTRAP_ADMIN_PHONES": "+919000000001",
    "OTP_MAX_REQUESTS_PER_HOUR": "1000",
    "OTP_RESEND_SECONDS": "0",
    "EMBEDDINGS_PROVIDER": "none",
    "LLM_API_KEY": "",
    "SARVAM_API_KEY": "",
    "DATA_PROCESSING_APPROVED": "false",
    "RATE_LIMIT_PER_MINUTE": "100000",
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session", autouse=True)
def database():
    eng = create_engine(os.environ["DATABASE_URL"])
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    eng.dispose()
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True, env=os.environ.copy())
    yield


@pytest.fixture(scope="session")
def client(database):
    from app.main import app

    with TestClient(app) as c:
        yield c


_n = [100]


def new_phone() -> str:
    _n[0] += 1
    return f"98{_n[0]:08d}"


def login(client, phone: str) -> dict:
    r = client.post("/api/auth/otp/request", json={"phone": phone})
    assert r.status_code == 200, r.text
    code = r.json()["dev_code"]
    r = client.post("/api/auth/otp/verify", json={"phone": phone, "code": code})
    assert r.status_code == 200, r.text
    return r.json()


def H(tokens: dict) -> dict:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


class World:
    """Admin, two villages, an ANM + ASHA in village A, an ASHA in village B, one synthetic patient in A."""


@pytest.fixture(scope="session")
def world(client):
    w = World()
    w.admin = login(client, "9000000001")
    assert w.admin["user"]["role"] == "admin"
    w.va = client.post("/api/admin/villages", headers=H(w.admin), json={"name": f"Alpha {uuid.uuid4().hex[:4]}", "district": "D1", "state": "Bihar"}).json()
    w.vb = client.post("/api/admin/villages", headers=H(w.admin), json={"name": f"Beta {uuid.uuid4().hex[:4]}", "district": "D2", "state": "Kerala"}).json()

    def member(role, village, supervisor=None):
        t = login(client, new_phone())
        assert t["user"]["status"] == "pending" and t["user"]["role"] is None
        body = {"role": role, "village_ids": [village["id"]], "name": f"Test {role}"}
        if supervisor:
            body["supervisor_id"] = supervisor
        r = client.patch(f"/api/admin/users/{t['user']['id']}", headers=H(w.admin), json=body)
        assert r.status_code == 200, r.text
        return t

    w.anm = member("anm", w.va)
    w.asha = member("asha", w.va, w.anm["user"]["id"])
    w.asha_b = member("asha", w.vb)
    h = client.post("/api/households", headers=H(w.asha), json={"village_id": w.va["id"], "head_name": "Synthetic Head", "house_no": "1"}).json()
    w.household = h
    r = client.post("/api/patients", headers=H(w.asha), json={"household_id": h["id"], "name": "Sita Kumari", "aliases": ["Sita"], "sex": "F", "birth_year": 1999,
                                                                 "programmes": ["ANC"], "consent_care_records": True, "phone": "9123456780"})
    assert r.status_code == 201, r.text
    w.patient = r.json()
    return w
