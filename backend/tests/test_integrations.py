"""Speech, maps, RAG and assistant. External APIs are mocked with httpx.MockTransport: these tests prove the request
we send and how we handle each kind of reply — they do NOT prove the live services accept our credentials."""
import json
import uuid

import httpx
import pytest

from conftest import H

WAV = b"RIFF" + b"\x00" * 4000


# ───────── speech ─────────

def test_speech_off_without_data_agreement(client, world):
    r = client.post("/api/speech/transcribe", headers=H(world.asha), files={"audio": ("a.wav", WAV, "audio/wav")}, data={"lang": "hi"})
    assert r.status_code == 403 and "DATA_PROCESSING_APPROVED" in r.json()["detail"]


@pytest.fixture
def approved():
    from app.config import settings

    s = settings()
    s.data_processing_approved, s.sarvam_api_key = True, "test-key"
    yield s
    s.data_processing_approved, s.sarvam_api_key = False, ""


def test_sarvam_request_shape_and_parse(approved):
    from app.services import speech

    seen = {}

    def handler(req: httpx.Request):
        seen["url"], seen["key"] = str(req.url), req.headers.get("api-subscription-key")
        seen["body"] = req.content
        return httpx.Response(200, json={"transcript": "लक्ष्मी का बीपी 150 बटा 100", "language_code": "hi-IN"})

    t = speech.transcribe(WAV, "audio/wav", "hi", "sarvam", httpx.Client(transport=httpx.MockTransport(handler)))
    assert seen["url"] == "https://api.sarvam.ai/speech-to-text" and seen["key"] == "test-key"
    assert b'name="language_code"' in seen["body"] and b"hi-IN" in seen["body"]
    assert t.text.startswith("लक्ष्मी") and t.language == "hi"


def test_empty_transcript_is_an_error_not_a_canned_text(approved):
    from app.services import speech

    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"transcript": ""})))
    with pytest.raises(speech.SpeechError) as e:
        speech.transcribe(WAV, "audio/wav", "hi", "sarvam", c)
    assert e.value.status == 422


def test_bad_key_and_quota_mapped(approved):
    from app.services import speech

    for code, want in ((403, 502), (429, 503)):
        c = httpx.Client(transport=httpx.MockTransport(lambda r, code=code: httpx.Response(code, json={})))
        with pytest.raises(speech.SpeechError) as e:
            speech.transcribe(WAV, "audio/wav", "hi", "sarvam", c)
        assert e.value.status == want


def test_missing_key_reports_503(client, world):
    from app.config import settings

    s = settings()
    s.data_processing_approved = True
    try:
        r = client.post("/api/speech/transcribe", headers=H(world.asha), files={"audio": ("a.wav", WAV, "audio/wav")}, data={"lang": "hi"})
        assert r.status_code == 503 and "not configured" in r.json()["detail"]
    finally:
        s.data_processing_approved = False


def test_unsupported_language_rejected(approved):
    from app.services import speech

    with pytest.raises(speech.SpeechError) as e:
        speech.transcribe(WAV, "audio/wav", "xx", "sarvam", httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200))))
    assert e.value.status == 422


def test_tts_sarvam(approved):
    from app.services import speech

    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"audios": ["UklGRg=="]})))
    out = speech.synthesize("नमस्ते", "hi", "sarvam", c)
    assert out["audio_base64"] == "UklGRg==" and out["mime"] == "audio/wav"


# ───────── maps ─────────

def test_overpass_parse():
    from app.services.geo import overpass_facilities

    data = {"elements": [{"type": "node", "id": 1, "lat": 10.0, "lon": 76.0, "tags": {"amenity": "hospital", "name": "Taluk Hospital"}},
                         {"type": "way", "id": 2, "center": {"lat": 10.01, "lon": 76.01}, "tags": {"healthcare": "centre", "name": "PHC X"}},
                         {"type": "node", "id": 3, "tags": {"amenity": "clinic"}}]}
    out = overpass_facilities(10, 76, 5000, httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=data))))
    assert [f["osm_id"] for f in out] == ["n1", "w2"]


