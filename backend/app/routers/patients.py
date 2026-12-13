"""Households, family members (patients), consent, appointments. All scoped to the caller's assigned villages."""
from __future__ import annotations

import re
import unicodedata
import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from ..db import get_db
from ..models import Appointment, Consent, Enrolment, Household, Measurement, Patient, User, Village, Visit, now
from ..security import active_user, assert_village, audit, require, village_ids
from .common import household_out, patient_out, visit_out

router = APIRouter(prefix="/api", tags=["patients"])

PROGRAMMES = {"ANC", "PNC_IMM", "NCD"}


def norm_name(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", s)).strip()


# ───────────────────────── households ─────────────────────────


class LocationIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0, le=100000)
    captured_at: datetime | None = None
    source: str = Field(default="gps", pattern="^(gps|manual)$")


class HouseholdIn(BaseModel):
    client_uuid: uuid.UUID | None = None
    village_id: uuid.UUID
    head_name: str = Field(min_length=2, max_length=120)
    house_no: str | None = Field(default=None, max_length=40)
    address: str | None = Field(default=None, max_length=240)
    location: LocationIn | None = None


def create_household(db: Session, user: User, body: HouseholdIn, request: Request | None = None) -> Household:
    assert_village(db, user, body.village_id)
    if body.client_uuid:
        existing = db.scalar(select(Household).where(Household.client_uuid == body.client_uuid))
        if existing:
            return existing
    h = Household(client_uuid=body.client_uuid, village_id=body.village_id, head_name=body.head_name.strip(), house_no=body.house_no, address=body.address, created_by=user.id)
    if body.location:
        _set_location(h, body.location)
    db.add(h)
    db.flush()
    audit(db, "household_created", user, "household", h.id, request)
    return h


def _set_location(h: Household, loc: LocationIn):
    h.lat, h.lng, h.location_accuracy_m = loc.lat, loc.lng, loc.accuracy_m
    h.location_at, h.location_source = loc.captured_at or now(), loc.source


@router.post("/households", status_code=201)
def post_household(body: HouseholdIn, request: Request, user: User = Depends(require("asha", "anm", "admin")), db: Session = Depends(get_db)):
    h = create_household(db, user, body, request)
    db.refresh(h)
    return household_out(h, members=True)


def _household_statuses(db: Session, hh_ids: list[uuid.UUID]) -> dict:
    """Area-map statuses: red/amber = a risk-flagged visit in the last 7 days, due = a scheduled appointment today or
    overdue, ok = visited in the last 30 days, gap = no visit in 30 days, none = no tracked members."""
    from datetime import date, timedelta as td

    if not hh_ids:
        return {}
    members: dict[uuid.UUID, list[uuid.UUID]] = {}
    for hid, pid in db.execute(select(Patient.household_id, Patient.id).where(Patient.household_id.in_(hh_ids))).all():
        members.setdefault(hid, []).append(pid)
    if not members:
        return {hid: "none" for hid in hh_ids}
    all_pids = [p for ps in members.values() for p in ps]
    recent: dict[uuid.UUID, tuple[str, datetime]] = {}
    for pid, risk, at in db.execute(select(Visit.patient_id, Visit.risk_level, Visit.visited_at).where(Visit.patient_id.in_(all_pids), Visit.visited_at >= now() - td(days=30))).all():
        if pid not in recent or at > recent[pid][1]:
            recent[pid] = (risk, at)
    due_hids = set(db.scalars(select(Patient.household_id).join(Appointment, Appointment.patient_id == Patient.id)
                              .where(Patient.household_id.in_(hh_ids), Appointment.status == "scheduled", Appointment.due_date <= date.today())).all())
    out = {}
    for hid in hh_ids:
        ps = members.get(hid) or []
        if not ps:
            out[hid] = "none"
            continue
        risks = [recent[p] for p in ps if p in recent]
        if any(r == "red" and (now() - at).total_seconds() < 7 * 86400 for r, at in risks):
            out[hid] = "red"
        elif any(r == "amber" and (now() - at).total_seconds() < 7 * 86400 for r, at in risks):
            out[hid] = "amber"
        elif hid in due_hids:
            out[hid] = "due"
        elif risks:
            out[hid] = "ok"
        else:
            out[hid] = "gap"
    return out


