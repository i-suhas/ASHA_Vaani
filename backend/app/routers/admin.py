"""Administrator workspace (role & catchment assignment, villages, verified facilities) and ANM supervision."""
from __future__ import annotations

import csv
import io
import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Appointment, Assignment, Facility, Patient, Referral, User, Village, Visit, now
from ..security import active_user, audit, normalise_phone, phone_hash, require, village_ids
from .common import user_out, village_out

router = APIRouter(prefix="/api", tags=["admin", "anm", "reports"])


# ───────────────────────── administrator ─────────────────────────


@router.get("/admin/users")
def admin_users(status: str | None = None, admin: User = Depends(require("admin")), db: Session = Depends(get_db)):
    stmt = select(User).order_by(User.created_at.desc())
    if status:
        stmt = stmt.where(User.status == status)
    return [user_out(db, u) for u in db.scalars(stmt)]


class InviteIn(BaseModel):
    country_code: str = "+91"
    phone: str
    name: str = Field(min_length=2, max_length=120)
    role: str = Field(pattern="^(asha|anm|admin)$")


@router.post("/admin/users", status_code=201)
def admin_invite(body: InviteIn, request: Request, admin: User = Depends(require("admin")), db: Session = Depends(get_db)):
    """Pre-registers a phone number with a role; the person then signs in with OTP."""
    phone = normalise_phone(body.country_code, body.phone)
    if db.scalar(select(User).where(User.phone_hash == phone_hash(phone))):
        raise HTTPException(409, "This number is already registered")
    u = User(phone_hash=phone_hash(phone), phone=phone, name=body.name, role=body.role, status="active")
    db.add(u)
    db.flush()
    audit(db, "user_invited", admin, "user", u.id, request, role=body.role)
    return user_out(db, u)


class UserPatch(BaseModel):
    role: str | None = Field(default=None, pattern="^(asha|anm|admin)$")
    status: str | None = Field(default=None, pattern="^(pending|active|disabled)$")
    name: str | None = Field(default=None, min_length=2, max_length=120)
    supervisor_id: uuid.UUID | None = None
    village_ids: list[uuid.UUID] | None = None


@router.patch("/admin/users/{uid}")
def admin_patch_user(uid: uuid.UUID, body: UserPatch, request: Request, admin: User = Depends(require("admin")), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404, "User not found")
    if u.id == admin.id and (body.role not in (None, "admin") or body.status == "disabled"):
        raise HTTPException(409, "You cannot remove your own administrator access")
    if body.role:
        u.role = body.role
        if u.status == "pending":
            u.status = "active"
    if body.status:
        if body.status == "active" and not (body.role or u.role):
            raise HTTPException(422, "Assign a role before activating")
        u.status = body.status
    if body.name:
        u.name = body.name
    if body.supervisor_id is not None:
        sup = db.get(User, body.supervisor_id)
        if not sup or sup.role != "anm":
            raise HTTPException(422, "Supervisor must be an ANM")
        u.supervisor_id = sup.id
    if body.village_ids is not None:
        for a in list(u.assignments):
            if a.village_id not in body.village_ids:
                db.delete(a)
        have = {a.village_id for a in u.assignments}
        for vid in body.village_ids:
            if vid not in have:
                if not db.get(Village, vid):
                    raise HTTPException(422, "Unknown village")
                db.add(Assignment(user_id=u.id, village_id=vid, assigned_by=admin.id))
    audit(db, "user_updated", admin, "user", u.id, request, role=u.role, status=u.status, villages=len(body.village_ids or []))
    db.flush()
    db.refresh(u)
    return user_out(db, u)


class VillageIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    block: str | None = Field(default=None, max_length=120)
    district: str = Field(min_length=2, max_length=120)
    state: str = Field(min_length=2, max_length=80)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)


@router.get("/admin/villages")
def admin_villages(admin: User = Depends(require("admin")), db: Session = Depends(get_db)):
    return [village_out(v) for v in db.scalars(select(Village).order_by(Village.state, Village.district, Village.name))]


@router.post("/admin/villages", status_code=201)
def admin_create_village(body: VillageIn, request: Request, admin: User = Depends(require("admin")), db: Session = Depends(get_db)):
    if db.scalar(select(Village).where(Village.name == body.name, Village.district == body.district, Village.state == body.state)):
        raise HTTPException(409, "Village already exists")
    v = Village(**body.model_dump(), created_by=admin.id)
    db.add(v)
    db.flush()
    audit(db, "village_created", admin, "village", v.id, request)
    return village_out(v)


class FacilityIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    kind: str = Field(pattern="^(sub_centre|phc|chc|district_hospital|hospital|clinic|anganwadi|other)$")
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    phone: str | None = Field(default=None, max_length=32)
    notes: str | None = Field(default=None, max_length=500)


@router.post("/admin/facilities", status_code=201)
def admin_create_facility(body: FacilityIn, request: Request, admin: User = Depends(require("admin")), db: Session = Depends(get_db)):
    f = Facility(**body.model_dump(), source="admin", verified=True, verified_by=admin.id, verified_at=now())
    db.add(f)
    db.flush()
    audit(db, "facility_created", admin, "facility", f.id, request)
    return {"id": str(f.id)}


@router.get("/admin/facilities")
def admin_list_facilities(verified: bool | None = None, q: str | None = Query(default=None, max_length=60), admin: User = Depends(require("admin")), db: Session = Depends(get_db)):
    stmt = select(Facility)
    if verified is not None:
        stmt = stmt.where(Facility.verified.is_(verified))
    if q:
        stmt = stmt.where(Facility.name.ilike(f"%{q}%"))
    rows = db.scalars(stmt.order_by(Facility.verified.desc(), Facility.name).limit(300)).all()
    return [{"id": str(f.id), "name": f.name, "kind": f.kind, "lat": f.lat, "lng": f.lng, "source": f.source, "verified": f.verified, "phone": f.phone, "notes": f.notes} for f in rows]


class VerifyIn(BaseModel):
    verified: bool
    kind: str | None = Field(default=None, pattern="^(sub_centre|phc|chc|district_hospital|hospital|clinic|anganwadi|other)$")
    phone: str | None = Field(default=None, max_length=32)
    notes: str | None = Field(default=None, max_length=500)


@router.patch("/admin/facilities/{fid}")
def admin_verify_facility(fid: uuid.UUID, body: VerifyIn, request: Request, admin: User = Depends(require("admin")), db: Session = Depends(get_db)):
    f = db.get(Facility, fid)
    if not f:
        raise HTTPException(404, "Facility not found")
    f.verified = body.verified
    f.verified_by, f.verified_at = (admin.id, now()) if body.verified else (None, None)
    for k in ("kind", "phone", "notes"):
        if getattr(body, k) is not None:
            setattr(f, k, getattr(body, k))
    audit(db, "facility_verified" if body.verified else "facility_unverified", admin, "facility", f.id, request)
    return {"ok": True}


# ───────────────────────── ANM supervision ─────────────────────────


@router.get("/anm/workers")
def anm_workers(user: User = Depends(require("anm", "admin")), db: Session = Depends(get_db)):
    allowed = village_ids(db, user)
    stmt = select(User).where(User.role == "asha")
    if allowed is not None:
        stmt = stmt.join(Assignment, Assignment.user_id == User.id).where(Assignment.village_id.in_(allowed or [uuid.uuid4()])).distinct()
    since = now() - timedelta(days=30)
    out = []
    for u in db.scalars(stmt):
        vs = db.execute(select(Visit.risk_level, func.count()).where(Visit.asha_id == u.id, Visit.visited_at >= since).group_by(Visit.risk_level)).all()
        out.append({**user_out(db, u), "visits_30d": sum(n for _, n in vs), "flagged_30d": sum(n for lvl, n in vs if lvl != "green"),
                    "last_visit_at": (lambda t: t.isoformat() if t else None)(db.scalar(select(func.max(Visit.visited_at)).where(Visit.asha_id == u.id)))})
    return out