def test_facilities_when_directory_unreachable(client, world, monkeypatch):
    from app.routers import geo
    from app.services.geo import GeoError

    def boom(*a, **k):
        raise GeoError("Facility directory (Overpass) unreachable: ConnectError")

    monkeypatch.setattr(geo, "overpass_facilities", boom)
    r = client.post("/api/admin/facilities", headers=H(world.admin), json={"name": "Verified PHC", "kind": "phc", "lat": 25.61, "lng": 85.11, "phone": "0612000000"})
    assert r.status_code in (200, 201), r.text
    res = client.get("/api/facilities/nearby", headers=H(world.asha), params={"lat": 25.6, "lng": 85.1, "radius_km": 10}).json()
    assert "unreachable" in res["warning"]
    f = [x for x in res["facilities"] if x["name"] == "Verified PHC"][0]
    assert f["verified"] and f["phone"] and f["distance_km"] < 3


def test_unverified_osm_facility_has_disclaimer(client, world, monkeypatch):
    from app.routers import geo

    monkeypatch.setattr(geo, "overpass_facilities", lambda *a, **k: [{"osm_id": "n99", "name": "OSM Clinic", "kind": "clinic", "lat": 9.5, "lng": 76.5, "phone": "123"}])
    res = client.get("/api/facilities/nearby", headers=H(world.asha), params={"lat": 9.5, "lng": 76.5}).json()
    f = [x for x in res["facilities"] if x["name"] == "OSM Clinic"][0]
    assert not f["verified"] and f["disclaimer"] and f["phone"] is None


def test_route_skips_households_without_location(client, world, monkeypatch):
    from app.routers import geo

    hh = client.post("/api/households", headers=H(world.asha), json={"village_id": world.va["id"], "head_name": "No GPS yet"}).json()
    client.post(f"/api/households/{world.household['id']}/location", headers=H(world.asha), json={"lat": 25.6, "lng": 85.1, "accuracy_m": 9})
    called = {}

    def fake(points, optimise):
        called["points"] = points
        return {"distance_km": 1.2, "duration_min": 4, "geometry": {}, "legs": [], "waypoint_order": None, "engine": "osrm", "profile": "driving"}

    monkeypatch.setattr(geo, "osrm_route", fake)
    r = client.post("/api/routes/plan", headers=H(world.asha), json={"origin": {"lat": 25.59, "lng": 85.09}, "household_ids": [world.household["id"], hh["id"]]})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["skipped"][0]["household_id"] == hh["id"] and len(called["points"]) == 2


def test_route_error_surfaces(client, world, monkeypatch):
    from app.routers import geo
    from app.services.geo import GeoError

    monkeypatch.setattr(geo, "osrm_route", lambda *a: (_ for _ in ()).throw(GeoError("Routing service unreachable: ConnectError")))
    r = client.post("/api/routes/plan", headers=H(world.asha), json={"origin": {"lat": 25.59, "lng": 85.09}, "household_ids": [world.household["id"]]})
    # the ASHA still gets an order of visits, clearly labelled as a straight-line estimate
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["engine"] == "straight-line estimate" and "unreachable" in j["warning"] and j["distance_km"] > 0


def test_reverse_geocode_language_anywhere():
    from app.services.geo import nominatim_reverse

    def mk(state):
        return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"address": {"village": "V", "state_district": "D", "state": state, "country_code": "in"}})))

    assert nominatim_reverse(1, 1, mk("Bihar"))["suggested_lang"] == "hi"
    tn = nominatim_reverse(1, 1, mk("Tamil Nadu"))
    assert tn["suggested_lang"] == "en" and tn["regional_lang"] == "ta" and tn["lang_supported"] is False
    assert tn["language"]["recommended"]["locale"] == "ta-IN"


# ───────── guidance (RAG) ─────────

@pytest.fixture(scope="module")
def indexed(client):
    from app.db import session_factory
    from app.services import rag

    with session_factory()() as db:
        rag.ingest_dir(db)
        db.commit()


def test_rag_answers_with_citation(client, world, indexed):
    r = client.post("/api/rag/query", headers=H(world.asha), json={"question": "What are the danger signs in pregnancy?", "lang": "en"}).json()
    assert r["found"] and r["citations"] and r["citations"][0]["title"]
    assert r["mode"] == "extractive"  # no LLM key in tests → labelled extractive


