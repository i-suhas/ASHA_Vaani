"""Speech provider abstraction. Each provider is a real API client; nothing here returns canned transcripts.
Audio is processed in memory and dropped (RETAIN_AUDIO=false by default)."""
from __future__ import annotations

import base64
import time
from dataclasses import dataclass

import httpx

from ..config import settings


class SpeechError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


# Languages we claim per provider (documented by each vendor; verify before enabling more).
LANGS = {
    "sarvam": {"hi": "hi-IN", "kn": "kn-IN", "te": "te-IN", "mr": "mr-IN", "en": "en-IN", "ta": "ta-IN", "ml": "ml-IN", "bn": "bn-IN", "gu": "gu-IN", "pa": "pa-IN", "od": "od-IN", "or": "od-IN"},
    "google": {"hi": "hi-IN", "kn": "kn-IN", "te": "te-IN", "mr": "mr-IN", "en": "en-IN", "ta": "ta-IN", "ml": "ml-IN", "bn": "bn-IN", "gu": "gu-IN", "pa": "pa-Guru-IN"},
    "whisper": {"hi": "hi", "kn": "kn", "te": "te", "mr": "mr", "en": "en", "ta": "ta", "ml": "ml", "bn": "bn", "gu": "gu", "pa": "pa"},
    "wispr": {"hi": "hi", "kn": "kn", "te": "te", "mr": "mr", "en": "en", "ta": "ta", "ml": "ml", "bn": "bn", "gu": "gu", "pa": "pa"},
    "local_whisper": {"hi": "hi", "kn": "kn", "te": "te", "mr": "mr", "en": "en", "ta": "ta", "ml": "ml", "bn": "bn", "gu": "gu", "pa": "pa"},
}
TTS_LANGS = {
    "sarvam": LANGS["sarvam"],
    "google": {"hi": "hi-IN", "kn": "kn-IN", "te": "te-IN", "mr": "mr-IN", "en": "en-IN", "ta": "ta-IN", "ml": "ml-IN", "bn": "bn-IN", "gu": "gu-IN"},
}


@dataclass
class Transcript:
    text: str
    provider: str
    language: str | None
    latency_ms: int
    mode: str | None = None
    language_probability: float | None = None


_EXT = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/wav": "wav", "audio/x-wav": "wav", "audio/wave": "wav", "audio/mpeg": "mp3", "audio/mp3": "mp3",
        "audio/mp4": "m4a", "audio/aac": "aac", "audio/flac": "flac", "audio/x-m4a": "m4a"}


def _audio_name(mime: str, filename: str | None) -> tuple[str, str]:
    """Never label WebM/Opus as WAV: name and type follow the real container."""
    base = (mime or "").split(";")[0].strip().lower()
    if base in _EXT:
        return f"audio.{_EXT[base]}", base
    if filename and "." in filename:
        ext = filename.rsplit(".", 1)[1].lower()[:5]
        inv = {v: k for k, v in _EXT.items()}
        if ext in inv:
            return f"audio.{ext}", inv[ext]
    raise SpeechError(415, f"Unsupported audio type '{mime or 'unknown'}'. Use WAV, WebM, OGG, MP3, M4A or FLAC.")


def local_whisper_available() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("faster_whisper") is not None
    except Exception:
        return False


_WHISPER_MODEL = None


def _local_whisper(audio: bytes, lang: str) -> tuple[str, str | None, float | None]:
    global _WHISPER_MODEL
    import io

    from faster_whisper import WhisperModel  # optional dependency (requirements-local-ai.txt)

    s = settings()
    if _WHISPER_MODEL is None:  # warm once per process
        _WHISPER_MODEL = WhisperModel(s.whisper_local_model, device=s.whisper_device, compute_type=s.whisper_compute_type)
    segs, info = _WHISPER_MODEL.transcribe(io.BytesIO(audio), language=None if lang == "auto" else lang, vad_filter=True, beam_size=1)
    return " ".join(x.text.strip() for x in segs), info.language, getattr(info, "language_probability", None)


def configured(provider: str) -> bool:
    s = settings()
    if provider == "local_whisper":
        return local_whisper_available()
    return bool({"sarvam": s.sarvam_api_key, "whisper": s.whisper_api_key or "openai.com" not in s.whisper_api_base,
                 "google": s.google_api_key, "wispr": s.wispr_api_key}.get(provider))


def status() -> dict:
    s = settings()
    return {
        "data_processing_approved": s.data_processing_approved,
        "stt_provider": s.stt_provider,
        "tts_provider": s.tts_provider,
        "stt": {p: {"configured": configured(p), "languages": sorted(LANGS[p]), "cloud": p != "local_whisper",
                    **({"model": s.sarvam_stt_model, "mode": s.sarvam_stt_mode} if p == "sarvam" else {}),
                    **({"model": s.whisper_local_model, "compute_type": s.whisper_compute_type} if p == "local_whisper" else {})} for p in LANGS},
        "tts": {p: {"configured": configured(p), "languages": sorted(TTS_LANGS[p]), **({"model": s.sarvam_tts_model} if p == "sarvam" else {})} for p in TTS_LANGS},
        "browser_tts_fallback": True,
        "local_only": s.local_only,
        "offline": local_whisper_available(),
        "note": ("Local faster-whisper is installed: speech can be processed on this server without cloud." if local_whisper_available()
                 else "Server speech providers are cloud services and need internet. faster-whisper is not installed."),
    }


