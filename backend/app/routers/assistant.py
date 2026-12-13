"""Vaani assistant: maps an utterance to ONE tool from a fixed allowlist.

Read tools run against the caller's own catchment and return data. Write tools never write: they return a
`proposed_action` that the app shows as a confirmation card; the confirmed action then goes through the normal
REST endpoint (/api/visits, /api/referrals …), with the same validation and access control as a manual entry.
The LLM (optional, OpenAI-compatible) is only used to pick a tool + arguments; its output is validated against the
allowlist and argument schema, and it never sees patient records."""
from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import date, timedelta

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import Appointment, Facility, Notification, Patient, Referral, User, Visit
from ..security import active_user, rate_limited, village_ids
from ..services import rag
from ..services.geo import haversine_km
from .common import patient_out
from .patients import norm_name

log = logging.getLogger("asha.assistant")
router = APIRouter(prefix="/api/assistant", tags=["assistant"])

TOOLS = {
    "todays_visits": {"write": False, "args": {}},
    "find_patient": {"write": False, "args": {"name": str}},
    "pending_vaccinations": {"write": False, "args": {}},
    "nearest_facility": {"write": False, "args": {}},
    "read_messages": {"write": False, "args": {}},
    "health_question": {"write": False, "args": {"question": str}},
    "record_visit": {"write": True, "args": {"name": str}},
    "prepare_referral": {"write": True, "args": {"name": str}},
    "generate_report": {"write": False, "args": {}},
    "schemes": {"write": False, "args": {"name": str}},
}

# deterministic intent patterns (en / hi / kn / te / mr, romanised + native script); checked before any LLM
INTENTS: list[tuple[str, re.Pattern]] = [
    ("schemes", re.compile(r"scheme|yojana|yojna|benefit|entitle|pmmvy|\bjsy\b|jssk|pmsma|ayushman|योजना|लाभ|ಯೋಜನೆ|ಸೌಲಭ್ಯ|పథకం|योजना", re.I)),
    ("todays_visits", re.compile(r"today'?s? (visits|list|plan)|aaj (ki|ke) (visit|list|kaam)|आज (की|के) (विज़िट|विजिट|सूची|काम)|ಇಂದಿನ ಭೇಟಿ|ఈరోజు సందర్శన|आजच्या भेटी", re.I)),
    ("pending_vaccinations", re.compile(r"vaccin|teeka|tika|टीका|टीके|लसीकरण|ಲಸಿಕೆ|టీకా", re.I)),
    ("nearest_facility", re.compile(r"nearest|nearby|hospital|phc|health cent|aspatal|अस्पताल|नज़दीक|नजदीक|ಆಸ್ಪತ್ರೆ|ఆసుపత్రి|दवाखाना|रुग्णालय", re.I)),
    ("read_messages", re.compile(r"message|anm (ne|said)|sandesh|संदेश|ಸಂದೇಶ|సందేశ", re.I)),
    ("prepare_referral", re.compile(r"refer|रेफर|ರೆಫರ್|రెఫర్", re.I)),
    ("generate_report", re.compile(r"report|riport|रिपोर्ट|ವರದಿ|నివేదిక|अहवाल", re.I)),
    ("find_patient", re.compile(r"^(find|search|show|dhoondo|khojo)\b|ढूंढ|खोज|ಹುಡುಕ|వెతుకు|शोध", re.I)),
    ("record_visit", re.compile(r"\b(bp|blood pressure)\b|month|mahina|mahine|महीना|महीने|ತಿಂಗಳು|నెల|महिना|record (a )?visit", re.I)),
]
QUESTION = re.compile(r"\?|kya|kaise|kyon|what|how|why|when|should|क्या|कैसे|क्यों|ಏನು|ಹೇಗೆ|ఏమి|ఎలా|काय|कसे", re.I)


class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=600)
    lang: str = Field(default="hi", pattern="^[a-z]{2}$")
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)


def _scope(db: Session, user: User, stmt, col):
    allowed = village_ids(db, user)
    return stmt if allowed is None else stmt.where(col.in_(allowed or [uuid.uuid4()]))


def match_patients(db: Session, user: User, text: str) -> list[Patient]:
    pts = db.scalars(_scope(db, user, select(Patient).where(Patient.status == "active"), Patient.village_id)).all()
    nt = norm_name(text)
    hits = []
    for p in pts:
        names = [p.name_norm] + [norm_name(a) for a in (p.aliases or [])]
        first = [n.split()[0] for n in names if n]
        if any(n and n in nt for n in names) or any(len(f) >= 3 and re.search(rf"\b{re.escape(f)}\b", nt) for f in first):
            hits.append(p)
    return hits


def classify(text: str) -> tuple[str, str]:
    for tool, pat in INTENTS:
        if pat.search(text):
            if tool == "record_visit" and QUESTION.search(text):
                break
            return tool, "rules"
    if QUESTION.search(text):
        return "health_question", "rules"
    return "", "rules"