def test_rag_hindi(client, world, indexed):
    r = client.post("/api/rag/query", headers=H(world.asha), json={"question": "गर्भावस्था में खतरे के लक्षण क्या हैं", "lang": "hi"}).json()
    assert r["found"] and r["citations"]


def test_rag_not_found(client, world, indexed):
    r = client.post("/api/rag/query", headers=H(world.asha), json={"question": "who won the cricket world cup", "lang": "en"}).json()
    assert not r["found"] and r["answer"] is None


def test_rag_flags_prescribing_and_urgent(client, world, indexed):
    r = client.post("/api/rag/query", headers=H(world.asha), json={"question": "what dose of medicine for bleeding in pregnancy", "lang": "en"}).json()
    assert r["prescribing"] and r["urgent"]


def test_llm_answer_rejected_without_valid_citations(client, indexed):
    from app.config import settings
    from app.db import session_factory
    from app.services import rag

    s = settings()
    s.llm_api_key, s.data_processing_approved = "k", True
    try:
        with session_factory()() as db:
            hits = rag.retrieve(db, "danger signs in pregnancy", "en")
            bad = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "Go to hospital [7]."}}]})))
            assert rag.llm_answer("q", "en", hits, bad) is None
            good = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "Watch for bleeding [1]."}}]})))
            assert rag.llm_answer("q", "en", hits, good) == "Watch for bleeding [1]."
    finally:
        s.llm_api_key, s.data_processing_approved = "", False


def test_rag_never_reads_patient_tables():
    import inspect

    from app.services import rag

    src = inspect.getsource(rag)
    assert "Patient" not in src and "Visit" not in src


# ───────── assistant ─────────

def test_assistant_tools(client, world, indexed):
    def ask(t, **kw):
        r = client.post("/api/assistant/chat", headers=H(world.asha), json={"text": t, "lang": "hi", **kw})
        assert r.status_code == 200, r.text
        return r.json()

    assert ask("aaj ki visit list")["tool"] == "todays_visits"
    f = ask("find Sita")
    assert f["tool"] == "find_patient" and f["matches"][0]["name"] == "Sita Kumari"
    rv = ask("Sita ka BP 150/100 hai, 7 mahina")
    assert rv["tool"] == "record_visit" and rv["proposed_action"]["requires_confirmation"] and rv["write"]
    rf = ask("Sita ko refer karna hai")
    assert rf["tool"] == "prepare_referral" and rf["proposed_action"]["type"] == "create_referral"
    assert ask("nearest hospital")["needs"] == "location"
    assert ask("nearest hospital", lat=25.6, lng=85.1)["items"]
    assert ask("teeka kiska baaki hai")["tool"] == "pending_vaccinations"
    q = ask("pregnancy mein khatre ke lakshan kya hain?")
    assert q["tool"] == "health_question" and q["guidance"]["found"]
    assert ask("blah")["tool"] is None


def test_assistant_cannot_reach_other_catchment(client, world):
    r = client.post("/api/assistant/chat", headers=H(world.asha_b), json={"text": "find Sita", "lang": "hi"}).json()
    assert r["matches"] == []


def test_admin_uploads_synthetic_pdf_and_answer_cites_page(client, world, tmp_path):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
    from make_synthetic_guideline_pdf import make

    pdf = make(tmp_path / "synthetic.pdf")
    files = {"file": ("synthetic.pdf", pdf.read_bytes(), "application/pdf")}
    form = {"title": "Demo District Field Note (SYNTHETIC)", "publisher": "ASHA Vaani demo team", "version": "demo-1", "lang": "en"}
    # only administrators may upload
    assert client.post("/api/rag/documents", headers=H(world.asha), files=files, data=form).status_code == 403
    r = client.post("/api/rag/documents", headers=H(world.admin), files=files, data=form)
    assert r.status_code == 200, r.text
    assert r.json()["pages"] == 3
    a = client.post("/api/rag/query", headers=H(world.asha), json={"question": "monsoon household visit mosquito net checklist", "lang": "en"}).json()
    assert a["found"] is True
    top = a["citations"][0]
    assert top["document"] == "Demo District Field Note (SYNTHETIC)" and top["page"] == 2
    assert top["publisher"] == "ASHA Vaani demo team" and top["version"] == "demo-1"