def _guard(audio: bytes, provider: str = ""):
    s = settings()
    if provider != "local_whisper" and s.local_only:
        raise SpeechError(403, "Local-only processing is on: cloud speech is disabled. Use local Whisper, browser dictation or typing.")
    if provider != "local_whisper" and not s.data_processing_approved:
        raise SpeechError(403, "Cloud speech is switched off: the deployer has not confirmed a data-processing agreement (DATA_PROCESSING_APPROVED).")
    if not audio or len(audio) < 1000:
        raise SpeechError(400, "No audio received")
    if len(audio) > 25 * 1024 * 1024:
        raise SpeechError(413, "Audio longer than allowed")


def transcribe_with_failover(audio: bytes, mime: str, lang: str, provider: str | None = None, filename: str | None = None, client=None):
    """Primary provider, then STT_FAILOVER in order — only on outage-type errors (5xx/timeout/not configured).
    Client errors (bad audio, unsupported language, no speech, privacy guard) are returned as-is: no silent retry elsewhere."""
    s = settings()
    chain = [provider or s.stt_provider] + [p.strip() for p in s.stt_failover.split(",") if p.strip()]
    tried: list[dict] = []
    last: SpeechError | None = None
    for i, p in enumerate(dict.fromkeys(chain)):
        try:
            return transcribe(audio, mime, lang, p, client=client, filename=filename), tried
        except SpeechError as e:
            last = e
            if e.status not in (500, 502, 503, 504) or i == len(dict.fromkeys(chain)) - 1:
                raise
            tried.append({"provider": p, "status": e.status, "error": e.message[:160]})
    raise last or SpeechError(503, "No speech provider available")


def transcribe(audio: bytes, mime: str, lang: str, provider: str | None = None, client: httpx.Client | None = None, filename: str | None = None) -> Transcript:
    s = settings()
    provider = provider or s.stt_provider
    if provider not in LANGS:
        raise SpeechError(400, f"Unknown speech provider {provider}")
    _guard(audio, provider)
    fname, mime = _audio_name(mime, filename)
    if not configured(provider):
        raise SpeechError(503, f"{provider} speech-to-text is not configured on the server (missing API key)")
    if lang != "auto" and lang not in LANGS[provider]:
        raise SpeechError(422, f"{provider} does not support language '{lang}'")
    if provider == "local_whisper":
        t0 = time.perf_counter()
        try:
            text, detected, prob = _local_whisper(audio, lang)
        except Exception as e:
            raise SpeechError(500, f"Local Whisper failed ({e.__class__.__name__})")
        if not text.strip():
            raise SpeechError(422, "No speech was recognised. Try again closer to the phone, or type.")
        return Transcript(text.strip(), provider, detected, round((time.perf_counter() - t0) * 1000), None, prob)
    c = client or httpx.Client(timeout=30)
    t0 = time.perf_counter()
    mode, prob = None, None
    try:
        if provider == "sarvam":
            data = {"model": s.sarvam_stt_model, "language_code": "unknown" if lang == "auto" else LANGS["sarvam"][lang]}
            if s.sarvam_stt_model.startswith("saaras:v"):
                data["mode"] = mode = s.sarvam_stt_mode
            r = c.post("https://api.sarvam.ai/speech-to-text", headers={"api-subscription-key": s.sarvam_api_key}, files={"file": (fname, audio, mime)}, data=data)
            if r.status_code == 400 and s.sarvam_stt_model == "saaras:v4" and "model" in r.text.lower():
                data["model"] = "saaras:v3"  # explicit, logged compatibility fallback (same provider, same data)
                r = c.post("https://api.sarvam.ai/speech-to-text", headers={"api-subscription-key": s.sarvam_api_key}, files={"file": (fname, audio, mime)}, data=data)
            _ok(r, "Sarvam")
            j = r.json()
            text, detected = j.get("transcript", ""), (j.get("language_code") or "").split("-")[0] or None
            prob = j.get("language_probability")
        elif provider == "whisper":
            data = {"model": s.whisper_model, "response_format": "verbose_json"}
            if lang != "auto":
                data["language"] = LANGS["whisper"][lang]
            r = c.post(f"{s.whisper_api_base.rstrip('/')}/audio/transcriptions", headers={"Authorization": f"Bearer {s.whisper_api_key}"} if s.whisper_api_key else {},
                       files={"file": (fname, audio, mime)}, data=data)
            _ok(r, "Whisper")
            j = r.json()
            text, detected = j.get("text", ""), _whisper_lang(j.get("language"))
        elif provider == "google":
            enc = {"audio/webm": "WEBM_OPUS", "audio/ogg": "OGG_OPUS", "audio/flac": "FLAC", "audio/mpeg": "MP3"}.get(mime, "LINEAR16")
            body = {"config": {"encoding": enc, **({"sampleRateHertz": 16000} if enc == "LINEAR16" else {}), "languageCode": LANGS["google"].get(lang, "hi-IN"), "enableAutomaticPunctuation": True},
                    "audio": {"content": base64.b64encode(audio).decode()}}
            if lang == "auto":
                body["config"]["alternativeLanguageCodes"] = ["en-IN", "kn-IN", "te-IN", "mr-IN"]
            r = c.post(f"https://speech.googleapis.com/v1/speech:recognize?key={s.google_api_key}", json=body)
            _ok(r, "Google")
            res = r.json().get("results", [])
            text = " ".join(x["alternatives"][0]["transcript"] for x in res if x.get("alternatives"))
            detected = (res[0].get("languageCode", "").split("-")[0] if res else None) or None
        else:  # wispr (optional)
            body = {"audio": base64.b64encode(audio).decode(), "language": [LANGS["wispr"][lang]] if lang != "auto" else []}
            r = c.post(f"{s.wispr_api_base.rstrip('/')}/api/v1/dash/api", headers={"Authorization": f"Bearer {s.wispr_api_key}"}, json=body)
            _ok(r, "Wispr Flow")
            j = r.json()
            text, detected = j.get("text", ""), j.get("detected_language")
    except httpx.HTTPError as e:
        raise SpeechError(504, f"{provider} unreachable ({e.__class__.__name__})")
    finally:
        if client is None:
            c.close()
    if not text.strip():
        raise SpeechError(422, "No speech was recognised. Try again closer to the phone, or type.")
    return Transcript(text=text.strip(), provider=provider, language=detected, latency_ms=round((time.perf_counter() - t0) * 1000), mode=mode, language_probability=prob)


