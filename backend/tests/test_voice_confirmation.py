"""v3.2 regressions: confirmation synonyms, 'Save all' never becomes a name, ambiguous beneficiary never saved,
repeated confirmations write once."""
import uuid

import pytest

from conftest import H
from app.services.voice.planner import parse_confirmation
from test_voice_finale import confirm, demo, plan  # noqa: F401  (demo is a fixture)


@pytest.mark.parametrize("text", ["yes", "Yes.", "save", "Save all", "save all.", "confirm", "Okay, save it", "ok save it", "go ahead",
                                  "haan", "हाँ सेव करो", "ಹೌದು", "ಉಳಿಸಿ", "sari", "theek hai save karo", "yes save all"])
def test_confirmation_yes_synonyms(text):
    assert parse_confirmation(text) == "yes"


@pytest.mark.parametrize("text", ["no", "No.", "cancel", "cancel it", "don't save", "nahi", "beda", "ಬೇಡ", "रद्द"])
def test_confirmation_no_synonyms(text):
    assert parse_confirmation(text) == "no"


@pytest.mark.parametrize("text", ["no, BP 130 by 90", "yes BP 140/90"])
def test_confirmation_with_values_is_a_correction(text):
    assert parse_confirmation(text) == "correct"


@pytest.mark.parametrize("text", ["Lakshmi Gowda", "save Lakshmi"])
def test_names_are_not_confirmations(text):
    assert parse_confirmation(text) == "unknown"


def _parse(client, w, prog, draft, text, expect=None):
    r = client.post("/api/voice/register/parse", headers=H(w.asha), json={"programme": prog, "draft": draft, "text": text, "expect": expect})
    assert r.status_code == 200, r.text
    return r.json()


def test_save_all_is_never_a_name_and_registration_saves_once(client, world):
    w = world
    v = w.va["name"].split()[0]
    j = _parse(client, w, "ANC", {}, "")
    j = _parse(client, w, "ANC", j["draft"], "Save all", "name")
    assert j["status"] == "asking" and j["next"]["field"] == "name" and "name" not in j["draft"] and j["say"].startswith("Not saved yet")
    for ans in ["Revathi Shetty", "29", v, "6 months", "skip"]:
        j = _parse(client, w, "ANC", j["draft"], ans, j["next"]["field"])
    assert j["status"] == "confirm"
    for word in ["Save all", "Okay, save it", "ಹೌದು"]:
        assert _parse(client, w, "ANC", j["draft"], word)["status"] == "ready"
    before = client.get("/api/records", headers=H(w.asha), params={"q": "Revathi"}).json()["total"]
    key = str(uuid.uuid4())
    for _ in range(3):  # repeated "yes" (voice + tap + late recogniser result) → one record
        r = client.post("/api/voice/register/commit", headers=H(w.asha), json={"programme": "ANC", "draft": j["draft"], "idempotency_key": key})
        assert r.status_code == 201
    assert client.get("/api/records", headers=H(w.asha), params={"q": "Revathi"}).json()["total"] == before + 1


def test_correction_with_save_word_is_read_back_before_saving(client, world):
    w = world
    v = w.va["name"].split()[0]
    j = _parse(client, w, "ANC", {}, f"Register Meera Joshi, 31 years, {v}, 4 months pregnant, BP 118 by 76")
    assert j["status"] == "confirm"
    j = _parse(client, w, "ANC", j["draft"], "change age to 32 and save it")
    assert j["status"] == "confirm" and "age 32" in j["say"]
    assert _parse(client, w, "ANC", j["draft"], "cancel")["status"] == "cancelled"


def test_ambiguous_beneficiary_save_all_asks_again_and_then_completes(client, demo):
    """The reported bug: 'Save all' while 'which Lakshmi?' is open must not save or be taken as an answer; after the
    choice, 'Save all' completes the pending follow-up exactly once."""
    h = demo["asha"]
    p = plan(client, h, "Lakshmi follow-up Monday")
    assert p["status"] == "needs_clarification" and p["clarifications"]  # two Lakshmis in the seed
    before = len(client.get("/api/appointments", headers=h, params={"status": "scheduled"}).json())
    r = client.post("/api/voice/clarify", headers=h, json={"plan_id": p["plan_id"], "version": p["version"], "answers": {}, "text": "Save all"})
    assert r.status_code == 422  # not an answer; the UI asks the same question again
    assert len(client.get("/api/appointments", headers=h, params={"status": "scheduled"}).json()) == before
    cl = p["clarifications"][0]
    gowda = next(o for o in cl["options"] if "Gowda" in o["label"])
    p = client.post("/api/voice/clarify", headers=h, json={"plan_id": p["plan_id"], "version": p["version"], "answers": {cl["id"]: gowda["key"]}}).json()
    assert p["status"] == "proposed"
    key = str(uuid.uuid4())
    c1 = confirm(client, h, p, key=key, spoken="Save all")
    assert c1.status_code == 200 and c1.json()["status"] == "executed", c1.text
    c2 = confirm(client, h, p, key=key, spoken="Save all")
    assert c2.status_code == 200
    assert len(client.get("/api/appointments", headers=h, params={"status": "scheduled"}).json()) == before + 1