@router.get("/households")
def list_households(village_id: uuid.UUID | None = None, q: str | None = Query(default=None, max_length=60), user: User = Depends(active_user), db: Session = Depends(get_db)):
    stmt = select(Household).options(selectinload(Household.members).selectinload(Patient.enrolments), selectinload(Household.village))
    allowed = village_ids(db, user)
    if allowed is not None:
        stmt = stmt.where(Household.village_id.in_(allowed or [uuid.uuid4()]))
    if village_id:
        stmt = stmt.where(Household.village_id == village_id)
    if q:
        stmt = stmt.where(or_(Household.head_name.ilike(f"%{q}%"), Household.house_no.ilike(f"%{q}%")))
    rows = db.scalars(stmt.order_by(Household.head_name).limit(500)).all()
    statuses = _household_statuses(db, [h.id for h in rows])
    return [{**household_out(h, members=True), "status": statuses.get(h.id, "none")} for h in rows]


@router.get("/households/{hid}")
def get_household(hid: uuid.UUID, user: User = Depends(active_user), db: Session = Depends(get_db)):
    h = db.get(Household, hid)
    if not h:
        raise HTTPException(404, "Household not found")
    assert_village(db, user, h.village_id)
    return {**household_out(h, members=True), "status": _household_statuses(db, [h.id]).get(h.id, "none")}


@router.post("/households/{hid}/location")
def set_household_location(hid: uuid.UUID, body: LocationIn, request: Request, user: User = Depends(require("asha", "anm", "admin")), db: Session = Depends(get_db)):
    h = db.get(Household, hid)
    if not h:
        raise HTTPException(404, "Household not found")
    assert_village(db, user, h.village_id)
    _set_location(h, body)
    audit(db, "household_location_set", user, "household", h.id, request, accuracy_m=body.accuracy_m, source=body.source)
    return household_out(h)


# ───────────────────────── patients ─────────────────────────


class PatientIn(BaseModel):
    client_uuid: uuid.UUID | None = None
    household_id: uuid.UUID | None = None
    household_client_uuid: uuid.UUID | None = None  # offline: the household created earlier in the same sync queue
    name: str = Field(min_length=2, max_length=120)
    aliases: list[str] = Field(default_factory=list, max_length=6)
    sex: str | None = Field(default=None, pattern="^[FMO]$")
    birth_year: int | None = Field(default=None, ge=1900, le=2100)
    relation: str | None = Field(default=None, max_length=40)
    phone: str | None = Field(default=None, max_length=16)
    rch_id: str | None = Field(default=None, max_length=20)
    programmes: list[str] = Field(default_factory=list)
    lmp_date: date | None = None
    allow_duplicate: bool = False
    consent_care_records: bool  # consent must be recorded at registration


def create_patient(db: Session, user: User, body: PatientIn, request: Request | None = None) -> Patient:
    h = db.get(Household, body.household_id) if body.household_id else \
        db.scalar(select(Household).where(Household.client_uuid == body.household_client_uuid)) if body.household_client_uuid else None
    if not h:
        raise HTTPException(404, "Household not found")
    assert_village(db, user, h.village_id)
    if not body.consent_care_records:
        raise HTTPException(422, "Record the person's consent before registering them")
    if body.client_uuid:
        existing = db.scalar(select(Patient).where(Patient.client_uuid == body.client_uuid))
        if existing:
            return existing
    bad = set(body.programmes) - PROGRAMMES
    if bad:
        raise HTTPException(422, f"Unknown programme {bad}")
    nn = norm_name(body.name)
    if not body.allow_duplicate:
        dup = db.scalar(select(Patient).where(Patient.village_id == h.village_id, Patient.name_norm == nn, Patient.status == "active",
                                              or_(Patient.birth_year.is_(None), Patient.birth_year == body.birth_year)))
        if dup:
            raise HTTPException(409, detail={"message": "A person with this name is already registered in this village", "existing": patient_out(dup)})
    p = Patient(client_uuid=body.client_uuid, household_id=h.id, village_id=h.village_id, name=body.name.strip(), name_norm=nn, aliases=body.aliases,
                sex=body.sex, birth_year=body.birth_year, relation=body.relation, phone=body.phone, rch_id=body.rch_id, lmp_date=body.lmp_date, created_by=user.id)
    if body.lmp_date:
        from datetime import timedelta

        p.edd_date = body.lmp_date + timedelta(days=280)
    p.enrolments = [Enrolment(programme=c) for c in body.programmes]
    db.add(p)
    db.flush()
    db.add(Consent(patient_id=p.id, purpose="care_records", granted=True, recorded_by=user.id))
    audit(db, "patient_created", user, "patient", p.id, request, programmes=body.programmes)
    return p


@router.post("/patients", status_code=201)
def post_patient(body: PatientIn, request: Request, user: User = Depends(require("asha", "anm", "admin")), db: Session = Depends(get_db)):
    p = create_patient(db, user, body, request)
    db.refresh(p)
    return patient_out(p)


