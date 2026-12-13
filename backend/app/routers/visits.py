"""Clinical visits (idempotent by client_uuid), ANM review, referrals with the closed loop and message thread."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Appointment, Assignment, Measurement, Patient, Referral, ReferralMessage, User, Visit, now
from ..security import active_user, assert_village, audit, require, village_ids
from ..services import clinical
from .common import notify, referral_out, visit_out

router = APIRouter(prefix="/api", tags=["visits", "referrals"])


class FieldIn(BaseModel):
    field: str = Field(pattern="^(bp|gestational_month|gestational_week|glucose|symptom|vaccine|medicine|weight_kg|hb|status|child_age_weeks)$")
    value: object
    evidence_span: str | None = Field(default=None, max_length=240)
    confidence: float | None = Field(default=None, ge=0, le=1)
    negated: bool = False
    source: str | None = None


class VisitIn(BaseModel):
    client_uuid: uuid.UUID
    patient_id: uuid.UUID | None = None
    patient_client_uuid: uuid.UUID | None = None  # offline: patient registered earlier in the same sync queue
    programme: str = Field(pattern="^(ANC|PNC_IMM|NCD)$")
    visited_at: datetime
    fields: list[FieldIn] = Field(max_length=60)
    transcript_masked: str | None = Field(default=None, max_length=2000)
    client_risk_level: str | None = Field(default=None, pattern="^(green|amber|red)$")
    confirmed: bool  # the ASHA confirmed the read-back; nothing is saved without it
    provenance: str = Field(default="manual", pattern="^(manual|voice)$")


def _patient(db: Session, pid: uuid.UUID | None, cuid: uuid.UUID | None) -> Patient:
    p = db.get(Patient, pid) if pid else db.scalar(select(Patient).where(Patient.client_uuid == cuid)) if cuid else None
    if not p:
        raise HTTPException(404, "Patient not found")
    return p


def anms_for(db: Session, village_id: uuid.UUID, asha: User | None) -> list[User]:
    if asha and asha.supervisor_id:
        sup = db.get(User, asha.supervisor_id)
        if sup and sup.status == "active":
            return [sup]
    return list(db.scalars(select(User).join(Assignment, Assignment.user_id == User.id).where(Assignment.village_id == village_id, User.role == "anm", User.status == "active")))


def create_visit(db: Session, user: User, body: VisitIn, request: Request | None = None) -> tuple[Visit, bool]:
    """Returns (visit, created). Repeating the same client_uuid returns the stored visit unchanged."""
    existing = db.scalar(select(Visit).where(Visit.client_uuid == body.client_uuid))
    if existing:
        if existing.asha_id != user.id and user.role != "admin":
            raise HTTPException(409, "Duplicate visit id")
        return existing, False
    if not body.confirmed:
        raise HTTPException(422, "Visits are saved only after the ASHA confirms the read-back")
    p = _patient(db, body.patient_id, body.patient_client_uuid)
    assert_village(db, user, p.village_id)
    if body.visited_at.tzinfo is None:  # naive timestamps are taken as UTC
        body.visited_at = body.visited_at.replace(tzinfo=timezone.utc)
    if body.visited_at > now() + timedelta(minutes=10):
        raise HTTPException(422, "Visit time is in the future")
    fields = [f.model_dump() for f in body.fields]
    inp = clinical.validate_fields(fields)
    risk = clinical.evaluate(body.programme, inp)
    v = Visit(client_uuid=body.client_uuid, patient_id=p.id, village_id=p.village_id, asha_id=user.id, programme=body.programme, visited_at=body.visited_at,
              transcript_masked=body.transcript_masked, fields=fields, risk_level=risk["level"], risk_matches=risk["matched"], rules_version=risk["rules_version"],
              client_risk_level=body.client_risk_level, review_status="pending" if risk["level"] != "green" else "none", provenance=body.provenance)
    # mandatory fields missing → saved, but clearly INCOMPLETE (never shown as complete)
    v.missing_fields = clinical.missing_mandatory(body.programme, fields)
    v.status = "incomplete" if v.missing_fields else "complete"
    db.add(v)
    db.flush()
    for f in fields:
        ev = (f.get("evidence_span") or "")[:240]
        if f["field"] == "bp":
            db.add(Measurement(visit_id=v.id, patient_id=p.id, kind="bp_systolic", value_num=f["value"]["systolic"], unit="mmHg", negated=f["negated"], evidence=ev, measured_at=body.visited_at))
            db.add(Measurement(visit_id=v.id, patient_id=p.id, kind="bp_diastolic", value_num=f["value"]["diastolic"], unit="mmHg", negated=f["negated"], evidence=ev, measured_at=body.visited_at))
        elif f["field"] == "gestational_month":
            db.add(Measurement(visit_id=v.id, patient_id=p.id, kind="gestational_month", value_num=f["value"], negated=f["negated"], evidence=ev, measured_at=body.visited_at))
        elif f["field"] == "gestational_week":
            db.add(Measurement(visit_id=v.id, patient_id=p.id, kind="gestational_week", value_num=f["value"], unit="weeks", negated=f["negated"], evidence=ev, measured_at=body.visited_at))
        elif f["field"] == "glucose":
            db.add(Measurement(visit_id=v.id, patient_id=p.id, kind="glucose", value_num=float(f["value"]["value"]), unit="mg/dL",
                               value_text=(f["value"].get("timing") or None), negated=False, evidence=ev, measured_at=body.visited_at))
        elif f["field"] in ("weight_kg", "hb"):
            db.add(Measurement(visit_id=v.id, patient_id=p.id, kind=f["field"], value_num=float(f["value"]), unit="kg" if f["field"] == "weight_kg" else "g/dL",
                               negated=f["negated"], evidence=ev, measured_at=body.visited_at))
        elif f["field"] in ("symptom", "vaccine", "medicine"):
            db.add(Measurement(visit_id=v.id, patient_id=p.id, kind=f["field"], value_text=str(f["value"])[:64], negated=f["negated"], evidence=ev, measured_at=body.visited_at))
    if risk["level"] != "green":
        from ..services.records import raise_alert

        for anm in anms_for(db, p.village_id, user):
            notify(db, anm.id, "visit_flagged", f"{risk['level'].upper()}: {p.name}", ", ".join(m["rule_id"] for m in risk["matched"]), "visit", v.id)
        raise_alert(db, user, "visit_flagged", risk["level"], p, v, f"{risk['level'].upper()}: {p.name}", "; ".join(m["reason"] for m in risk["matched"]), notify_anm=False)
    audit(db, "visit_created", user, "visit", v.id, request, risk=risk["level"], rules=[m["rule_id"] for m in risk["matched"]])
    return v, True


@router.post("/visits")
def post_visit(body: VisitIn, request: Request, user: User = Depends(require("asha")), db: Session = Depends(get_db)):
    v, created = create_visit(db, user, body, request)
    return {"created": created, "visit": visit_out(v)}


@router.get("/visits")
def list_visits(patient_id: uuid.UUID | None = None, flagged: bool = False, review_status: str | None = None, since: date | None = None,
                limit: int = Query(default=200, le=1000), user: User = Depends(active_user), db: Session = Depends(get_db)):
    stmt = select(Visit)
    allowed = village_ids(db, user)
    if allowed is not None:
        stmt = stmt.where(Visit.village_id.in_(allowed or [uuid.uuid4()]))
    if user.role == "asha":
        stmt = stmt.where(Visit.asha_id == user.id)
    if patient_id:
        stmt = stmt.where(Visit.patient_id == patient_id)
    if flagged:
        stmt = stmt.where(Visit.risk_level != "green")
    if review_status:
        stmt = stmt.where(Visit.review_status == review_status)
    if since:
        stmt = stmt.where(Visit.visited_at >= datetime.combine(since, datetime.min.time()))
    rows = db.scalars(stmt.order_by(Visit.visited_at.desc()).limit(limit)).all()
    names = {p.id: p.name for p in db.scalars(select(Patient).where(Patient.id.in_({v.patient_id for v in rows})))} if rows else {}
    return [{**visit_out(v), "patient_name": names.get(v.patient_id)} for v in rows]


@router.get("/visits/{vid}")
def get_visit(vid: uuid.UUID, user: User = Depends(active_user), db: Session = Depends(get_db)):
    v = db.get(Visit, vid)
    if not v:
        raise HTTPException(404, "Visit not found")
    assert_village(db, user, v.village_id)
    if user.role == "asha" and v.asha_id != user.id:
        raise HTTPException(403, "Not your visit")
    return visit_out(v)


class ReviewIn(BaseModel):
    action: str = Field(pattern="^(acknowledged|visit_today|refer_phc|refer_chc|call_108|no_action)$")
    note: str | None = Field(default=None, max_length=500)


@router.post("/visits/{vid}/review")
def review_visit(vid: uuid.UUID, body: ReviewIn, request: Request, user: User = Depends(require("anm")), db: Session = Depends(get_db)):
    v = db.get(Visit, vid)
    if not v:
        raise HTTPException(404, "Visit not found")
    assert_village(db, user, v.village_id)
    v.review_status, v.review_action, v.review_note, v.reviewed_by, v.reviewed_at = "reviewed", body.action, body.note, user.id, now()
    from ..models import Alert

    for al in db.scalars(select(Alert).where(Alert.visit_id == v.id, Alert.status != "resolved")):
        al.status, al.resolved_by, al.resolved_at, al.resolution_note = "resolved", user.id, now(), f"Reviewed: {body.action}"
        al.acknowledged_by = al.acknowledged_by or user.id
        al.acknowledged_at = al.acknowledged_at or now()
    p = db.get(Patient, v.patient_id)
    notify(db, v.asha_id, "visit_reviewed", f"ANM: {body.action.replace('_', ' ')} — {p.name if p else ''}", body.note, "visit", v.id)
    audit(db, "visit_reviewed", user, "visit", v.id, request, review_action=body.action)
    return visit_out(v)


# ───────────────────────── referrals ─────────────────────────

STATUSES = ["created", "sent", "acknowledged", "under_review", "follow_up_assigned", "resolved"]
TRANSITIONS = {
    "asha": {"created": {"sent", "cancelled"}, "follow_up_assigned": {"resolved"}},
    "anm": {"sent": {"acknowledged"}, "acknowledged": {"under_review", "follow_up_assigned", "resolved"}, "under_review": {"follow_up_assigned", "resolved"},
            "follow_up_assigned": {"resolved"}},
}


class ReferralIn(BaseModel):
    client_uuid: uuid.UUID | None = None
    patient_id: uuid.UUID | None = None
    patient_client_uuid: uuid.UUID | None = None
    visit_id: uuid.UUID | None = None
    visit_client_uuid: uuid.UUID | None = None
    urgency: str = Field(pattern="^(emergency|urgent|routine)$")
    facility_id: uuid.UUID | None = None
    facility_name: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=1000)
    send_now: bool = False  # create + send in one confirmed step


def create_referral(db: Session, user: User, body: ReferralIn, request: Request | None = None) -> tuple[Referral, bool]:
    if body.client_uuid:
        existing = db.scalar(select(Referral).where(Referral.client_uuid == body.client_uuid))
        if existing:
            return existing, False
    p = _patient(db, body.patient_id, body.patient_client_uuid)
    assert_village(db, user, p.village_id)
    reasons = []
    if body.visit_client_uuid and not body.visit_id:
        cv = db.scalar(select(Visit).where(Visit.client_uuid == body.visit_client_uuid))
        if not cv:
            raise HTTPException(404, "Visit not found")
        body.visit_id = cv.id
    if body.visit_id:
        v = db.get(Visit, body.visit_id)
        if not v or v.patient_id != p.id:
            raise HTTPException(422, "Visit does not belong to this patient")
        reasons = [{"rule_id": m["rule_id"], "text": m["reason"], "observation": m.get("observation"), "source": m.get("source")} for m in v.risk_matches]
    anms = anms_for(db, p.village_id, user)
    r = Referral(client_uuid=body.client_uuid, patient_id=p.id, visit_id=body.visit_id, village_id=p.village_id, created_by=user.id, anm_id=anms[0].id if anms else None,
                 urgency=body.urgency, facility_id=body.facility_id, facility_name=body.facility_name, reasons=reasons, note=body.note, status="created")
    db.add(r)
    db.flush()
    db.add(ReferralMessage(referral_id=r.id, author_id=user.id, kind="status", status_to="created", body=body.note))
    if body.send_now:
        _transition(db, user, r, "sent", None)
    audit(db, "referral_created", user, "referral", r.id, request, urgency=body.urgency, sent=body.send_now)
    return r, True


def _transition(db: Session, user: User, r: Referral, to: str, note: str | None, due: date | None = None):
    allowed = TRANSITIONS.get(user.role or "", {}).get(r.status, set())
    if to not in allowed:
        raise HTTPException(409, f"Cannot move a referral from {r.status} to {to} as {user.role}")
    if user.role == "anm" and r.anm_id and r.anm_id != user.id:
        r.anm_id = user.id  # another ANM of the same village picked it up
    r.status = to
    r.version += 1
    db.add(ReferralMessage(referral_id=r.id, author_id=user.id, kind="status", status_to=to, body=note))
    p = db.get(Patient, r.patient_id)
    pname = p.name if p else ""
    if to == "sent":
        targets = [r.anm_id] if r.anm_id else [a.id for a in anms_for(db, r.village_id, None)]
        for t in targets:
            notify(db, t, "referral_received", f"New {r.urgency} referral: {pname}", note or r.facility_name, "referral", r.id)
    elif to == "follow_up_assigned":
        a = Appointment(patient_id=r.patient_id, village_id=r.village_id, assigned_to=r.created_by, kind="follow_up", title=f"Referral follow-up: {pname}",
                        due_date=due or (date.today() + timedelta(days=1)), notes=note, referral_id=r.id, created_by=user.id)
        db.add(a)
        notify(db, r.created_by, "referral_update", f"Follow-up assigned: {pname}", note, "referral", r.id)
    elif user.role == "anm":
        notify(db, r.created_by, "referral_update", f"Referral {to.replace('_', ' ')}: {pname}", note, "referral", r.id)
    elif r.anm_id:
        notify(db, r.anm_id, "referral_update", f"Referral {to.replace('_', ' ')}: {pname}", note, "referral", r.id)


def _get_ref(db: Session, user: User, rid: uuid.UUID) -> Referral:
    r = db.get(Referral, rid)
    if not r:
        raise HTTPException(404, "Referral not found")
    assert_village(db, user, r.village_id)
    if user.role == "asha" and r.created_by != user.id:
        raise HTTPException(403, "Not your referral")
    return r


@router.post("/referrals", status_code=201)
def post_referral(body: ReferralIn, request: Request, user: User = Depends(require("asha")), db: Session = Depends(get_db)):
    r, _ = create_referral(db, user, body, request)
    return referral_out(db, r)


@router.get("/referrals")
def list_referrals(status: str | None = None, open_only: bool = False, user: User = Depends(active_user), db: Session = Depends(get_db)):
    stmt = select(Referral)
    allowed = village_ids(db, user)
    if allowed is not None:
        stmt = stmt.where(Referral.village_id.in_(allowed or [uuid.uuid4()]))
    if user.role == "asha":
        stmt = stmt.where(Referral.created_by == user.id)
    if user.role == "anm":
        stmt = stmt.where(Referral.status != "created", or_(Referral.anm_id == user.id, Referral.anm_id.is_(None)))
    if status:
        stmt = stmt.where(Referral.status == status)
    if open_only:
        stmt = stmt.where(Referral.status.notin_(["resolved", "cancelled"]))
    return [referral_out(db, r) for r in db.scalars(stmt.order_by(Referral.updated_at.desc()).limit(300))]


@router.get("/referrals/{rid}")
def get_referral(rid: uuid.UUID, user: User = Depends(active_user), db: Session = Depends(get_db)):
    return referral_out(db, _get_ref(db, user, rid))


class StatusIn(BaseModel):
    status: str = Field(pattern="^(sent|acknowledged|under_review|follow_up_assigned|resolved|cancelled)$")
    version: int
    note: str | None = Field(default=None, max_length=1000)
    follow_up_due: date | None = None


@router.patch("/referrals/{rid}/status")
def patch_referral_status(rid: uuid.UUID, body: StatusIn, request: Request, user: User = Depends(require("asha", "anm")), db: Session = Depends(get_db)):
    r = _get_ref(db, user, rid)
    if body.version != r.version:
        raise HTTPException(409, detail={"message": "This referral changed on another device", "current": referral_out(db, r)})
    _transition(db, user, r, body.status, body.note, body.follow_up_due)
    audit(db, "referral_status", user, "referral", r.id, request, to=body.status)
    return referral_out(db, r)


class MessageIn(BaseModel):
    kind: str = Field(pattern="^(message|clarification|response|call_108)$")
    body: str = Field(min_length=1, max_length=1000)


@router.post("/referrals/{rid}/messages", status_code=201)
def post_referral_message(rid: uuid.UUID, body: MessageIn, request: Request, user: User = Depends(require("asha", "anm")), db: Session = Depends(get_db)):
    r = _get_ref(db, user, rid)
    if r.status == "created" and user.role == "anm":
        raise HTTPException(409, "Referral not sent yet")
    db.add(ReferralMessage(referral_id=r.id, author_id=user.id, kind=body.kind, body=body.body))
    r.updated_at = now()
    p = db.get(Patient, r.patient_id)
    target = r.created_by if user.role == "anm" else r.anm_id
    if target:
        title = {"clarification": "ANM asks a question", "response": "Reply", "call_108": "108 called", "message": "Message"}[body.kind]
        notify(db, target, "referral_message", f"{title}: {p.name if p else ''}", body.body, "referral", r.id)
    audit(db, "referral_message", user, "referral", r.id, request, kind=body.kind)
    db.flush()
    db.refresh(r)
    return referral_out(db, r)
