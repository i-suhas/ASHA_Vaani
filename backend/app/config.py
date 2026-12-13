"""All configuration comes from environment variables (see backend/.env.example). No secrets in code."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    env: str = "development"  # development | test | demo (public hackathon demo, synthetic data, on-screen OTP) | production
    database_url: str = "postgresql+psycopg://asha:asha@localhost:5432/asha_vaani"
    secret_key: str = ""
    field_encryption_key: str = ""  # Fernet key for phone numbers / RCH ids at rest
    access_ttl_min: int = 60
    refresh_ttl_days: int = 14
    cors_origins: str = "http://localhost:5173,http://localhost:4173"
    public_app_url: str = ""
    log_level: str = "INFO"

    # authentication
    auth_provider: str = "firebase"  # firebase | twilio | supabase | dev
    firebase_project_id: str = ""
    firebase_web_api_key: str = ""  # public web config, served to the PWA
    firebase_auth_domain: str = ""
    firebase_app_id: str = ""
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_verify_service_sid: str = ""
    bootstrap_admin_phones: str = ""  # comma-separated E.164 numbers that become administrators on first login
    otp_max_requests_per_hour: int = 5
    otp_max_verify_attempts: int = 5
    otp_ttl_seconds: int = 300
    otp_resend_seconds: int = 30

    # data handling: identifiable audio / text may go to external AI only when approved
    data_processing_approved: bool = False

    # speech
    stt_provider: str = "sarvam"  # sarvam | whisper | google | wispr
    tts_provider: str = "sarvam"  # sarvam | google | none (browser synthesis on the device)
    sarvam_api_key: str = ""
    sarvam_stt_model: str = "saaras:v4"  # verified 2026-12 at docs.sarvam.ai (saaras:v3 = legacy fallback)
    sarvam_stt_mode: str = "codemix"  # transcribe | codemix | translit | verbatim | translate
    sarvam_tts_model: str = "bulbul:v4-flash"  # verified 2026-12 (bulbul:v3 = fallback)
    sarvam_tts_speaker: str = ""
    whisper_api_base: str = "https://api.openai.com/v1"
    whisper_api_key: str = ""
    whisper_model: str = "whisper-1"
    google_api_key: str = ""
    wispr_api_key: str = ""
    wispr_api_base: str = "https://platform-api.wisprflow.ai"
    retain_audio: bool = False

    # LLM (any OpenAI-compatible endpoint: OpenAI, Gemini's OpenAI endpoint, Groq, a local server)
    llm_api_base: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"

    # Voice planner LLM (optional; rules work without any LLM). Provider output is data, never authority.
    llm_provider: str = "none"  # none | gemini | ollama | openai (OpenAI-compatible, settings above)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash-lite"
    gemini_api_base: str = "https://generativelanguage.googleapis.com/v1beta"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:4b"
    llm_timeout_s: float = 8.0
    local_only: bool = False  # true: never send text/audio to cloud AI; only local providers (Ollama, faster-whisper)
    # optional local speech (pip install faster-whisper); only reported available when actually importable
    stt_failover: str = ""  # comma list tried in order when the primary STT is down, e.g. "local_whisper" (never a provider not configured)
    whisper_local_model: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    app_timezone: str = "Asia/Kolkata"
    plan_ttl_minutes: int = 15
    # Supabase (optional auth provider + hosted Postgres). Service-role key is server-side only.
    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_jwt_secret: str = ""  # legacy HS256 projects; new projects verify via JWKS
    supabase_jwt_audience: str = "authenticated"

    # RAG embeddings
    embeddings_provider: str = "local"  # local (sentence-transformers) | openai (compatible /embeddings) | none
    embedding_model: str = "intfloat/multilingual-e5-small"
    embedding_dim: int = 384
    embeddings_api_base: str = "https://api.openai.com/v1"
    embeddings_api_key: str = ""
    rag_pdf_dir: str = str(BACKEND_DIR / "knowledge" / "pdfs")

    # maps (public OSM services by default; use your own instances in production)
    overpass_url: str = "https://overpass-api.de/api/interpreter"
    osrm_url: str = "https://router.project-osrm.org"
    nominatim_url: str = "https://nominatim.openstreetmap.org"
    osm_user_agent: str = "ASHA-Vaani/3.3 (https://asha-vaani.example.org)"
    tile_url: str = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    tile_cache_dir: str = ""  # default: backend/.tile_cache

    rate_limit_per_minute: int = 300  # per signed-in session
    rate_limit_anon_per_minute: int = 120  # per IP, requests without a session (sign-in screens)
    events_backend: str = "memory"  # memory | postgres (LISTEN/NOTIFY across several API processes)
    trust_proxy: bool = False  # true only behind a reverse proxy you control (Render, Railway, nginx) so X-Forwarded-For is honest

    @field_validator("database_url")
    @classmethod
    def _driver(cls, v: str) -> str:
        # Render/Heroku style URLs → psycopg 3 driver
        if v.startswith("postgres://"):
            v = "postgresql://" + v[len("postgres://"):]
        if v.startswith("postgresql://"):
            v = "postgresql+psycopg://" + v[len("postgresql://"):]
        return v

    @property
    def fernet_key(self) -> bytes:
        """Phone numbers are always encrypted at rest. A valid Fernet key is used as is; any other secret (for example a
        host-generated random value) is stretched with SHA-256; with no key at all, a key is derived from SECRET_KEY."""
        import base64
        import hashlib

        k = (self.field_encryption_key or "").strip()
        if k:
            try:
                from cryptography.fernet import Fernet

                Fernet(k.encode())
                return k.encode()
            except Exception:
                pass
        return base64.urlsafe_b64encode(hashlib.sha256((k or "asha-vaani-field-key:" + self.secret_key).encode()).digest())

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def check(self) -> list[str]:
        """Fatal misconfigurations. Production refuses to start with these."""
        problems = []
        if not self.secret_key or len(self.secret_key) < 32:
            problems.append("SECRET_KEY must be at least 32 characters")
        if self.is_production and self.auth_provider == "dev":
            problems.append("AUTH_PROVIDER=dev is not allowed in production")
        if self.is_production and not self.field_encryption_key:
            problems.append("FIELD_ENCRYPTION_KEY is required in production")
        return problems


@lru_cache
def settings() -> Settings:
    return Settings()
