"""Guided + one-shot voice registration share one draft and one commit; nothing is saved before 'yes'."""
import uuid

from conftest import H


def parse(client, w, prog, draft, text, expect=None):
    r = client.post("/api/voice/register/parse", headers=H(w.asha), json={"programme": prog, "draft": draft, "text": text, "expect": expect})
    assert r.status_code == 200, r.text
    return r.json()


def test_guided_anc_registration_with_correction_and_followup(client, world):
    w = world
    village = w.va["name"].split()[0]
    j = parse(client, w, "ANC", {}, "")
    assert j["next"]["field"] == "name"
    before = client.get("/api/records", headers=H(w.asha), params={"q": "Kavitha Hegde"}).json()["total"]
    for ans in ["Kavitha Hegde", "twenty five", village, "three months", "skip"]:
        j = parse(client, w, "ANC", j["draft"], ans, j["next"]["field"])
    assert j["status"] == "confirm" and "Kavitha Hegde, age 25" in j["say"] and "3 months pregnant" in j["say"]
    assert client.get("/api/records", headers=H(w.asha), params={"q": "Kavitha Hegde"}).json()["total"] == before  # nothing saved per answer
    j = parse(client, w, "ANC", j["draft"], "Change her age to 26, save the record and schedule her next visit for Monday")
    assert j["status"] == "confirm" and "age 26" in j["say"] and "next visit" in j["say"] and "3 months" in j["say"]  # other fields kept
    no = parse(client, w, "ANC", j["draft"], "no")
    assert no["status"] == "asking"  # a plain "no" never saves
    j = parse(client, w, "ANC", j["draft"], "yes")
    assert j["status"] == "ready"
    key = str(uuid.uuid4())
    r = client.post("/api/voice/register/commit", headers=H(w.asha), json={"programme": "ANC", "draft": j["draft"], "idempotency_key": key})
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["patient_id"] and out["appointment_id"] and out["lmp_estimated"]
    again = client.post("/api/voice/register/commit", headers=H(w.asha), json={"programme": "ANC", "draft": j["draft"], "idempotency_key": key}).json()
    assert again["patient_id"] == out["patient_id"]  # replay-safe


def test_one_shot_asks_only_missing_and_detects_duplicate(client, world):
    w = world
    v = w.va["name"].split()[0]
    j = parse(client, w, "NCD", {}, f"Register Gopal Rao, 58 years, male, from {v}, BP 150 by 95")
    assert j["next"]["field"] == "glucose" and set(["name", "age", "sex", "village", "bp"]) <= set(j["heard"])
    j = parse(client, w, "NCD", j["draft"], "skip", "glucose")
    assert j["status"] == "confirm"
    j = parse(client, w, "ANC", {}, f"Register Sita Kumari 27 years from {v}, 5 months pregnant")
    assert j["status"] == "duplicate", j  # world already has Sita Kumari in this village
    assert parse(client, w, "ANC", j["draft"], "yes")["status"] == "existing"


def test_unknown_village_is_asked_not_invented_and_scope_enforced(client, world):
    w = world
    j = parse(client, w, "FAMILY", {}, "family of Suresh Patil in Hebbal, 5 members, consent given")
    assert j["next"]["field"] == "village" and "options" in j and "village_id" not in j["draft"]
    other = w.vb["id"]  # not assigned to this ASHA
    r = client.post("/api/voice/register/parse", headers=H(w.asha), json={"programme": "FAMILY", "draft": j["draft"], "text": "", "choose_village": other})
    assert r.status_code == 403
    r = client.post("/api/voice/register/commit", headers=H(w.asha), json={"programme": "FAMILY", "draft": {**j["draft"], "village_id": other, "village": "x"}, "idempotency_key": str(uuid.uuid4())})
    assert r.status_code == 403