@router.get("/anm/dashboard")
def anm_dashboard(days: int = Query(default=30, ge=1, le=365), programme: str | None = None, user: User = Depends(require("anm", "admin")), db: Session = Depends(get_db)):
    allowed = village_ids(db, user)
    vfilter = (lambda col: col.in_(allowed or [uuid.uuid4()])) if allowed is not None else (lambda col: True)
    since = now() - timedelta(days=days)
    vq = select(Visit).where(vfilter(Visit.village_id), Visit.visited_at >= since)
    if programme:
        vq = vq.where(Visit.programme == programme)
    visits = db.scalars(vq).all()
    reviewed = [v for v in visits if v.reviewed_at]
    hours = sorted((v.reviewed_at - v.created_at).total_seconds() / 3600 for v in reviewed)
    refs = db.scalars(select(Referral).where(vfilter(Referral.village_id), Referral.status != "created")).all()
    overdue = [r for r in refs if r.status == "sent" and (now() - r.updated_at) > timedelta(hours=2 if r.urgency != "routine" else 24)]
    coverage = []
    vlist = db.scalars(select(Village).where(vfilter(Village.id))).all()
    for vil in vlist:
        total = db.scalar(select(func.count()).select_from(Patient).where(Patient.village_id == vil.id, Patient.status == "active")) or 0
        seen = db.scalar(select(func.count(func.distinct(Visit.patient_id))).where(Visit.village_id == vil.id, Visit.visited_at >= now() - timedelta(days=30))) or 0
        coverage.append({"village_id": str(vil.id), "village": vil.name, "patients": total, "visited_30d": seen, "pct": round(100 * seen / total) if total else None})
    due_vaccines = db.scalar(select(func.count()).select_from(Appointment).where(vfilter(Appointment.village_id), Appointment.kind == "vaccine",
                                                                                Appointment.status == "scheduled", Appointment.due_date <= date.today() + timedelta(days=7))) or 0
    return {
        "period_days": days,
        "visits": len(visits),
        "by_risk": {lvl: sum(1 for v in visits if v.risk_level == lvl) for lvl in ("red", "amber", "green")},
        "pending_review": sum(1 for v in visits if v.review_status == "pending"),
        "median_review_hours": round(hours[len(hours) // 2], 1) if hours else None,
        "referrals_by_status": {s: sum(1 for r in refs if r.status == s) for s in ("sent", "acknowledged", "under_review", "follow_up_assigned", "resolved")},
        "overdue_referrals": len(overdue),
        "vaccines_due_7d": due_vaccines,
        "coverage": coverage,
        "computed_at": now().isoformat(),
    }


# ───────────────────────── reports ─────────────────────────


@router.get("/reports")
def reports(start: date | None = None, end: date | None = None, format: str = Query(default="json", pattern="^(json|csv)$"),
            user: User = Depends(active_user), db: Session = Depends(get_db)):
    end = end or date.today()
    start = start or end - timedelta(days=30)
    allowed = village_ids(db, user)
    stmt = select(Visit, Patient, Village).join(Patient, Patient.id == Visit.patient_id).join(Village, Village.id == Visit.village_id).where(
        Visit.visited_at >= datetime.combine(start, datetime.min.time(), tzinfo=timezone.utc),
        Visit.visited_at < datetime.combine(end + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc))
    if allowed is not None:
        stmt = stmt.where(Visit.village_id.in_(allowed or [uuid.uuid4()]))
    if user.role == "asha":
        stmt = stmt.where(Visit.asha_id == user.id)
    rows = db.execute(stmt.order_by(Visit.visited_at)).all()
    deidentify = user.role == "admin"
    table = []
    for v, p, vil in rows:
        bp = next((f["value"] for f in v.fields if f["field"] == "bp" and not f.get("negated")), None)
        gm = next((f["value"] for f in v.fields if f["field"] == "gestational_month" and not f.get("negated")), None)
        table.append({
            "visit_date_ist": v.visited_at.astimezone(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d %H:%M"),
            "village": vil.name, "district": vil.district, "state": vil.state,
            "patient": None if deidentify else p.name, "programme": v.programme,
            "bp": f"{bp['systolic']}/{bp['diastolic']}" if bp else "", "gestational_month": gm or "",
            "symptoms": ";".join(f["value"] for f in v.fields if f["field"] == "symptom" and not f.get("negated")),
            "risk": v.risk_level, "rules": ";".join(m["rule_id"] for m in v.risk_matches), "review": v.review_action or v.review_status,
        })
    summary = {"visits": len(table), "by_risk": {lvl: sum(1 for r in table if r["risk"] == lvl) for lvl in ("red", "amber", "green")},
               "by_programme": {pr: sum(1 for r in table if r["programme"] == pr) for pr in ("ANC", "PNC_IMM", "NCD")}, "start": start.isoformat(), "end": end.isoformat()}
    if format == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=list(table[0].keys()) if table else ["visit_date_ist"])
        w.writeheader()
        w.writerows(table)
        return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="asha-vaani-{start}-{end}.csv"'})
    return {"summary": summary, "rows": table}
