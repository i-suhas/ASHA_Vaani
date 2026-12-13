import uuid
from datetime import datetime, timezone

from conftest import H


def _ref(client, w, send_now=True, **kw):
    r = client.post("/api/referrals", headers=H(w.asha), json={"client_uuid": str(uuid.uuid4()), "patient_id": w.patient["id"], "visit_id": w.red_visit["id"],
                                                               "urgency": "urgent", "facility_name": "PHC (test)", "send_now": send_now, **kw})
    assert r.status_code in (200, 201), r.text
    return r.json()


def test_referral_closed_loop(client, world):
    ref = _ref(client, world)
    assert ref["status"] == "sent" and ref["reasons"][0]["source"]
    anm_notes = client.get("/api/notifications", headers=H(world.anm)).json()
    assert any(n["kind"] == "referral_received" and n["ref_id"] == ref["id"] for n in anm_notes)
    # ASHA cannot acknowledge her own referral
    assert client.patch(f"/api/referrals/{ref['id']}/status", headers=H(world.asha), json={"status": "acknowledged", "version": ref["version"]}).status_code == 409
    # other-village ASHA cannot see it
    assert client.get(f"/api/referrals/{ref['id']}", headers=H(world.asha_b)).status_code in (403, 404)
    v = ref["version"]
    for to in ("acknowledged", "under_review"):
        r = client.patch(f"/api/referrals/{ref['id']}/status", headers=H(world.anm), json={"status": to, "version": v})
        assert r.status_code == 200, r.text
        v = r.json()["version"]
    # stale version → conflict with current copy
    r = client.patch(f"/api/referrals/{ref['id']}/status", headers=H(world.anm), json={"status": "resolved", "version": v - 1})
    assert r.status_code == 409 and r.json()["detail"]["current"]["status"] == "under_review"
    r = client.post(f"/api/referrals/{ref['id']}/messages", headers=H(world.anm), json={"kind": "clarification", "body": "Was she taking IFA?"})
    assert r.status_code == 201
    asha_notes = client.get("/api/notifications", headers=H(world.asha)).json()
    assert any(n["kind"] == "referral_message" for n in asha_notes)
    r = client.patch(f"/api/referrals/{ref['id']}/status", headers=H(world.anm), json={"status": "follow_up_assigned", "version": v, "follow_up_due": "2030-01-01"})
    assert r.status_code == 200
    v = r.json()["version"]
    appts = client.get("/api/appointments", headers=H(world.asha), params={"kind": "follow_up"}).json()
    assert any(a["due_date"] == "2030-01-01" for a in appts)
    r = client.patch(f"/api/referrals/{ref['id']}/status", headers=H(world.asha), json={"status": "resolved", "version": v})
    assert r.status_code == 200 and r.json()["status"] == "resolved"
    statuses = [m["status_to"] for m in r.json()["messages"] if m["kind"] == "status"]
    assert statuses == ["created", "sent", "acknowledged", "under_review", "follow_up_assigned", "resolved"]


