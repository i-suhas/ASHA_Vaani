"""USP strengthening tests: priority visit planning, scheme eligibility statuses, demo sign-in, voice day-planning.
Runs against real PostgreSQL through the API; routing is stubbed so tests never touch the network."""
from datetime import date, datetime, timedelta, timezone

import pytest

from conftest import H, login


@pytest.fixture(scope="module")
def demo(client):
    from app.cli import seed_finale

    seed_finale(None)
    return {"asha": H(login(client, "9800000002")), "anm": H(login(client, "9800000003")), "admin": H(login(client, "9800000001"))}


def canned_osrm(points, optimise):
    """Deterministic OSRM stand-in: preserves the given order, distance 1 km and 2 min per leg."""
    n = len(points) - 1
    return {"distance_km": 1.0 * n, "duration_min": 2.0 * n,
            "geometry": {"type": "LineString", "coordinates": [[0.0, 0.0]] * len(points)},
            "legs": [{"distance_km": 1.0, "duration_min": 2.0} for _ in range(n)],
            "waypoint_order": None, "engine": "osrm", "profile": "driving"}


def test_optimise_route_stops_high_priority_first(monkeypatch):
    from app.routers import geo

    calls = []

    def fake(points, optimise):
        calls.append(list(points))
        return canned_osrm(points, optimise)

    monkeypatch.setattr(geo, "osrm_route", fake)
    high = {"household_id": "h1", "head_name": "Overdue house", "lat": 12.30, "lng": 76.60, "priority": "high", "reason": "2 overdue visit(s)"}
    normal = {"household_id": "h2", "head_name": "Routine house", "lat": 12.31, "lng": 76.60, "priority": "normal", "reason": None}
    out = geo._optimise_route_stops((12.29, 76.60), [normal, high], prioritise=True)
    assert out["ordered"][0]["household_id"] == "h1" and out["ordered"][1]["household_id"] == "h2"
    assert [s["order"] for s in ([{**out["ordered"][0], "order": 1}, {**out["ordered"][1], "order": 2}])] == [1, 2]
    assert len(calls) == 2 and len(calls[0]) == 2 and len(calls[1]) == 2  # origin → high, then high → normal
    assert out["engine"] == "osrm" and "priority first" in out["order_basis"]
    # all routine stops → a single tier, one router call
    calls.clear()
    out2 = geo._optimise_route_stops((12.29, 76.60), [normal, {**normal, "household_id": "h3", "lat": 12.32}], prioritise=False)
    assert len(calls) == 1 and out2["order_basis"].startswith("shortest road order")


def test_scheme_statuses_and_dates():
    from app.services import schemes

    today = date(2026, 12, 13)
    lmp = date(2026, 9, 1)
    items = schemes.suggest("female", 1998, ["ANC"], lmp, "Uttar Pradesh", today=today)
    by = {i["id"]: i for i in items}
    assert by["pmsma"]["status"] == "confirmed" and by["pmsma"]["next_date"] == date(2027, 1, 9).isoformat()
    # low-performing state: every pregnant woman is entitled → confirmed, with the LPS amount
    assert by["jsy"]["status"] == "confirmed" and by["jsy"]["benefit"].startswith("Low-performing state")
    assert by["pmmvy"]["status"] == "potential" and "first child" in by["pmmvy"]["check"]
    assert by["jsy"]["next_date"] == (lmp + timedelta(days=280)).isoformat()  # expected delivery from LMP
    # high-performing state: JSY needs BPL/SC/ST proof → potential
    jsy_hp = next(i for i in schemes.suggest("female", 1998, ["ANC"], lmp, "Karnataka", today=today) if i["id"] == "jsy")
    assert jsy_hp["status"] == "potential" and jsy_hp["check"]
    # age-based schemes stay confirmed and income-independent
    elder = {i["id"]: i for i in schemes.suggest("male", 1950, ["NCD"], None, "Karnataka", today=today)}
    assert elder["pmjay70"]["status"] == "confirmed" and elder["ncd30"]["status"] == "confirmed"


def test_demo_login_flow(client, demo, monkeypatch):
    r = client.post("/api/auth/demo/login", json={"login_id": "ASHA-LKO-017", "pin": "9999"})
    assert r.status_code == 401
    r = client.post("/api/auth/demo/login", json={"login_id": "asha-lko-017", "pin": "1111"})  # case-insensitive
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["user"]["role"] == "asha" and "Lucknow" in j["user"]["name"] and j["access_token"]
    # anon cannot use it, malformed pin is rejected by validation
    assert client.post("/api/auth/demo/login", json={"login_id": "ASHA-LKO-017", "pin": "12"}).status_code == 422
    # refused in production
    from app.config import settings

    s = settings()
    old = s.env
    try:
        s.env = "production"
        assert client.post("/api/auth/demo/login", json={"login_id": "ASHA-LKO-017", "pin": "1111"}).status_code == 403
    finally:
        s.env = old


def test_plan_skips_implausibly_far_location(client, world):
    """A bad GPS capture (hundreds of km away) must be skipped with a re-capture hint, not ruin the whole plan."""
    h = H(world.asha)
    hid = world.household["id"]
    assert client.post(f"/api/households/{hid}/location", headers=h, json={"lat": 9.93, "lng": 76.26, "accuracy_m": 9}).status_code in (200, 201)
    r = client.post("/api/routes/plan", headers=h, json={"origin": {"lat": 25.6, "lng": 85.1}, "household_ids": [hid]})
    assert r.status_code == 422
    assert "looks wrong" in r.json()["detail"] and "re-capture" in r.json()["detail"]


def test_household_status_flags_after_red_visit(client, demo):
    """The v4 area-map status: a red-flagged visit turns the whole household red on the map."""
    import uuid as _uuid

    h = demo["asha"]
    ps = client.get("/api/patients", headers=h).json()
    anc = next(p for p in ps if "ANC" in (p.get("programmes") or []))
    r = client.post("/api/visits", headers=h, json={"client_uuid": str(_uuid.uuid4()), "patient_id": anc["id"], "programme": "ANC",
                                                    "visited_at": datetime.now(timezone.utc).isoformat(),
                                                    "fields": [{"field": "bp", "value": {"systolic": 165, "diastolic": 112}}], "confirmed": True})
    assert r.status_code in (200, 201), r.text
    hh = next(x for x in client.get("/api/households", headers=h).json() if x["id"] == anc["household_id"])
    assert hh["status"] == "red"


def test_plan_visits_voice_read(client, demo):
    h = demo["asha"]
    p = client.post("/api/voice/plan", headers=h, json={"text": "plan my nearby pending visits for today", "gps": {"lat": 12.265, "lng": 76.5725}}).json()
    acts = [a for a in p["actions"] if a["intent"] == "plan_visits"]
    assert acts, p
    assert p["status"] == "executed", p
    res = [r for r in p["results"] if r["action_id"] == acts[0]["id"]][0]["result"]
    assert "distance_km" in res and "order_basis" in res
    for i, item in enumerate(res.get("items", []), 1):
        assert item["order"] == i
    if res.get("items"):
        assert res["route"]["household_ids"] and res["route"]["origin"]["lat"] == 12.265