@router.get("/patients")
def list_patients(q: str | None = Query(default=None, max_length=60), village_id: uuid.UUID | None = None, programme: str | None = None,
                  user: User = Depends(active_user), db: Session = Depends(get_db)):
    stmt = select(Patient).options(selectinload(Patient.enrolments)).where(Patient.status == "active")
    allowed = village_ids(db, user)
    if allowed is not None:
        stmt = stmt.where(Patient.village_id.in_(allowed or [uuid.uuid4()]))
    if village_id:
        stmt = stmt.where(Patient.village_id == village_id)
    if q:
        stmt = stmt.where(or_(Patient.name_norm.ilike(f"%{norm_name(q)}%"), Patient.name.ilike(f"%{q}%")))
    if programme:
        stmt = stmt.join(Enrolment).where(Enrolment.programme == programme, Enrolment.active.is_(True))
    return [patient_out(p) for p in db.scalars(stmt.order_by(Patient.name).limit(1000))]


@router.get("/patients/{pid}/schemes")
def patient_schemes(pid: uuid.UUID, user: User = Depends(require("asha", "anm")), db: Session = Depends(get_db)):
    """Government schemes this person may be eligible for, from their own record. Deterministic, with sources."""
    from ..services import schemes

    p = db.get(Patient, pid)
    if not p:
        raise HTTPException(404, "Patient not found")
    assert_village(db, user, p.village_id)
    po = patient_out(p)
    v = db.get(Village, p.village_id)
    items = schemes.suggest(po.get("sex"), po.get("birth_year"), po.get("programmes") or [],
                            date.fromisoformat(po["lmp_date"]) if po.get("lmp_date") else None, v.state if v else None)
    return {"patient_id": str(p.id), "items": items, "reviewed": schemes.catalogue()["reviewed"],
            "note": "First check from the record only. 'Confirmed' = eligibility follows from the record; 'Potential' = likely — verify with documents before promising anything. Amounts and rules can change — see each source."}


@router.get("/patients/{pid}")
def get_patient(pid: uuid.UUID, request: Request, user: User = Depends(active_user), db: Session = Depends(get_db)):
    p = db.get(Patient, pid)
    if not p:
        raise HTTPException(404, "Patient not found")
    assert_village(db, user, p.village_id)
    visits = db.scalars(select(Visit).where(Visit.patient_id == pid).order_by(Visit.visited_at.desc()).limit(100)).all()
    measurements = db.scalars(select(Measurement).where(Measurement.patient_id == pid, Measurement.kind.in_(["bp_systolic", "bp_diastolic", "gestational_month", "weight_kg", "hb"]))
                              .order_by(Measurement.measured_at)).all()
    appts = db.scalars(select(Appointment).where(Appointment.patient_id == pid).order_by(Appointment.due_date)).all()
    consents = db.scalars(select(Consent).where(Consent.patient_id == pid).order_by(Consent.created_at)).all()
    audit(db, "patient_viewed", user, "patient", pid, request)
    return {
        **patient_out(p, full=True),
        "household": household_out(p.household),
        "visits": [visit_out(v) for v in visits],
        "measurements": [{"kind": m.kind, "value": m.value_num, "at": m.measured_at.isoformat()} for m in measurements],
        "appointments": [appointment_out(a) for a in appts],
        "consents": [{"purpose": c.purpose, "granted": c.granted, "at": c.created_at.isoformat()} for c in consents],
    }


class PatientPatch(BaseModel):
    version: int
    name: str | None = Field(default=None, min_length=2, max_length=120)
    aliases: list[str] | None = None
    birth_year: int | None = Field(default=None, ge=1900, le=2100)
    phone: str | None = Field(default=None, max_length=16)
    rch_id: str | None = Field(default=None, max_length=20)
    programmes: list[str] | None = None
    lmp_date: date | None = None
    status: str | None = Field(default=None, pattern="^(active|moved|deceased)$")


@router.patch("/patients/{pid}")
def patch_patient(pid: uuid.UUID, body: PatientPatch, request: Request, user: User = Depends(require("asha", "anm", "admin")), db: Session = Depends(get_db)):
    p = db.get(Patient, pid)
    if not p:
        raise HTTPException(404, "Patient not found")
    assert_village(db, user, p.village_id)
    if body.version != p.version:
        raise HTTPException(409, detail={"message": "This record was changed on another device. Review the latest version.", "current": patient_out(p)})
    data = body.model_dump(exclude_unset=True, exclude={"version", "programmes"})
    for k, v in data.items():
        setattr(p, k, v)
    if body.name:
        p.name_norm = norm_name(body.name)
    if body.programmes is not None:
        if set(body.programmes) - PROGRAMMES:
            raise HTTPException(422, "Unknown programme")
        have = {e.programme: e for e in p.enrolments}
        for code, e in have.items():
            e.active = code in body.programmes
        for code in set(body.programmes) - set(have):
            p.enrolments.append(Enrolment(programme=code))
    p.version += 1
    audit(db, "patient_updated", user, "patient", p.id, request, fields=sorted(data.keys()))
    return patient_out(p)


