import uuid
from datetime import datetime, timezone

from conftest import H


def test_consent_required(client, world):
    r = client.post("/api/patients", headers=H(world.asha), json={"household_id": world.household["id"], "name": "No Consent", "consent_care_records": False})
    assert r.status_code == 422


def test_duplicate_prevention(client, world):
    body = {"household_id": world.household["id"], "name": "sita  KUMARI", "birth_year": 1999, "consent_care_records": True}
    r = client.post("/api/patients", headers=H(world.asha), json=body)
    assert r.status_code == 409 and r.json()["detail"]["existing"]["name"] == "Sita Kumari"
    assert client.post("/api/patients", headers=H(world.asha), json={**body, "allow_duplicate": True}).status_code == 201


def test_search_and_optimistic_concurrency(client, world):
    res = client.get("/api/patients", headers=H(world.asha), params={"q": "sita"}).json()
    assert any(p["id"] == world.patient["id"] for p in res)
    p = client.get(f"/api/patients/{world.patient['id']}", headers=H(world.asha)).json()
    r = client.patch(f"/api/patients/{p['id']}", headers=H(world.asha), json={"version": p["version"], "relation": "self"})
    assert r.status_code == 200
    r = client.patch(f"/api/patients/{p['id']}", headers=H(world.asha), json={"version": p["version"], "relation": "stale"})
    assert r.status_code == 409


def test_household_location(client, world):
    r = client.post(f"/api/households/{world.household['id']}/location", headers=H(world.asha),
                    json={"lat": 25.6, "lng": 85.1, "accuracy_m": 12, "source": "gps", "captured_at": datetime.now(timezone.utc).isoformat()})
    assert r.status_code == 200
    loc = r.json()["location"]
    assert loc["accuracy_m"] == 12 and loc["source"] == "gps"
    assert client.post(f"/api/households/{world.household['id']}/location", headers=H(world.asha_b), json={"lat": 1, "lng": 1}).status_code in (403, 404)


def visit(world, bp="120/80", symptoms=(), confirmed=True, when=None):
    s, d = bp.split("/")
    fields = [{"field": "bp", "value": {"systolic": int(s), "diastolic": int(d)}, "evidence_span": f"BP {bp}"}, {"field": "gestational_month", "value": 7}]
    fields += [{"field": "symptom", "value": x} for x in symptoms]
    return {"client_uuid": str(uuid.uuid4()), "patient_id": world.patient["id"], "programme": "ANC", "visited_at": when or datetime.now(timezone.utc).isoformat(),
            "fields": fields, "confirmed": confirmed}


def test_visit_requires_confirmation_and_plausible_values(client, world):
    assert client.post("/api/visits", headers=H(world.asha), json=visit(world, confirmed=False)).status_code == 422
    assert client.post("/api/visits", headers=H(world.asha), json=visit(world, bp="400/80")).status_code == 422
    assert client.post("/api/visits", headers=H(world.asha), json=visit(world, bp="80/120")).status_code == 422
    naive = visit(world, when="2026-01-05T10:00:00")  # naive timestamps are accepted as UTC
    assert client.post("/api/visits", headers=H(world.asha), json=naive).status_code == 200


def test_red_visit_alert_explains_rule_and_source_and_notifies_anm(client, world):
    before = len(client.get("/api/notifications", headers=H(world.anm)).json())
    r = client.post("/api/visits", headers=H(world.asha), json=visit(world, bp="164/112", symptoms=["severe_headache"]))
    assert r.status_code == 200, r.text
    v = r.json()["visit"]
    assert v["risk"]["level"] == "red"
    m = v["risk"]["matched"][0]
    assert m["observation"] and m["source"]["title"] and m["reason"]
    world.red_visit = v
    items = client.get("/api/notifications", headers=H(world.anm)).json()
    assert len(items) == before + 1 and items[0]["kind"] == "visit_flagged"


def test_visit_idempotent(client, world):
    body = visit(world)
    a = client.post("/api/visits", headers=H(world.asha), json=body).json()
    b = client.post("/api/visits", headers=H(world.asha), json=body).json()
    assert a["created"] and not b["created"] and a["visit"]["id"] == b["visit"]["id"]


def test_anm_reviews_flagged_visit(client, world):
    assert client.post(f"/api/visits/{world.red_visit['id']}/review", headers=H(world.anm), json={"action": "visit_today", "note": "going"}).status_code == 200
    flagged = client.get("/api/visits", headers=H(world.anm), params={"flagged": True}).json()
    assert any(v["id"] == world.red_visit["id"] for v in flagged)
    assert client.post(f"/api/visits/{world.red_visit['id']}/review", headers=H(world.asha), json={"action": "visit_today"}).status_code == 403