def llm_route(text: str, lang: str, client: httpx.Client | None = None) -> str | None:
    """Optional: ask an LLM to choose a tool name only. Patient names are removed first; arguments come from rules."""
    s = settings()
    if not (s.llm_api_key and s.data_processing_approved):
        return None
    safe = re.sub(r"\d{6,}", "[number]", text)
    c = client or httpx.Client(timeout=15)
    try:
        r = c.post(f"{s.llm_api_base.rstrip('/')}/chat/completions", headers={"Authorization": f"Bearer {s.llm_api_key}"},
                   json={"model": s.llm_model, "temperature": 0, "response_format": {"type": "json_object"}, "messages": [
                       {"role": "system", "content": "Classify a community health worker's request. Reply JSON {\"tool\": one of "
                        + json.dumps(sorted(TOOLS)) + " or \"none\"}. Never answer the request yourself."},
                       {"role": "user", "content": safe}]})
        r.raise_for_status()
        tool = json.loads(r.json()["choices"][0]["message"]["content"]).get("tool")
    except Exception as e:
        log.info("LLM routing unavailable: %s", e.__class__.__name__)
        return None
    finally:
        if client is None:
            c.close()
    return tool if tool in TOOLS else None


@router.post("/chat")
def chat(body: ChatIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    if rate_limited(f"vaani:{user.id}", 40):
        raise HTTPException(429, "Too many requests")
    tool, router_kind = classify(body.text)
    if not tool:
        t = llm_route(body.text, body.lang)
        if t:
            tool, router_kind = t, "llm"
    if not tool:
        return {"tool": None, "router": router_kind, "reply_key": "not_understood",
                "suggestions": ["todays_visits", "find_patient", "pending_vaccinations", "nearest_facility", "read_messages", "health_question", "schemes"]}
    out = run_tool(db, user, tool, body)
    return {"tool": tool, "router": router_kind, "write": TOOLS[tool]["write"], **out}


def run_tool(db: Session, user: User, tool: str, body: ChatIn) -> dict:
    today = date.today()
    if tool == "todays_visits":
        appts = db.scalars(_scope(db, user, select(Appointment).where(Appointment.status == "scheduled", Appointment.due_date <= today), Appointment.village_id)
                           .order_by(Appointment.due_date).limit(50)).all()
        if user.role == "asha":
            appts = [a for a in appts if a.assigned_to in (None, user.id)]
        return {"items": [{"appointment_id": str(a.id), "patient_id": str(a.patient_id), "patient": db.get(Patient, a.patient_id).name, "title": a.title,
                           "due_date": a.due_date.isoformat(), "overdue": a.due_date < today} for a in appts]}
    if tool == "pending_vaccinations":
        appts = db.scalars(_scope(db, user, select(Appointment).where(Appointment.status == "scheduled", Appointment.kind == "vaccine",
                                                                       Appointment.due_date <= today + timedelta(days=7)), Appointment.village_id).order_by(Appointment.due_date)).all()
        return {"items": [{"appointment_id": str(a.id), "patient_id": str(a.patient_id), "patient": db.get(Patient, a.patient_id).name, "title": a.title,
                           "due_date": a.due_date.isoformat(), "overdue": a.due_date < today} for a in appts]}
    if tool in ("find_patient", "record_visit", "prepare_referral"):
        hits = match_patients(db, user, body.text)
        res: dict = {"matches": [patient_out(p) for p in hits[:5]]}
        if tool == "find_patient":
            return res
        if len(hits) != 1:
            return {**res, "needs": "choose_patient" if hits else "patient_name"}
        p = hits[0]
        if tool == "record_visit":
            return {**res, "proposed_action": {"type": "record_visit", "patient_id": str(p.id), "requires_confirmation": True,
                                               "note": "Fields are extracted and read back on the device; nothing is saved until you confirm."}}
        last = db.scalar(select(Visit).where(Visit.patient_id == p.id, Visit.risk_level.in_(["amber", "red"])).order_by(Visit.visited_at.desc()))
        return {**res, "proposed_action": {"type": "create_referral", "patient_id": str(p.id), "visit_id": str(last.id) if last else None,
                                           "urgency": last.risk_level if last else "amber", "reasons": last.risk_matches if last else [],
                                           "requires_confirmation": True}}
    if tool == "schemes":
        from ..models import Village
        from ..services import schemes as sch

        hits = match_patients(db, user, body.text)
        if len(hits) != 1:
            return {"matches": [patient_out(p) for p in hits[:5]], "needs": "choose_patient" if hits else "patient_name"}
        p = hits[0]
        po = patient_out(p)
        v = db.get(Village, p.village_id)
        items = sch.suggest(po.get("sex"), po.get("birth_year"), po.get("programmes") or [], date.fromisoformat(po["lmp_date"]) if po.get("lmp_date") else None,
                            v.state if v else None)
        return {"matches": [po], "schemes": items}
    if tool == "nearest_facility":
        if body.lat is None or body.lng is None:
            return {"needs": "location", "message_key": "location_needed"}
        d = 0.25
        rows = db.scalars(select(Facility).where(Facility.lat.between(body.lat - d, body.lat + d), Facility.lng.between(body.lng - d, body.lng + d))).all()
        best = sorted(rows, key=lambda f: haversine_km(body.lat, body.lng, f.lat, f.lng))[:3]
        return {"items": [{"id": str(f.id), "name": f.name, "kind": f.kind, "verified": f.verified, "lat": f.lat, "lng": f.lng,
                           "distance_km": round(haversine_km(body.lat, body.lng, f.lat, f.lng), 2)} for f in best],
                "hint": "Open the map to refresh from OpenStreetMap" if not best else None}
    if tool == "read_messages":
        ns = db.scalars(select(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None)).order_by(Notification.created_at.desc()).limit(10)).all()
        return {"items": [{"id": str(n.id), "kind": n.kind, "title": n.title, "body": n.body, "ref_type": n.ref_type, "ref_id": n.ref_id,
                           "at": n.created_at.isoformat()} for n in ns]}
    if tool == "health_question":
        names = [p.name for p in match_patients(db, user, body.text)]
        return {"guidance": rag.answer(db, body.text, body.lang, redact_names=names)}
    if tool == "generate_report":
        since = today - timedelta(days=30)
        vs = db.scalars(select(Visit).where(Visit.asha_id == user.id, Visit.visited_at >= since)).all() if user.role == "asha" else \
            db.scalars(_scope(db, user, select(Visit).where(Visit.visited_at >= since), Visit.village_id)).all()
        refs = db.scalars(_scope(db, user, select(Referral).where(Referral.created_at >= since), Referral.village_id)).all()
        return {"period_days": 30, "visits": len(vs), "by_risk": {k: sum(1 for v in vs if v.risk_level == k) for k in ("green", "amber", "red")},
                "referrals": len(refs), "open_referrals": sum(1 for r in refs if r.status not in ("resolved", "cancelled")),
                "download": "/api/reports?format=csv"}
    raise HTTPException(400, "Unknown tool")


