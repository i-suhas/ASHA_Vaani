"""Universal voice-to-action API. Plans are stored server-side; execution accepts only a confirmed plan id + version
(never client-supplied function names or arguments)."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ActionPlan, User, VoiceCommand
from ..security import active_user, rate_limited, require
from ..services import speech
from ..services.voice import service

router = APIRouter(prefix="/api/voice", tags=["voice"])


class Gps(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0, le=100000)


class PlanIn(BaseModel):
    text: str = Field(min_length=1, max_length=1500)
    input_mode: str = Field(default="text", pattern="^(text|browser|server_stt|wispr|upload)$")
    stt_provider: str | None = Field(default=None, max_length=32)
    spoken_lang: str | None = Field(default=None, max_length=16)
    response_lang: str = Field(default="en", pattern="^[a-z]{2,3}$")
    selected_programme: str | None = Field(default=None, pattern="^(ANC|PNC_IMM|NCD|FAMILY)$")
    gps: Gps | None = None


@router.post("/plan")
def plan(body: PlanIn, user: User = Depends(require("asha", "anm")), db: Session = Depends(get_db)):
    if rate_limited(f"vplan:{user.id}", 40):
        raise HTTPException(429, "Too many voice commands in a minute")
    return service.make_plan(db, user, body.text, input_mode=body.input_mode, stt_provider=body.stt_provider, spoken_lang=body.spoken_lang,
                             response_lang=body.response_lang, selected_programme=body.selected_programme, gps=body.gps.model_dump() if body.gps else None)


class ClarifyIn(BaseModel):
    plan_id: uuid.UUID
    version: int
    answers: dict[str, str] = Field(default_factory=dict)
    text: str | None = Field(default=None, max_length=600)
    remove_actions: list[str] = Field(default_factory=list, max_length=10)
    gps: Gps | None = None


@router.post("/clarify")
def clarify(body: ClarifyIn, user: User = Depends(require("asha", "anm")), db: Session = Depends(get_db)):
    return service.clarify(db, user, body.plan_id, body.version, body.answers, body.text, body.remove_actions, body.gps.model_dump() if body.gps else None)


class ConfirmIn(BaseModel):
    plan_id: uuid.UUID
    version: int
    idempotency_key: str = Field(min_length=8, max_length=80)
    spoken: str | None = Field(default=None, max_length=300)  # spoken "haan"/"ಹೌದು"; omitted = explicit tap


@router.post("/confirm")
def confirm(body: ConfirmIn, request: Request, user: User = Depends(require("asha", "anm")), db: Session = Depends(get_db)):
    return service.confirm(db, user, body.plan_id, body.version, body.idempotency_key, body.spoken, request)


@router.get("/history")
def history(limit: int = 20, user: User = Depends(active_user), db: Session = Depends(get_db)):
    rows = db.execute(select(ActionPlan, VoiceCommand).join(VoiceCommand, VoiceCommand.id == ActionPlan.command_id)
                      .where(ActionPlan.user_id == user.id).order_by(ActionPlan.created_at.desc()).limit(min(limit, 100))).all()
    return [{"plan_id": str(p.id), "version": p.version, "status": p.status, "planner": p.planner, "created_at": p.created_at.isoformat(),
             "transcript_masked": c.transcript_masked, "input_mode": c.input_mode, "spoken_lang": c.spoken_lang, "language": c.lang_evidence,
             "timings": c.timings, "actions": [{"id": a["id"], "intent": a["intent"], "status": a["status"], "summary": a.get("summary")} for a in p.actions]}
            for p, c in rows]


@router.post("/transcribe")
async def transcribe(audio: UploadFile = File(...), lang: str = Form("auto"), provider: str | None = Form(None), user: User = Depends(active_user)):
    if rate_limited(f"stt:{user.id}", 30):
        raise HTTPException(429, "Too many recordings in a minute. Wait a moment.")
    data = await audio.read()
    t, tried = None, []
    try:
        t, tried = speech.transcribe_with_failover(data, audio.content_type or "application/octet-stream", lang, provider, filename=audio.filename)
    except speech.SpeechError as e:
        raise HTTPException(e.status, e.message)
    finally:
        del data
    return {"text": t.text, "provider": t.provider, "language": t.language, "latency_ms": t.latency_ms, "mode": getattr(t, "mode", None),
            "language_probability": getattr(t, "language_probability", None), "failover_from": tried or None}


class SpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=2500)
    lang: str = Field(pattern="^[a-z]{2}$")


@router.post("/speak")
def speak(body: SpeakIn, user: User = Depends(active_user)):
    if rate_limited(f"tts:{user.id}", 60):
        raise HTTPException(429, "Too many voice requests")
    try:
        return speech.synthesize(body.text, body.lang)
    except speech.SpeechError as e:
        # the app falls back to the phone's own voice with captions
        raise HTTPException(e.status, e.message)


@router.get("/grammar")
def grammar(user: User = Depends(active_user)):
    from ..services.voice.lexicon import grammar as g, deployment

    d = deployment()["grammar"]
    t = g()["tamil"]
    return {"yes": d["yes"] + t["yes"], "no": d["no"] + t["no"], "tested_languages": g()["tested_languages"]}


# ───────────────────────── voice registration (guided + one-shot share one draft schema) ─────────────────────────

class RegParseIn(BaseModel):
    programme: str = Field(pattern="^(ANC|PNC_IMM|NCD|FAMILY)$")
    draft: dict = Field(default_factory=dict)
    text: str = Field(default="", max_length=600)
    expect: str | None = Field(default=None, max_length=32)
    choose_village: uuid.UUID | None = None
    lang: str = Field(default="en", pattern="^[a-z]{2,3}$")


@router.post("/register/parse")
def register_parse(body: RegParseIn, user: User = Depends(require("asha", "anm")), db: Session = Depends(get_db)):
    from ..services.voice import registration

    if len(str(body.draft)) > 4000:
        raise HTTPException(413, "Draft too large")
    d = dict(body.draft)
    if body.choose_village:
        from ..models import Village

        v = db.get(Village, body.choose_village)
        allowed = registration.village_ids(db, user)
        if not v or (allowed is not None and v.id not in allowed):
            raise HTTPException(403, "Village not assigned to you")
        d["village_id"], d["village"] = str(v.id), v.name
    return registration.parse(db, user, body.programme, d, body.text, body.expect, body.lang)


class RegCommitIn(BaseModel):
    programme: str = Field(pattern="^(ANC|PNC_IMM|NCD|FAMILY)$")
    draft: dict
    idempotency_key: str = Field(min_length=8, max_length=80)


@router.post("/register/commit", status_code=201)
def register_commit(body: RegCommitIn, request: Request, user: User = Depends(require("asha")), db: Session = Depends(get_db)):
    from ..services.voice import registration

    return registration.commit(db, user, body.programme, body.draft, body.idempotency_key, request)