class ConsentIn(BaseModel):
    purpose: str = Field(pattern="^(care_records|reminders|voice_processing)$")
    granted: bool


@router.post("/patients/{pid}/consents", status_code=201)
def record_consent(pid: uuid.UUID, body: ConsentIn, request: Request, user: User = Depends(require("asha", "anm")), db: Session = Depends(get_db)):
    p = db.get(Patient, pid)
    if not p:
        raise HTTPException(404, "Patient not found")
    assert_village(db, user, p.village_id)
    db.add(Consent(patient_id=pid, purpose=body.purpose, granted=body.granted, recorded_by=user.id))
    audit(db, "consent_" + ("granted" if body.granted else "withdrawn"), user, "patient", pid, request, purpose=body.purpose)
    return {"ok": True}


# ───────────────────────── appointments / follow-ups ─────────────────────────


def appointment_out(a: Appointment) -> dict:
    return {"id": str(a.id), "patient_id": str(a.patient_id), "village_id": str(a.village_id), "assigned_to": str(a.assigned_to) if a.assigned_to else None,
            "kind": a.kind, "title": a.title, "due_date": a.due_date.isoformat(), "status": a.status, "notes": a.notes,
            "referral_id": str(a.referral_id) if a.referral_id else None}


class AppointmentIn(BaseModel):
    patient_id: uuid.UUID
    kind: str = Field(pattern="^(anc_checkup|vaccine|follow_up|ncd_screening|pnc_visit)$")
    title: str = Field(min_length=2, max_length=160)
    due_date: date
    notes: str | None = Field(default=None, max_length=500)


@router.post("/appointments", status_code=201)
def create_appointment(body: AppointmentIn, request: Request, user: User = Depends(require("asha", "anm")), db: Session = Depends(get_db)):
    p = db.get(Patient, body.patient_id)
    if not p:
        raise HTTPException(404, "Patient not found")
    assert_village(db, user, p.village_id)
    a = Appointment(patient_id=p.id, village_id=p.village_id, assigned_to=user.id if user.role == "asha" else None, kind=body.kind, title=body.title,
                    due_date=body.due_date, notes=body.notes, created_by=user.id)
    db.add(a)
    db.flush()
    audit(db, "appointment_created", user, "appointment", a.id, request, kind=body.kind)
    return appointment_out(a)


@router.get("/appointments")
def list_appointments(status: str = "scheduled", kind: str | None = None, due_before: date | None = None, user: User = Depends(active_user), db: Session = Depends(get_db)):
    stmt = select(Appointment).where(Appointment.status == status)
    allowed = village_ids(db, user)
    if allowed is not None:
        stmt = stmt.where(Appointment.village_id.in_(allowed or [uuid.uuid4()]))
    if kind:
        stmt = stmt.where(Appointment.kind == kind)
    if due_before:
        stmt = stmt.where(Appointment.due_date <= due_before)
    rows = db.scalars(stmt.order_by(Appointment.due_date).limit(500)).all()
    names = {p.id: p.name for p in db.scalars(select(Patient).where(Patient.id.in_({a.patient_id for a in rows})))} if rows else {}
    return [{**appointment_out(a), "patient_name": names.get(a.patient_id)} for a in rows]


class AppointmentPatch(BaseModel):
    status: str | None = Field(default=None, pattern="^(scheduled|done|missed|cancelled)$")
    due_date: date | None = None
    notes: str | None = Field(default=None, max_length=500)


@router.patch("/appointments/{aid}")
def patch_appointment(aid: uuid.UUID, body: AppointmentPatch, request: Request, user: User = Depends(require("asha", "anm")), db: Session = Depends(get_db)):
    a = db.get(Appointment, aid)
    if not a:
        raise HTTPException(404, "Not found")
    assert_village(db, user, a.village_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(a, k, v)
    audit(db, "appointment_updated", user, "appointment", a.id, request, status=a.status)
    return appointment_out(a)


@router.get("/villages")
def my_villages(user: User = Depends(active_user), db: Session = Depends(get_db)):
    from .common import village_out

    allowed = village_ids(db, user)
    stmt = select(Village).order_by(Village.state, Village.district, Village.name)
    if allowed is not None:
        stmt = stmt.where(Village.id.in_(allowed or [uuid.uuid4()]))
    return [village_out(v) for v in db.scalars(stmt)]
