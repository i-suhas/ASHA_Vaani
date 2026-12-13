"""Government scheme helper: deterministic eligibility from the record, with sources; catchment enforced."""
from datetime import date, timedelta

from app.services import schemes

from conftest import H

TODAY = date(2026, 12, 10)


def ids(items):
    return [i["id"] for i in items]


def test_pregnant_second_trimester_gets_maternal_schemes():
    out = schemes.suggest("F", 2002, ["ANC"], TODAY - timedelta(days=150), "Karnataka", TODAY)
    got = ids(out)
    for s in ("pmsma", "jssk", "jsy", "pmmvy", "uip", "abha"):
        assert s in got
    assert "ncd30" not in got and "pmjay70" not in got
    pm = next(i for i in out if i["id"] == "pmsma")
    assert pm["next_date"] == "2026-12-09" or pm["next_date"] == "2027-01-09"
    jsy = next(i for i in out if i["id"] == "jsy")
    assert "high-performing" in jsy["why"] and "₹700" in jsy["benefit"]
    assert all(i["source"]["url"].startswith("https://") for i in out)


def test_jsy_low_performing_state_amount():
    jsy = next(i for i in schemes.suggest("F", 2000, ["ANC"], TODAY - timedelta(days=60), "Bihar", TODAY) if i["id"] == "jsy")
    assert "₹1,400" in jsy["benefit"] and "low-performing" in jsy["why"]


def test_pmsma_only_from_fourth_month_and_next_ninth():
    early = ids(schemes.suggest("F", 2000, ["ANC"], TODAY - timedelta(days=40), "Karnataka", TODAY))
    assert "pmsma" not in early and "pmmvy" in early
    assert schemes.next_ninth(date(2026, 12, 10)) == date(2027, 1, 9)
    assert schemes.next_ninth(date(2026, 12, 9)) == date(2026, 12, 9)


def test_elderly_and_adult_and_newborn():
    old = ids(schemes.suggest("M", 1950, ["NCD"], None, "Karnataka", TODAY))
    assert "pmjay70" in old and "ncd30" in old
    adult = ids(schemes.suggest("M", 1980, ["NCD"], None, "Karnataka", TODAY))
    assert "pmjay70" not in adult and "ncd30" in adult
    baby = ids(schemes.suggest("F", 2026, ["PNC_IMM"], None, "Karnataka", TODAY))
    assert {"hbnc", "uip", "jssk"} <= set(baby) and "pmmvy" not in baby


def test_scheme_endpoint_and_catchment(client, world):
    r = client.get(f"/api/patients/{world.patient['id']}/schemes", headers=H(world.asha))
    assert r.status_code == 200 and "items" in r.json() and r.json()["reviewed"]
    assert client.get(f"/api/patients/{world.patient['id']}/schemes", headers=H(world.asha_b)).status_code == 403


def test_vaani_schemes_tool(client, world):
    r = client.post("/api/assistant/chat", headers=H(world.asha), json={"text": "Sita ke liye kaun si yojana hai", "lang": "hi"}).json()
    assert r["tool"] == "schemes" and r["write"] is False
    # several test people may share the name; then Vaani asks which one instead of guessing
    assert isinstance(r.get("schemes"), list) or (r["needs"] == "choose_patient" and len(r["matches"]) > 1)
