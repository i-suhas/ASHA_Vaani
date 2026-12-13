"""ASHA Vaani API. Run: uvicorn app.main:app --reload (from backend/)."""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from .config import ROOT, settings
from .db import engine
from .routers import admin, assistant, auth, geo, notify_sync, patients, programmes, rag, speech, visits, voice, config_versions
from .security import client_ip, decode_access, rate_limited
from .services import events
from .services import speech as speech_svc

log = logging.getLogger("asha")
VERSION = "3.3.0-finale"


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = settings()
    logging.basicConfig(level=s.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    problems = s.check()
    if problems:
        if s.is_production:
            raise RuntimeError("Refusing to start: " + "; ".join(problems))
        for p in problems:
            log.warning("CONFIG: %s", p)
    events.bind_loop(asyncio.get_running_loop())
    events.start_pg_listener()
    try:  # admin-approved threshold overrides (config versions)
        from .db import session_factory
        from .services.clinical import load_active_overrides

        with session_factory()() as db:
            load_active_overrides(db)
    except Exception as e:  # noqa: BLE001 — a missing table before migration must not stop the API
        log.warning("config versions not loaded: %s", e.__class__.__name__)
    yield


app = FastAPI(title="ASHA Vaani API", version=VERSION, lifespan=lifespan,
              description="Voice-first field app for ASHA workers. Built with purpose by Team_VoiceCode. "
                          "Clinical alerts come from deterministic rules; nothing here is a certified medical device.")
app.add_middleware(CORSMiddleware, allow_origins=settings().cors_list, allow_credentials=False, allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def guard(request: Request, call_next):
    is_tile = request.url.path.startswith("/api/tiles/")  # tiles have their own per-IP limit and are cacheable
    if request.url.path.startswith("/api/") and not is_tile and request.url.path not in ("/api/health", "/api/events", "/api/auth/refresh"):
        # /api/events and /api/auth/refresh carry their own unguessable credentials. Per session when signed in (many ASHAs can share one mobile-carrier IP), per IP otherwise.
        authz = request.headers.get("authorization", "")
        sid = None
        if authz.lower().startswith("bearer "):
            try:
                sid = decode_access(authz[7:]).get("sid")
            except Exception:
                sid = None
        key, limit = (f"sid:{sid}", settings().rate_limit_per_minute) if sid else (f"ip:{client_ip(request)}", settings().rate_limit_anon_per_minute)
        if rate_limited(key, limit):
            return JSONResponse({"detail": "Too many requests. Wait a minute and try again."}, status_code=429)
    t0 = time.perf_counter()
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Permissions-Policy"] = "microphone=(self), geolocation=(self), camera=()"
    if settings().is_production:
        resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.url.path.startswith("/api/") and not is_tile:
        resp.headers["Cache-Control"] = "no-store"
        # paths only — never query strings, bodies or phone numbers
        log.info("%s %s %s %.0fms", request.method, request.url.path, resp.status_code, (time.perf_counter() - t0) * 1000)
    return resp


for r in (auth, patients, visits, notify_sync, admin, geo, speech, rag, assistant, voice, programmes, config_versions):
    app.include_router(r.router)
app.include_router(rag.knowledge_router)


@app.get("/health", tags=["meta"])
@app.get("/api/health", tags=["meta"])
def health():
    s = settings()
    db_ok, vector = False, False
    try:
        with engine().connect() as c:
            c.execute(text("SELECT 1"))
            db_ok = True
            vector = bool(c.execute(text("SELECT 1 FROM pg_extension WHERE extname='vector'")).scalar())
    except Exception as e:
        log.error("health: database unreachable (%s)", e.__class__.__name__)
    sp = speech_svc.status()
    return JSONResponse(status_code=200 if db_ok else 503, content={
        "status": "ok" if db_ok else "degraded", "version": VERSION, "env": s.env, "database": db_ok, "pgvector": vector,
        "auth_provider": s.auth_provider, "data_processing_approved": s.data_processing_approved,
        "stt": {"provider": s.stt_provider, "configured": sp["stt"].get(s.stt_provider, {}).get("configured", False)},
        "tts": {"provider": s.tts_provider, "configured": sp["tts"].get(s.tts_provider, {}).get("configured", False)},
        "llm_configured": bool(s.llm_api_key) or s.llm_provider != "none", "llm_provider": s.llm_provider, "embeddings": s.embeddings_provider,
    })


# Serve the built PWA (npm run build → dist/) from the same origin when present.
DIST = ROOT / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            return JSONResponse({"detail": "Not found"}, status_code=404)
        f = (DIST / path).resolve()
        if path and f.is_file() and DIST.resolve() in f.parents:
            return FileResponse(f, headers={"Cache-Control": "no-cache"} if f.name in ("sw.js", "index.html", "precache.json") else None)
        return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})
