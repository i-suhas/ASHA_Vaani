"""Four-programme workflows: records with server-side filters, typed visit correction (immutable revisions),
follow-ups, vaccinations, Family Survey, persistent ANM alerts, maps, analytics and configuration status."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import String, func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..config import settings
from ..db import get_db
from ..models import (Alert, Appointment, Enrolment, FamilySurvey, Household, Patient, User, Vaccination, Village, Visit, VisitRevision, now)
from ..security import active_user, assert_village, audit, require, village_ids
from ..services import records as R
from ..services.voice.dates import today_local
from .common import household_out, patient_out, visit_out
from .patients import appointment_out, norm_name

router = APIRouter(prefix="/api", tags=["programmes"])
PROGS = ("ANC", "PNC_IMM", "NCD", "FAMILY")


@router.get("/programmes/summary")
def programmes_summary(user: User = Depends(active_user), db: Session = Depends(get_db)):
    return R.programme_summary(db, user)


@router.get("/programmes/schema")
def programmes_schema(user: User = Depends(active_user)):
    """Shared, versioned field registry consumed by the UI and the voice planner."""
    from ..services.voice.lexicon import deployment, grammar

    d, g = deployment(), grammar()
    return {"config_version": d["config_version"], "programmes": {
        "ANC": {"label": "Pregnancy (ANC)", "mandatory": ["name", "gestational_age", "bp"], "fields": ["gestational_age", "bp", "weight_kg", "hb", "symptom", "medicine", "vaccine"]},
        "PNC_IMM": {"label": "Immunisation (PNC)", "mandatory": ["name"], "fields": ["weight_kg", "symptom", "vaccine_event"]},
        "NCD": {"label": "BP Screening (NCD)", "mandatory": ["name", "bp"], "fields": ["bp", "glucose", "weight_kg", "symptom", "medicine"]},
        "FAMILY": {"label": "Family Survey", "mandatory": ["household", "consent"], "fields": ["member_count", "indicators"], "indicators": g["family_indicators"]["items"]}},
        "units": {"gestational_age": ["months", "weeks"], "bp": "mmHg", "weight_kg": "kg", "hb": "g/dL", "glucose": "mg/dL"},
        "vaccines": g["vaccines"]["catalogue"], "vaccine_source": g["vaccines"]["source"],
        "lexicon": [{"id": e["id"], "category": e["category"], "label": e["label"]} for e in d["lexicon"]]}


# ───────────────────────── records ─────────────────────────

@router.get("/records")
def records(programme: str | None = Query(default=None, pattern="^(ANC|PNC_IMM|NCD|FAMILY)$"), q: str | None = Query(default=None, max_length=60),
            village_id: uuid.UUID | None = None, status: str | None = Query(default=None, pattern="^(due|overdue|pending_review|incomplete|reviewed)$"),
            date_from: date | None = None, date_to: date | None = None, page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100),
            user: User = Depends(active_user), db: Session = Depends(get_db)):
    """All records or one programme; search by name/alias/house number/village; all filters server-side and scope-checked."""
    today = today_local()
    if programme == "FAMILY":
        st = R.scope(db, user, select(Household).options(selectinload(Household.village), selectinload(Household.members)).where(Household.status == "active"), Household.village_id)
        if village_id:
            st = st.where(Household.village_id == village_id)
        if q:
            st = st.join(Village, Village.id == Household.village_id).where(or_(Household.head_name.ilike(f"%{q}%"), Household.house_no.ilike(f"%{q}%"), Village.name.ilike(f"%{q}%")))
        total = db.scalar(select(func.count()).select_from(st.subquery()))
        rows = db.scalars(st.order_by(Household.head_name).offset((page - 1) * page_size).limit(page_size)).all()
        last = {}
        if rows:
            for s in db.scalars(select(FamilySurvey).where(FamilySurvey.household_id.in_([h.id for h in rows])).order_by(FamilySurvey.surveyed_on)):
                last[s.household_id] = s
        return {"total": total, "page": page, "page_size": page_size, "items": [
            {**household_out(h), "kind": "household", "members": len(h.members), "last_survey": R.survey_out(last[h.id]) if h.id in last else None} for h in rows]}
    st = select(Patient).options(selectinload(Patient.enrolments), selectinload(Patient.household).selectinload(Household.village)).where(Patient.status == "active")
    st = R.scope(db, user, st, Patient.village_id)
    if programme:
        st = st.where(Patient.id.in_(select(Enrolment.patient_id).where(Enrolment.programme == programme, Enrolment.active.is_(True))))
    if village_id:
        st = st.where(Patient.village_id == village_id)
    if q:
        nq = norm_name(q)
        st = st.join(Household, Household.id == Patient.household_id).join(Village, Village.id == Patient.village_id).where(or_(
            Patient.name_norm.ilike(f"%{nq}%"), Patient.name.ilike(f"%{q}%"), func.cast(Patient.aliases, String).ilike(f"%{q}%"),
            Household.house_no.ilike(f"%{q}%"), Village.name.ilike(f"%{q}%")))
    vq = select(Visit.patient_id)
    if programme:
        vq = vq.where(Visit.programme == programme)
    if status == "due":
        st = st.where(Patient.id.in_(select(Appointment.patient_id).where(Appointment.status == "scheduled", Appointment.due_date == today)))
    elif status == "overdue":
        st = st.where(Patient.id.in_(select(Appointment.patient_id).where(Appointment.status == "scheduled", Appointment.due_date < today)))
    elif status == "pending_review":
        st = st.where(Patient.id.in_(vq.where(Visit.review_status == "pending")))
    elif status == "incomplete":
        st = st.where(Patient.id.in_(vq.where(Visit.status == "incomplete")))
    elif status == "reviewed":
        st = st.where(Patient.id.in_(vq.where(Visit.review_status == "reviewed")))
    if date_from or date_to:
        dq = vq
        if date_from:
            dq = dq.where(Visit.visited_at >= datetime.combine(date_from, datetime.min.time(), tzinfo=timezone.utc))
        if date_to:
            dq = dq.where(Visit.visited_at < datetime.combine(date_to + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc))
        st = st.where(Patient.id.in_(dq))
    total = db.scalar(select(func.count()).select_from(st.subquery()))
    rows = db.scalars(st.order_by(Patient.name).offset((page - 1) * page_size).limit(page_size)).all()
    ids = [p.id for p in rows]
    latest, nxt = {}, {}
    if ids:
        lq = select(Visit).where(Visit.patient_id.in_(ids)).order_by(Visit.visited_at)
        if programme:
            lq = lq.where(Visit.programme == programme)
        for v in db.scalars(lq):
            latest[v.patient_id] = v
        for a in db.scalars(select(Appointment).where(Appointment.patient_id.in_(ids), Appointment.status == "scheduled").order_by(Appointment.due_date.desc())):
            nxt[a.patient_id] = a
    items = []
    for p in rows:
        lv, na = latest.get(p.id), nxt.get(p.id)
        items.append({**patient_out(p), "kind": "patient", "village": p.household.village.name if p.household and p.household.village else None,
                      "house_no": p.household.house_no if p.household else None,
                      "latest_visit": {"id": str(lv.id), "programme": lv.programme, "visited_at": lv.visited_at.isoformat(), "risk": lv.risk_level, "status": lv.status,
                                       "review": lv.review_status, "version": lv.version} if lv else None,
                      "next_followup": {"id": str(na.id), "title": na.title, "due_date": na.due_date.isoformat(), "overdue": na.due_date < today} if na else None})
    return {"total": total, "page": page, "page_size": page_size, "items": items}


@router.get("/patients/{pid}/timeline")
def timeline(pid: uuid.UUID, user: User = Depends(active_user), db: Session = Depends(get_db)):
    p = db.get(Patient, pid)
    if not p:
        raise HTTPException(404, "Patient not found")
    assert_village(db, user, p.village_id)
    vs = db.scalars(select(Visit).where(Visit.patient_id == pid).order_by(Visit.visited_at.desc())).all()
    revs = db.scalars(select(VisitRevision).where(VisitRevision.visit_id.in_([v.id for v in vs] or [uuid.uuid4()])).order_by(VisitRevision.created_at)).all()
    by_v: dict = {}
    for r in revs:
        by_v.setdefault(r.visit_id, []).append(R.revision_out(r))
    vac = db.scalars(select(Vaccination).where(Vaccination.patient_id == pid).order_by(Vaccination.created_at.desc())).all()
    appts = db.scalars(select(Appointment).where(Appointment.patient_id == pid).order_by(Appointment.due_date)).all()
    surveys = db.scalars(select(FamilySurvey).where(FamilySurvey.household_id == p.household_id).order_by(FamilySurvey.surveyed_on.desc())).all()
    alerts = db.scalars(select(Alert).where(Alert.patient_id == pid).order_by(Alert.created_at.desc())).all()
    return {"patient": patient_out(p), "visits": [{**visit_out(v), "revisions": by_v.get(v.id, [])} for v in vs], "vaccinations": [R.vaccination_out(x) for x in vac],
            "appointments": [appointment_out(a) for a in appts], "household_surveys": [R.survey_out(s) for s in surveys], "alerts": [R.alert_out(db, a) for a in alerts]}


# ───────────────────────── visit correction ─────────────────────────

class CorrectionField(BaseModel):
    field: str = Field(pattern="^(bp|gestational_month|gestational_week|glucose|symptom|medicine|weight_kg|hb|status)$")
    value: object
    negated: bool = False
    evidence_span: str | None = Field(default=None, max_length=240)
    source: str = "manual"


class CorrectionIn(BaseModel):
    version: int
    reason: str = Field(min_length=3, max_length=300)
    fields: list[CorrectionField] = Field(min_length=1, max_length=20)


@router.post("/visits/{vid}/correct")
def correct_visit(vid: uuid.UUID, body: CorrectionIn, request: Request, user: User = Depends(require("asha")), db: Session = Depends(get_db)):
    v = db.get(Visit, vid)
    if not v:
        raise HTTPException(404, "Visit not found")
    v, rev = R.correct_visit(db, user, v, [f.model_dump() for f in body.fields], body.reason, "manual", body.version, request)
    return {"visit": visit_out(v), "revision": R.revision_out(rev)}


@router.get("/visits/{vid}/revisions")
def visit_revisions(vid: uuid.UUID, user: User = Depends(active_user), db: Session = Depends(get_db)):
    v = db.get(Visit, vid)
    if not v:
        raise HTTPException(404, "Visit not found")
    assert_village(db, user, v.village_id)
    return [R.revision_out(r) for r in db.scalars(select(VisitRevision).where(VisitRevision.visit_id == vid).order_by(VisitRevision.revision))]


# ───────────────────────── follow-ups / tasks ─────────────────────────

@router.get("/followups")
def followups(which: str = Query(default="today", pattern="^(today|tomorrow|overdue|date)$"), on: date | None = None, user: User = Depends(active_user), db: Session = Depends(get_db)):
    return {"which": which, "today": today_local().isoformat(), "timezone": settings().app_timezone, "items": R.appointments_on(db, user, which, on)}


class FollowupIn(BaseModel):
    patient_id: uuid.UUID
    due_date: date
    kind: str = Field(default="follow_up", pattern="^(anc_checkup|vaccine|follow_up|ncd_screening|pnc_visit)$")
    title: str = Field(default="Follow-up visit", min_length=2, max_length=160)
    notes: str | None = Field(default=None, max_length=500)


@router.post("/followups", status_code=201)
def create_followup(body: FollowupIn, request: Request, user: User = Depends(require("asha", "anm")), db: Session = Depends(get_db)):
    p = db.get(Patient, body.patient_id)
    if not p:
        raise HTTPException(404, "Patient not found")
    return appointment_out(R.create_followup(db, user, p, body.due_date, body.kind, body.title, body.notes, request))


# ───────────────────────── vaccinations ─────────────────────────

@router.get("/vaccinations")
def vaccinations(patient_id: uuid.UUID | None = None, user: User = Depends(active_user), db: Session = Depends(get_db)):
    if patient_id:
        p = db.get(Patient, patient_id)
        if not p:
            raise HTTPException(404, "Patient not found")
        assert_village(db, user, p.village_id)
    return R.vaccination_backlog(db, user, patient_id)


class VaccinationIn(BaseModel):
    client_uuid: uuid.UUID | None = None
    patient_id: uuid.UUID
    vaccine: str = Field(max_length=40)
    dose: int | None = Field(default=None, ge=1, le=5)
    status: str = Field(pattern="^(administered|missed|declined)$")
    on_date: date | None = None


@router.post("/vaccinations", status_code=201)
def post_vaccination(body: VaccinationIn, request: Request, user: User = Depends(require("asha", "anm")), db: Session = Depends(get_db)):
    p = db.get(Patient, body.patient_id)
    if not p:
        raise HTTPException(404, "Patient not found")
    v = R.record_vaccination(db, user, p, body.vaccine, body.dose, body.status, body.on_date, "manual", body.client_uuid, request)
    return R.vaccination_out(v, p.name)


# ───────────────────────── households / family survey ─────────────────────────

class HouseholdPatch(BaseModel):
    version: int
    head_name: str | None = Field(default=None, min_length=2, max_length=120)
    house_no: str | None = Field(default=None, max_length=40)
    address: str | None = Field(default=None, max_length=240)
    status: str | None = Field(default=None, pattern="^(active|archived)$")


@router.patch("/households/{hid}")
def patch_household(hid: uuid.UUID, body: HouseholdPatch, request: Request, user: User = Depends(require("asha", "anm", "admin")), db: Session = Depends(get_db)):
    h = db.get(Household, hid)
    if not h:
        raise HTTPException(404, "Household not found")
    assert_village(db, user, h.village_id)
    if body.version != h.version:
        raise HTTPException(409, detail={"message": "This household changed on another device.", "current": household_out(h)})
    data = body.model_dump(exclude_unset=True, exclude={"version"})
    for k, v in data.items():
        setattr(h, k, v)
    h.version += 1
    audit(db, "household_updated", user, "household", h.id, request, fields=sorted(data))
    return {**household_out(h), "version": h.version}


class SurveyIn(BaseModel):
    client_uuid: uuid.UUID | None = None
    surveyed_on: date | None = None
    consent: bool
    indicators: dict[str, bool] = Field(default_factory=dict)
    member_count: int | None = Field(default=None, ge=1, le=40)
    notes: str | None = Field(default=None, max_length=1000)
    status: str = Field(default="complete", pattern="^(draft|complete)$")


@router.get("/households/{hid}/surveys")
def list_surveys(hid: uuid.UUID, user: User = Depends(active_user), db: Session = Depends(get_db)):
    h = db.get(Household, hid)
    if not h:
        raise HTTPException(404, "Household not found")
    assert_village(db, user, h.village_id)
    return [R.survey_out(s) for s in db.scalars(select(FamilySurvey).where(FamilySurvey.household_id == hid).order_by(FamilySurvey.surveyed_on.desc()))]


@router.post("/households/{hid}/surveys", status_code=201)
def post_survey(hid: uuid.UUID, body: SurveyIn, request: Request, user: User = Depends(require("asha")), db: Session = Depends(get_db)):
    h = db.get(Household, hid)
    if not h:
        raise HTTPException(404, "Household not found")
    if body.surveyed_on and body.surveyed_on > today_local():
        raise HTTPException(422, "Survey date is in the future")
    s = R.record_survey(db, user, h, body.surveyed_on or today_local(), body.consent, body.indicators, body.member_count, body.notes, body.status, "manual", body.client_uuid, request)
    return R.survey_out(s)


class SurveyPatch(BaseModel):
    version: int
    reason: str = Field(min_length=3, max_length=300)
    indicators: dict[str, bool] | None = None
    member_count: int | None = Field(default=None, ge=1, le=40)
    notes: str | None = Field(default=None, max_length=1000)
    status: str | None = Field(default=None, pattern="^(draft|complete)$")


@router.patch("/surveys/{sid}")
def patch_survey(sid: uuid.UUID, body: SurveyPatch, request: Request, user: User = Depends(require("asha")), db: Session = Depends(get_db)):
    s = db.get(FamilySurvey, sid)
    if not s:
        raise HTTPException(404, "Survey not found")
    assert_village(db, user, s.village_id)
    if body.version != s.version:
        raise HTTPException(409, detail={"message": "This survey changed on another device.", "current": R.survey_out(s)})
    changes = {}
    if body.indicators is not None:
        from ..services.voice.lexicon import grammar

        allowed = {i["key"] for i in grammar()["family_indicators"]["items"]}
        if set(body.indicators) - allowed:
            raise HTTPException(422, "Unknown survey indicator")
        new = {**s.indicators, **body.indicators}
        changes["indicators"] = {"old": s.indicators, "new": new}
        s.indicators = new
    for k in ("member_count", "notes", "status"):
        val = getattr(body, k)
        if val is not None and val != getattr(s, k):
            changes[k] = {"old": getattr(s, k), "new": val}
            setattr(s, k, val)
    if not changes:
        raise HTTPException(422, "Nothing changed")
    s.history = list(s.history or []) + [{"at": now().isoformat(), "actor": str(user.id), "reason": body.reason, "changes": changes}]
    s.version += 1
    audit(db, "survey_corrected", user, "family_survey", s.id, request, fields=sorted(changes))
    return R.survey_out(s)


# ───────────────────────── alerts ─────────────────────────

@router.get("/alerts")
def alerts(status: str | None = Query(default=None, pattern="^(open|acknowledged|resolved|active)$"), programme: str | None = None, village_id: uuid.UUID | None = None,
           user: User = Depends(active_user), db: Session = Depends(get_db)):
    st = R.scope(db, user, select(Alert), Alert.village_id)
    if user.role == "asha":
        st = st.where(Alert.raised_by == user.id)
    if status == "active":
        st = st.where(Alert.status != "resolved")
    elif status:
        st = st.where(Alert.status == status)
    if village_id:
        st = st.where(Alert.village_id == village_id)
    if programme:
        st = st.join(Visit, Visit.id == Alert.visit_id).where(Visit.programme == programme)
    rows = db.scalars(st.order_by(Alert.created_at.desc()).limit(300)).all()
    # one alert per (visit, kind) for display even when several ANMs were notified
    seen, out = set(), []
    for a in rows:
        k = (a.visit_id or a.id, a.kind, a.status)
        if k in seen:
            continue
        seen.add(k)
        out.append(R.alert_out(db, a))
    counts = {s: db.scalar(select(func.count()).select_from(R.scope(db, user, select(Alert).where(Alert.status == s), Alert.village_id).subquery())) for s in ("open", "acknowledged", "resolved")}
    return {"items": out, "counts": counts}


class AlertAction(BaseModel):
    note: str | None = Field(default=None, max_length=500)


@router.post("/alerts/{aid}/acknowledge")
def ack_alert(aid: uuid.UUID, body: AlertAction, request: Request, user: User = Depends(require("anm")), db: Session = Depends(get_db)):
    a = db.get(Alert, aid)
    if not a:
        raise HTTPException(404, "Alert not found")
    return R.alert_out(db, R.transition_alert(db, user, a, "acknowledged", body.note, request))


@router.post("/alerts/{aid}/resolve")
def resolve_alert(aid: uuid.UUID, body: AlertAction, request: Request, user: User = Depends(require("anm")), db: Session = Depends(get_db)):
    a = db.get(Alert, aid)
    if not a:
        raise HTTPException(404, "Alert not found")
    if not (body.note or "").strip():
        raise HTTPException(422, "Write what was done before resolving")
    return R.alert_out(db, R.transition_alert(db, user, a, "resolved", body.note, request))


# ───────────────────────── maps ─────────────────────────

@router.get("/maps/cases")
def map_cases(programme: str | None = Query(default=None, pattern="^(ANC|PNC_IMM|NCD|FAMILY)$"), status: str | None = Query(default=None, pattern="^(pending|flagged|all)$"),
              user: User = Depends(active_user), db: Session = Depends(get_db)):
    """Household markers in the caller's catchment only (never public). Worker GPS is not stored here."""
    today = today_local()
    st = R.scope(db, user, select(Household).options(selectinload(Household.members).selectinload(Patient.enrolments)).where(Household.lat.is_not(None)), Household.village_id)
    out = []
    for h in db.scalars(st.limit(2000)):
        members = [m for m in h.members if m.status == "active" and (not programme or programme == "FAMILY" or any(e.programme == programme and e.active for e in m.enrolments))]
        if not members and programme not in (None, "FAMILY"):
            continue
        pids = [m.id for m in members] or [uuid.uuid4()]
        flagged = db.scalar(select(func.count()).select_from(Visit).where(Visit.patient_id.in_(pids), Visit.review_status == "pending")) or 0
        due = db.scalar(select(func.count()).select_from(Appointment).where(Appointment.patient_id.in_(pids), Appointment.status == "scheduled", Appointment.due_date <= today)) or 0
        if status == "pending" and not due:
            continue
        if status == "flagged" and not flagged:
            continue
        out.append({"household_id": str(h.id), "head_name": h.head_name, "house_no": h.house_no, "lat": h.lat, "lng": h.lng, "accuracy_m": h.location_accuracy_m,
                    "members": [{"id": str(m.id), "name": m.name, "programmes": [e.programme for e in m.enrolments if e.active]} for m in members],
                    "due_or_overdue": due, "pending_review": flagged})
    return {"items": out, "count": len(out)}