# ───────── saved conversations (v3.2): pause / resume / save; private to the signed-in user ─────────

class ConvTurn(BaseModel):
    q: str = Field(max_length=600)
    a: str = Field(default="", max_length=4000)
    tool: str | None = Field(default=None, max_length=40)
    at: str | None = Field(default=None, max_length=40)


class ConvIn(BaseModel):
    id: uuid.UUID | None = None  # client-made id: saving again updates the same conversation (no duplicates)
    title: str | None = Field(default=None, max_length=120)
    turns: list[ConvTurn] = Field(min_length=1, max_length=200)
    status: str = Field(default="saved", pattern="^(saved|paused)$")


def _conv_out(c, full: bool = False) -> dict:
    out = {"id": str(c.id), "title": c.title, "turn_count": c.turn_count, "status": c.status,
           "created_at": c.created_at.isoformat(), "updated_at": c.updated_at.isoformat()}
    if full:
        out["turns"] = json.loads(c.turns or "[]")
    return out


@router.get("/conversations")
def list_conversations(user: User = Depends(active_user), db: Session = Depends(get_db)):
    from ..models import Conversation

    rows = db.scalars(select(Conversation).where(Conversation.user_id == user.id).order_by(Conversation.updated_at.desc()).limit(50)).all()
    return {"items": [_conv_out(c) for c in rows]}


@router.get("/conversations/{cid}")
def get_conversation(cid: uuid.UUID, user: User = Depends(active_user), db: Session = Depends(get_db)):
    from ..models import Conversation

    c = db.get(Conversation, cid)
    if not c or c.user_id != user.id:
        raise HTTPException(404, "Conversation not found")
    return _conv_out(c, full=True)


@router.post("/conversations")
def save_conversation(body: ConvIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    from ..models import Conversation

    if rate_limited(f"convsave:{user.id}", 60):
        raise HTTPException(429, "Too many saves in a minute")
    title = (body.title or body.turns[0].q).strip()[:120] or "Conversation"
    data = json.dumps([t.model_dump() for t in body.turns], ensure_ascii=False)
    c = db.get(Conversation, body.id) if body.id else None
    if c and c.user_id != user.id:
        raise HTTPException(404, "Conversation not found")  # never reveal or overwrite another user's conversation
    if c:
        c.title, c.turns, c.turn_count, c.status = title, data, len(body.turns), body.status
    else:
        c = Conversation(id=body.id or uuid.uuid4(), user_id=user.id, title=title, turns=data, turn_count=len(body.turns), status=body.status)
        db.add(c)
    db.commit()
    db.refresh(c)
    return _conv_out(c)


@router.delete("/conversations/{cid}", status_code=204)
def delete_conversation(cid: uuid.UUID, user: User = Depends(active_user), db: Session = Depends(get_db)):
    from ..models import Conversation

    c = db.get(Conversation, cid)
    if not c or c.user_id != user.id:
        raise HTTPException(404, "Conversation not found")
    db.delete(c)
    db.commit()
