"""Config versions (ANM proposes → admin approves → rules change → rollback) and STT failover."""
import uuid

import pytest

from app.config import settings
from app.services import clinical, speech
from conftest import H


def visit(client, w, sys_, dia):
    return client.post("/api/visits", headers=H(w.asha), json={"client_uuid": str(uuid.uuid4()), "patient_id": w.patient["id"], "programme": "ANC",
                       "visited_at": "2026-12-01T10:00:00+05:30", "confirmed": True,
                       "fields": [{"field": "bp", "value": {"systolic": sys_, "diastolic": dia}, "evidence_span": "BP"}, {"field": "gestational_month", "value": 7}]}).json()["visit"]


def test_propose_approve_changes_rules_then_rollback(client, world):
    w = world
    assert visit(client, w, 136, 86)["risk"]["level"] == "green"
    body = {"thresholds": {"anc_amber_bp": {"systolic": 135, "diastolic": 85}}, "reason": "District protocol review (synthetic test)", "source": "Synthetic test protocol v1"}
    assert client.post("/api/config/versions", headers=H(w.asha), json=body).status_code == 403  # ASHA cannot propose
    bad = client.post("/api/config/versions", headers=H(w.anm), json={**body, "thresholds": {"anc_amber_bp": {"systolic": 40, "diastolic": 85}}})
    assert bad.status_code == 422
    assert client.post("/api/config/versions", headers=H(w.anm), json={**body, "thresholds": {"made_up": {"systolic": 140, "diastolic": 90}}}).status_code == 422
    v = client.post("/api/config/versions", headers=H(w.anm), json=body).json()
    assert v["status"] == "proposed"
    assert visit(client, w, 136, 86)["risk"]["level"] == "green"  # proposal alone changes nothing
    assert client.post(f"/api/config/versions/{v['id']}/approve", headers=H(w.anm), json={}).status_code == 403  # ANM cannot approve
    a = client.post(f"/api/config/versions/{v['id']}/approve", headers=H(w.admin), json={"note": "ok"})
    assert a.status_code == 200 and a.json()["status"] == "active"
    r = visit(client, w, 136, 86)
    assert r["risk"]["level"] == "amber" and "+db" in r["risk"]["rules_version"]
    assert client.post(f"/api/config/versions/{v['id']}/approve", headers=H(w.admin), json={}).status_code == 409
    rb = client.post("/api/config/versions/rollback", headers=H(w.admin), json={"note": "test done"}).json()
    assert rb["rolled_back"] == 1 and "+db" not in rb["config_version"]
    assert visit(client, w, 136, 86)["risk"]["level"] == "green"
    items = client.get("/api/config/versions", headers=H(w.anm)).json()["items"]
    assert items[0]["status"] == "superseded"


def test_admin_cannot_self_approve(client, world):
    w = world
    body = {"thresholds": {"ncd_amber_bp": {"systolic": 138, "diastolic": 88}}, "reason": "Self-approval must be refused", "source": "test"}
    v = client.post("/api/config/versions", headers=H(w.admin), json=body).json()
    assert client.post(f"/api/config/versions/{v['id']}/approve", headers=H(w.admin), json={}).status_code == 403
    assert client.post(f"/api/config/versions/{v['id']}/reject", headers=H(w.admin), json={}).json()["status"] == "rejected"
    clinical.set_overrides(None, {})


AUDIO = b"RIFF" + b"\0" * 4000


def test_stt_failover_only_on_outage(monkeypatch):
    s = settings()
    monkeypatch.setattr(s, "stt_provider", "sarvam")
    monkeypatch.setattr(s, "stt_failover", "local_whisper")
    calls = []

    def fake(audio, mime, lang, provider=None, client=None, filename=None):
        calls.append(provider)
        if provider == "sarvam":
            raise speech.SpeechError(504, "sarvam unreachable (ConnectTimeout)")
        return speech.Transcript("BP 120/80", provider, "en", 5, None, 0.9)

    monkeypatch.setattr(speech, "transcribe", fake)
    t, tried = speech.transcribe_with_failover(AUDIO, "audio/wav", "en")
    assert t.provider == "local_whisper" and tried[0]["provider"] == "sarvam" and calls == ["sarvam", "local_whisper"]

    def bad_audio(audio, mime, lang, provider=None, client=None, filename=None):
        raise speech.SpeechError(415, "Unsupported audio")

    monkeypatch.setattr(speech, "transcribe", bad_audio)
    with pytest.raises(speech.SpeechError) as e:
        speech.transcribe_with_failover(AUDIO, "audio/ogg", "en")
    assert e.value.status == 415  # a client error is never retried on another provider


def test_stt_no_failover_configured_returns_primary_error(monkeypatch):
    s = settings()
    monkeypatch.setattr(s, "stt_failover", "")
    monkeypatch.setattr(speech, "transcribe", lambda *a, **k: (_ for _ in ()).throw(speech.SpeechError(503, "not configured")))
    with pytest.raises(speech.SpeechError) as e:
        speech.transcribe_with_failover(AUDIO, "audio/wav", "en", "sarvam")
    assert e.value.status == 503
