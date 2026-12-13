"""Speech endpoints. Keys stay on the server; audio is processed in memory and not stored unless RETAIN_AUDIO=true."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from ..models import User
from ..security import active_user, rate_limited
from ..services import speech

router = APIRouter(prefix="/api/speech", tags=["speech"])


@router.get("/status")
def speech_status(user: User = Depends(active_user)):
    return speech.status()


@router.post("/transcribe")
async def transcribe(request: Request, audio: UploadFile = File(...), lang: str = Form("auto"), provider: str | None = Form(None),
                     user: User = Depends(active_user)):
    if rate_limited(f"stt:{user.id}", 30):
        raise HTTPException(429, "Too many recordings in a minute. Wait a moment.")
    data = await audio.read()
    try:
        t = speech.transcribe(data, audio.content_type or "audio/wav", lang, provider)
    except speech.SpeechError as e:
        raise HTTPException(e.status, e.message)
    finally:
        del data  # not retained
    return {"text": t.text, "provider": t.provider, "language": t.language, "latency_ms": t.latency_ms}


class TtsIn(BaseModel):
    text: str = Field(min_length=1, max_length=2500)
    lang: str = Field(pattern="^[a-z]{2}$")
    provider: str | None = None


@router.post("/synthesize")
def synthesize(body: TtsIn, user: User = Depends(active_user)):
    if rate_limited(f"tts:{user.id}", 60):
        raise HTTPException(429, "Too many voice requests")
    try:
        return speech.synthesize(body.text, body.lang, body.provider)
    except speech.SpeechError as e:
        raise HTTPException(e.status, e.message)