def _ok(r: httpx.Response, name: str):
    if r.status_code in (401, 403):
        raise SpeechError(502, f"{name} rejected the API key")
    if r.status_code == 429:
        raise SpeechError(503, f"{name} rate limit or quota reached")
    if r.status_code >= 400:
        raise SpeechError(502, f"{name} error {r.status_code}")


_WHISPER_NAMES = {"hindi": "hi", "kannada": "kn", "telugu": "te", "marathi": "mr", "english": "en", "tamil": "ta", "malayalam": "ml", "bengali": "bn", "gujarati": "gu", "punjabi": "pa"}


def _whisper_lang(v: str | None) -> str | None:
    if not v:
        return None
    return _WHISPER_NAMES.get(v.lower(), v[:2].lower())


def synthesize(text: str, lang: str, provider: str | None = None, client: httpx.Client | None = None) -> dict:
    s = settings()
    provider = provider or s.tts_provider
    if provider in ("none", "browser"):
        raise SpeechError(503, "Server voice is off; the device voice is used")
    if s.local_only:
        raise SpeechError(403, "Local-only processing is on: the phone's own voice is used")
    if provider not in TTS_LANGS:
        raise SpeechError(400, f"Unknown TTS provider {provider}")
    if not configured(provider):
        raise SpeechError(503, f"{provider} text-to-speech is not configured (missing API key)")
    if lang not in TTS_LANGS[provider]:
        raise SpeechError(422, f"{provider} has no voice for '{lang}'")
    if not text.strip() or len(text) > 2500:
        raise SpeechError(400, "Text must be 1–2500 characters")
    c = client or httpx.Client(timeout=45)
    t0 = time.perf_counter()
    try:
        if provider == "sarvam":
            body = {"text": text, "language_code": TTS_LANGS["sarvam"][lang], "model": s.sarvam_tts_model}
            if s.sarvam_tts_speaker:
                body["speaker"] = s.sarvam_tts_speaker
            r = c.post("https://api.sarvam.ai/text-to-speech", headers={"api-subscription-key": s.sarvam_api_key}, json=body)
            _ok(r, "Sarvam TTS")
            audios = r.json().get("audios") or []
            if not audios:
                raise SpeechError(502, "Sarvam returned no audio")
            audio, mime = audios[0], "audio/wav"
        else:
            r = c.post(f"https://texttospeech.googleapis.com/v1/text:synthesize?key={s.google_api_key}",
                       json={"input": {"text": text}, "voice": {"languageCode": TTS_LANGS["google"][lang]}, "audioConfig": {"audioEncoding": "MP3"}})
            _ok(r, "Google TTS")
            audio, mime = r.json()["audioContent"], "audio/mpeg"
    except httpx.HTTPError as e:
        raise SpeechError(504, f"{provider} unreachable ({e.__class__.__name__})")
    finally:
        if client is None:
            c.close()
    return {"audio_base64": audio, "mime": mime, "provider": provider, "latency_ms": round((time.perf_counter() - t0) * 1000)}