def test_sync_exactly_once(client, world):
    hh = str(uuid.uuid4())
    pt = str(uuid.uuid4())
    vis = str(uuid.uuid4())
    ops = [
        {"op_id": str(uuid.uuid4()), "type": "household.create", "payload": {"client_uuid": hh, "village_id": world.va["id"], "head_name": "Offline Head"}},
        {"op_id": str(uuid.uuid4()), "type": "patient.create", "payload": {"client_uuid": pt, "household_id": None, "name": "Offline Person", "consent_care_records": True}},
    ]
    r = client.post("/api/sync", headers=H(world.asha), json={"operations": ops[:1]}).json()["results"]
    assert r[0]["status"] == "applied"
    hid = r[0]["result"]["household"]["id"]
    ops[1]["payload"]["household_id"] = hid
    r = client.post("/api/sync", headers=H(world.asha), json={"operations": ops[1:]}).json()["results"]
    assert r[0]["status"] == "applied"
    pid = r[0]["result"]["patient"]["id"]
    vop = {"op_id": str(uuid.uuid4()), "type": "visit.create", "payload": {"client_uuid": vis, "patient_id": pid, "programme": "ANC", "confirmed": True,
                                                                         "visited_at": datetime.now(timezone.utc).isoformat(), "fields": [{"field": "gestational_month", "value": 3}]}}
    bad = {"op_id": str(uuid.uuid4()), "type": "visit.create", "payload": {**vop["payload"], "client_uuid": str(uuid.uuid4()), "fields": [{"field": "bp", "value": {"systolic": 500, "diastolic": 70}}]}}
    # whole batch retried twice (e.g. the response was lost) + a second op_id for the same visit + one invalid op
    batch = [vop, bad]
    first = client.post("/api/sync", headers=H(world.asha), json={"operations": batch}).json()["results"]
    second = client.post("/api/sync", headers=H(world.asha), json={"operations": batch}).json()["results"]
    again = client.post("/api/sync", headers=H(world.asha), json={"operations": [{**vop, "op_id": str(uuid.uuid4())}]}).json()["results"]
    assert [x["status"] for x in first] == ["applied", "rejected"]
    assert second[0]["status"] == "duplicate" and again[0]["status"] == "duplicate"
    visits = client.get("/api/visits", headers=H(world.asha), params={"patient_id": pid}).json()
    assert len(visits) == 1


def test_sync_rejects_other_catchment(client, world):
    op = {"op_id": str(uuid.uuid4()), "type": "household.create", "payload": {"village_id": world.va["id"], "head_name": "Intruder"}}
    r = client.post("/api/sync", headers=H(world.asha_b), json={"operations": [op]}).json()["results"]
    assert r[0]["status"] == "rejected" and r[0]["http_status"] == 403


def test_anm_dashboard_and_reports(client, world):
    d = client.get("/api/anm/dashboard", headers=H(world.anm))
    assert d.status_code == 200, d.text
    assert d.json()["by_risk"]["red"] >= 1
    w = client.get("/api/anm/workers", headers=H(world.anm)).json()
    assert any(x["id"] == world.asha["user"]["id"] for x in w)
    csv = client.get("/api/reports", headers=H(world.admin), params={"format": "csv"})
    assert csv.status_code == 200 and "Sita Kumari" not in csv.text  # admin export is de-identified


def test_offline_chain_in_one_batch(client, world):
    """Household → person → visit → referral created offline and replayed in one batch using client ids only."""
    hh, pt, vi, rf = (str(uuid.uuid4()) for _ in range(4))
    ops = [
        {"op_id": str(uuid.uuid4()), "type": "household.create", "payload": {"client_uuid": hh, "village_id": world.va["id"], "head_name": "Chain Head"}},
        {"op_id": str(uuid.uuid4()), "type": "patient.create", "payload": {"client_uuid": pt, "household_client_uuid": hh, "name": "Chain Person", "programmes": ["ANC"], "consent_care_records": True}},
        {"op_id": str(uuid.uuid4()), "type": "visit.create", "payload": {"client_uuid": vi, "patient_client_uuid": pt, "programme": "ANC", "confirmed": True,
                                                                       "visited_at": datetime.now(timezone.utc).isoformat(), "fields": [{"field": "bp", "value": {"systolic": 168, "diastolic": 112}}]}},
        {"op_id": str(uuid.uuid4()), "type": "referral.create", "payload": {"client_uuid": rf, "patient_client_uuid": pt, "visit_client_uuid": vi, "urgency": "emergency", "send_now": True}},
    ]
    res = client.post("/api/sync", headers=H(world.asha), json={"operations": ops}).json()["results"]
    assert [r["status"] for r in res] == ["applied"] * 4, res
    ref = res[3]["result"]["referral"]
    assert ref["status"] == "sent" and ref["reasons"] and ref["reasons"][0]["rule_id"]