@router.get("/maps/nearby")
def map_nearby(lat: float = Query(ge=-90, le=90), lng: float = Query(ge=-180, le=180), radius_km: float = Query(default=1.0, gt=0, le=10),
               user: User = Depends(active_user), db: Session = Depends(get_db)):
    return R.nearby(db, user, lat, lng, radius_km)


# ───────────────────────── analytics / status ─────────────────────────

@router.get("/analytics/overview")
def analytics(user: User = Depends(active_user), db: Session = Depends(get_db)):
    s = R.programme_summary(db, user)
    s["coverage"] = R.coverage(db, user)
    since = datetime.now(timezone.utc) - timedelta(days=30)
    vq = R.scope(db, user, select(Visit).where(Visit.visited_at >= since), Visit.village_id)
    if user.role == "asha":
        vq = vq.where(Visit.asha_id == user.id)
    vs = db.scalars(vq).all()
    s["visits_30d"] = {"total": len(vs), "by_risk": {k: sum(1 for v in vs if v.risk_level == k) for k in ("green", "amber", "red")},
                       "by_provenance": {k: sum(1 for v in vs if v.provenance == k) for k in ("manual", "voice")}, "incomplete": sum(1 for v in vs if v.status == "incomplete")}
    return s


@router.get("/config/status")
def config_status(user: User = Depends(active_user), db: Session = Depends(get_db)):
    """Provider/DB capability without secrets."""
    from sqlalchemy import text as sql

    from ..services import speech
    from ..services.voice import llm
    from ..services.voice.lexicon import deployment, grammar

    s = settings()
    postgis = bool(db.scalar(sql("SELECT count(*) FROM pg_extension WHERE extname='postgis'")))
    from ..models import RagDocument

    kb = db.scalar(select(func.count()).select_from(RagDocument)) or 0
    real_kb = db.scalar(select(func.count()).select_from(RagDocument).where(~RagDocument.title.ilike("%synthetic%"))) or 0
    from ..services.clinical import rules
    import hashlib
    import json as _j

    r = rules()
    return {"env": s.env, "timezone": s.app_timezone, "local_only": s.local_only, "data_processing_approved": s.data_processing_approved,
            "database": {"postgis": postgis, "nearby_method": "postgis ST_DWithin" if postgis else "Haversine fallback"},
            "auth_provider": s.auth_provider, "llm": llm.provider_status(), "speech": speech.status(),
            "knowledge_base": {"documents": kb, "non_synthetic_documents": real_kb, "ready": kb > 0,
                               "note": None if real_kb else "Only demo/synthetic or summary documents are loaded — not an approved clinical source set."},
            "rules": {"config_version": r["config_version"], "sha256": hashlib.sha256(_j.dumps(r, sort_keys=True).encode()).hexdigest()[:16],
                      "status": "demo values — not clinically validated"},
            "voice": {"tested_languages": grammar()["tested_languages"], "planner": "deterministic rules" + (" + " + llm.provider_status()["provider"] if llm.provider_status()["usable"] else ""),
                      "ui_languages": list(deployment()["languages"].keys())}}
