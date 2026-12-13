"""Domain services shared by the manual UI endpoints and the voice executor (one code path for every write)."""
from __future__ import annotations

import math
import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.orm import Session

from ..models import (Alert, Appointment, Enrolment, FamilySurvey, Household, Measurement, Patient, User, Vaccination, Village, Visit, VisitRevision, now)
from ..routers.common import notify
from ..security import assert_village, audit, village_ids
from . import clinical
from .voice.dates import today_local

SCALAR = {"bp", "gestational_month", "gestational_week", "weight_kg", "hb", "glucose", "child_age_weeks"}
LISTY = {"symptom", "medicine", "vaccine", "status"}


def scope(db: Session, user: User, stmt, col):
    allowed = village_ids(db, user)
    return stmt if allowed is None else stmt.where(col.in_(allowed or [uuid.uuid4()]))


# ───────────────────────── alerts ─────────────────────────

def raise_alert(db: Session, actor: User, kind: str, level: str, patient: Patient, visit: Visit | None, title: str, detail: str | None,
                notify_anm: bool = True) -> list[Alert]:
    from ..routers.visits import anms_for

    anms = anms_for(db, patient.village_id, actor if actor.role == "asha" else None)
    out = []
    for anm in anms or [None]:
        a = Alert(kind=kind, level=level, patient_id=patient.id, village_id=patient.village_id, visit_id=visit.id if visit else None, raised_by=actor.id,
                  assigned_to=anm.id if anm else None, title=title[:200], detail=detail)
        db.add(a)
        db.flush()
        if anm and notify_anm:
            notify(db, anm.id, "alert", title[:200], detail, "alert", a.id)
        out.append(a)
    return out


def alert_out(db: Session, a: Alert) -> dict:
    p = db.get(Patient, a.patient_id)
    return {"id": str(a.id), "kind": a.kind, "level": a.level, "status": a.status, "patient_id": str(a.patient_id), "patient_name": p.name if p else None,
            "village_id": str(a.village_id), "visit_id": str(a.visit_id) if a.visit_id else None, "title": a.title, "detail": a.detail,
            "raised_by": str(a.raised_by), "assigned_to": str(a.assigned_to) if a.assigned_to else None, "created_at": a.created_at.isoformat(),
            "acknowledged_at": a.acknowledged_at.isoformat() if a.acknowledged_at else None, "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
            "resolution_note": a.resolution_note}


def transition_alert(db: Session, user: User, a: Alert, to: str, note: str | None, request=None) -> Alert:
    assert_village(db, user, a.village_id)
    if to == "acknowledged":
        if a.status != "open":
            raise HTTPException(409, f"Alert is already {a.status}")
        a.status, a.acknowledged_by, a.acknowledged_at = "acknowledged", user.id, now()
    elif to == "resolved":
        if a.status == "resolved":
            raise HTTPException(409, "Alert is already resolved")
        a.status, a.resolved_by, a.resolved_at, a.resolution_note = "resolved", user.id, now(), note
        a.acknowledged_by = a.acknowledged_by or user.id
        a.acknowledged_at = a.acknowledged_at or now()
    a.updated_at = now()
    notify(db, a.raised_by, "alert_update", f"ANM {to} the alert: {a.title}", note, "alert", a.id)
    audit(db, f"alert_{to}", user, "alert", a.id, request)
    return a


# ───────────────────────── visit correction (immutable revision) ─────────────────────────

def merge_fields(old: list[dict], incoming: list[dict]) -> list[dict]:
    out = [dict(f) for f in old]
    for f in incoming:
        name = f["field"]
        if name in SCALAR:
            drop = {name} | ({"gestational_month", "gestational_week"} if name in ("gestational_month", "gestational_week") else set())
            out = [x for x in out if x["field"] not in drop]
            out.append(f)
        else:  # same symptom/medicine: the new polarity replaces the old one (never both)
            out = [x for x in out if not (x["field"] == name and x["value"] == f["value"])]
            out.append(f)
    return out


def _measurements(db: Session, v: Visit, fields: list[dict]):
    for m in list(v.measurements):
        db.delete(m)
    db.flush()
    at = v.visited_at
    for f in fields:
        ev = (f.get("evidence_span") or "")[:240]
        k, val = f["field"], f["value"]
        if k == "bp":
            db.add(Measurement(visit_id=v.id, patient_id=v.patient_id, kind="bp_systolic", value_num=val["systolic"], unit="mmHg", evidence=ev, measured_at=at))
            db.add(Measurement(visit_id=v.id, patient_id=v.patient_id, kind="bp_diastolic", value_num=val["diastolic"], unit="mmHg", evidence=ev, measured_at=at))
        elif k in ("gestational_month", "gestational_week", "weight_kg", "hb"):
            db.add(Measurement(visit_id=v.id, patient_id=v.patient_id, kind=k, value_num=float(val), evidence=ev, measured_at=at,
                               unit={"weight_kg": "kg", "hb": "g/dL", "gestational_week": "weeks"}.get(k)))
        elif k == "glucose":
            db.add(Measurement(visit_id=v.id, patient_id=v.patient_id, kind="glucose", value_num=float(val["value"]), unit="mg/dL", value_text=val.get("timing"), evidence=ev, measured_at=at))
        elif k in ("symptom", "vaccine", "medicine"):
            db.add(Measurement(visit_id=v.id, patient_id=v.patient_id, kind=k, value_text=str(val)[:64], negated=bool(f.get("negated")), evidence=ev, measured_at=at))


def correct_visit(db: Session, user: User, v: Visit, incoming: list[dict], reason: str, provenance: str = "manual", version: int | None = None, request=None) -> tuple[Visit, VisitRevision]:
    if user.role != "asha" or v.asha_id != user.id:
        raise HTTPException(403, "Only the ASHA who recorded the visit can correct it")
    assert_village(db, user, v.village_id)
    if version is not None and version != v.version:
        raise HTTPException(409, detail={"message": "This visit changed on another device. Review the latest values first.", "current_version": v.version})
    if not reason.strip():
        raise HTTPException(422, "A reason is required for a correction")
    old_fields, old_risk, was_reviewed = list(v.fields or []), v.risk_level, v.review_status == "reviewed"
    new_fields = merge_fields(old_fields, incoming)
    inp = clinical.validate_fields(new_fields)
    risk = clinical.evaluate(v.programme, inp)
    changes = []
    oldmap = {(f["field"], f["value"] if f["field"] in LISTY else None): f for f in old_fields}
    for f in incoming:
        key = (f["field"], f["value"] if f["field"] in LISTY else None)
        o = oldmap.get(key)
        if f["field"] in LISTY:
            changes.append({"field": f"{f['field']}:{f['value']}", "old": None if not o else ("no" if o.get("negated") else "yes"), "new": "no" if f.get("negated") else "yes"})
        else:
            changes.append({"field": f["field"], "old": o["value"] if o else None, "new": f["value"]})
    changes = [c for c in changes if c["old"] != c["new"]]
    if not changes:
        raise HTTPException(422, "Nothing changed")
    v.version += 1
    rev = VisitRevision(visit_id=v.id, revision=v.version, actor_id=user.id, reason=reason[:300], changes=changes, old_fields=old_fields, new_fields=new_fields,
                        old_risk=old_risk, new_risk=risk["level"], rules_version=risk["rules_version"], provenance=provenance)
    db.add(rev)
    v.fields, v.risk_level, v.risk_matches, v.rules_version, v.updated_at = new_fields, risk["level"], risk["matched"], risk["rules_version"], now()
    v.missing_fields = clinical.missing_mandatory(v.programme, new_fields)
    v.status = "incomplete" if v.missing_fields else "complete"
    _measurements(db, v, new_fields)
    p = db.get(Patient, v.patient_id)
    # review state: a corrected record that is (or was) flagged must be looked at again — never auto-dismissed
    if risk["level"] != "green" and (was_reviewed or old_risk != risk["level"] or v.review_status == "none"):
        v.review_status = "pending"
        raise_alert(db, user, "re_review" if was_reviewed or old_risk != "green" else "visit_flagged", risk["level"], p, v,
                    f"{'Corrected' if old_risk != 'green' or was_reviewed else risk['level'].upper()}: {p.name} — needs review", "; ".join(_change_text(c) for c in changes))
    elif risk["level"] == "green" and old_risk != "green":
        # still pending: the ANM decides whether the earlier flag is closed
        raise_alert(db, user, "re_review", "info", p, v, f"Corrected: {p.name} — values now in normal range, please confirm", "; ".join(_change_text(c) for c in changes))
    audit(db, "visit_corrected", user, "visit", v.id, request, revision=v.version, risk_from=old_risk, risk_to=risk["level"], fields=sorted({c["field"].split(":")[0] for c in changes}))
    return v, rev


def _change_text(c: dict) -> str:
    def s(x):
        if isinstance(x, dict) and "systolic" in x:
            return f"{x['systolic']}/{x['diastolic']}"
        if isinstance(x, dict) and "value" in x:
            return str(x["value"])
        return "—" if x is None else str(x)
    return f"{c['field']}: {s(c['old'])} → {s(c['new'])}"


def revision_out(r: VisitRevision) -> dict:
    return {"revision": r.revision, "reason": r.reason, "changes": r.changes, "old_risk": r.old_risk, "new_risk": r.new_risk, "actor_id": str(r.actor_id),
            "provenance": r.provenance, "at": r.created_at.isoformat()}


# ───────────────────────── follow-ups & vaccinations ─────────────────────────

def create_followup(db: Session, user: User, p: Patient, due: date, kind: str = "follow_up", title: str = "Follow-up visit", notes: str | None = None, request=None) -> Appointment:
    assert_village(db, user, p.village_id)
    if due < today_local():
        raise HTTPException(422, "A follow-up cannot be scheduled in the past")
    a = Appointment(patient_id=p.id, village_id=p.village_id, assigned_to=user.id if user.role == "asha" else None, kind=kind, title=title[:160], due_date=due,
                    notes=notes, created_by=user.id)
    db.add(a)
    db.flush()
    audit(db, "appointment_created", user, "appointment", a.id, request, kind=kind)
    return a


def record_vaccination(db: Session, user: User, p: Patient, vaccine: str, dose: int | None, status: str, on: date | None, provenance: str = "manual",
                       client_uuid: uuid.UUID | None = None, request=None) -> Vaccination:
    assert_village(db, user, p.village_id)
    if client_uuid:
        ex = db.scalar(select(Vaccination).where(Vaccination.client_uuid == client_uuid))
        if ex:
            return ex
    if status not in ("administered", "missed", "declined"):
        raise HTTPException(422, "Vaccination status must be administered, missed or declined")
    on = on or today_local()
    if on > today_local():
        raise HTTPException(422, "A vaccine cannot be recorded as given in the future")
    from .voice.lexicon import grammar

    cat = {v["code"]: v for v in grammar()["vaccines"]["catalogue"]}
    if vaccine not in cat:
        raise HTTPException(422, f"Unknown vaccine {vaccine}")
    dup = db.scalar(select(Vaccination).where(Vaccination.patient_id == p.id, Vaccination.vaccine == vaccine, Vaccination.dose == (str(dose) if dose else None), Vaccination.status == "administered"))
    if dup and status == "administered":
        raise HTTPException(409, f"{cat[vaccine]['label']}{' dose ' + str(dose) if dose else ''} is already recorded as given on {dup.administered_on}")
    v = Vaccination(client_uuid=client_uuid, patient_id=p.id, village_id=p.village_id, vaccine=vaccine, dose=str(dose) if dose else None, status=status,
                    administered_on=on if status == "administered" else None, schedule_source=grammar()["vaccines"]["source"][:120], provenance=provenance, recorded_by=user.id)
    # reconcile with a matching scheduled vaccine appointment, in the same transaction
    label = cat[vaccine]["label"].split()[0].lower()
    for a in db.scalars(select(Appointment).where(Appointment.patient_id == p.id, Appointment.kind == "vaccine", Appointment.status == "scheduled").order_by(Appointment.due_date)):
        t = a.title.lower()
        if (label in t or vaccine in t) and (dose is None or str(dose) in t):
            a.status = "done" if status == "administered" else ("missed" if status == "missed" else a.status)
            v.appointment_id = a.id
            break
    db.add(v)
    db.flush()
    audit(db, "vaccination_recorded", user, "vaccination", v.id, request, vaccine=vaccine, status=status)
    return v


def vaccination_out(v: Vaccination, name: str | None = None) -> dict:
    return {"id": str(v.id), "patient_id": str(v.patient_id), "patient_name": name, "vaccine": v.vaccine, "dose": v.dose, "status": v.status,
            "administered_on": v.administered_on.isoformat() if v.administered_on else None, "appointment_id": str(v.appointment_id) if v.appointment_id else None,
            "provenance": v.provenance, "created_at": v.created_at.isoformat()}


# ───────────────────────── family survey ─────────────────────────

def record_survey(db: Session, user: User, h: Household, surveyed_on: date, consent: bool, indicators: dict, member_count: int | None, notes: str | None,
                  status: str = "complete", provenance: str = "manual", client_uuid: uuid.UUID | None = None, request=None) -> FamilySurvey:
    assert_village(db, user, h.village_id)
    if client_uuid:
        ex = db.scalar(select(FamilySurvey).where(FamilySurvey.client_uuid == client_uuid))
        if ex:
            return ex
    if not consent:
        raise HTTPException(422, "Record the family's consent before saving a survey")
    from .voice.lexicon import grammar

    allowed = {i["key"] for i in grammar()["family_indicators"]["items"]}
    bad = set(indicators) - allowed
    if bad:
        raise HTTPException(422, f"Unknown survey indicator(s) {sorted(bad)}")
    if any(not isinstance(v, bool) for v in indicators.values()):
        raise HTTPException(422, "Indicator answers must be yes/no; leave unknown ones out")
    s = FamilySurvey(client_uuid=client_uuid, household_id=h.id, village_id=h.village_id, asha_id=user.id, surveyed_on=surveyed_on, consent=consent,
                     indicators=indicators, member_count=member_count, notes=notes, status=status, provenance=provenance)
    db.add(s)
    db.flush()
    audit(db, "survey_recorded", user, "family_survey", s.id, request)
    return s


def survey_out(s: FamilySurvey) -> dict:
    return {"id": str(s.id), "household_id": str(s.household_id), "village_id": str(s.village_id), "surveyed_on": s.surveyed_on.isoformat(), "status": s.status,
            "consent": s.consent, "indicators": s.indicators, "member_count": s.member_count, "notes": s.notes, "version": s.version, "history": s.history,
            "provenance": s.provenance, "created_at": s.created_at.isoformat(), "updated_at": s.updated_at.isoformat()}


# ───────────────────────── read models ─────────────────────────

def appointments_on(db: Session, user: User, which: str, on: date | None = None) -> list[dict]:
    today = today_local()
    stmt = scope(db, user, select(Appointment).where(Appointment.status == "scheduled"), Appointment.village_id)
    if which == "today":
        stmt = stmt.where(Appointment.due_date == today)
    elif which == "tomorrow":
        stmt = stmt.where(Appointment.due_date == today + timedelta(days=1))
    elif which == "overdue":
        stmt = stmt.where(Appointment.due_date < today)
    elif which == "date" and on:
        stmt = stmt.where(Appointment.due_date == on)
    if user.role == "asha":
        stmt = stmt.where(or_(Appointment.assigned_to.is_(None), Appointment.assigned_to == user.id))
    rows = db.scalars(stmt.order_by(Appointment.due_date, Appointment.title).limit(200)).all()
    names = {p.id: p for p in db.scalars(select(Patient).where(Patient.id.in_({a.patient_id for a in rows})))} if rows else {}
    return [{"appointment_id": str(a.id), "patient_id": str(a.patient_id), "patient": names[a.patient_id].name if a.patient_id in names else None,
             "kind": a.kind, "title": a.title, "due_date": a.due_date.isoformat(), "overdue": a.due_date < today} for a in rows]


def pending_reviews(db: Session, user: User) -> list[dict]:
    stmt = scope(db, user, select(Visit).where(Visit.review_status == "pending"), Visit.village_id)
    if user.role == "asha":
        stmt = stmt.where(Visit.asha_id == user.id)
    rows = db.scalars(stmt.order_by(Visit.visited_at.desc()).limit(100)).all()
    names = {p.id: p.name for p in db.scalars(select(Patient).where(Patient.id.in_({v.patient_id for v in rows})))} if rows else {}
    return [{"visit_id": str(v.id), "patient_id": str(v.patient_id), "patient": names.get(v.patient_id), "programme": v.programme, "risk": v.risk_level,
             "reasons": [m["reason"] for m in v.risk_matches], "visited_at": v.visited_at.isoformat(), "status": v.status} for v in rows]


def vaccination_backlog(db: Session, user: User, patient_id: uuid.UUID | None = None, days_ahead: int = 7) -> dict:
    today = today_local()
    stmt = scope(db, user, select(Appointment).where(Appointment.kind == "vaccine", Appointment.status == "scheduled", Appointment.due_date <= today + timedelta(days=days_ahead)),
                 Appointment.village_id)
    if patient_id:
        stmt = stmt.where(Appointment.patient_id == patient_id)
    rows = db.scalars(stmt.order_by(Appointment.due_date)).all()
    names = {p.id: p.name for p in db.scalars(select(Patient).where(Patient.id.in_({a.patient_id for a in rows})))} if rows else {}
    item = lambda a: {"appointment_id": str(a.id), "patient_id": str(a.patient_id), "patient": names.get(a.patient_id), "title": a.title, "due_date": a.due_date.isoformat()}  # noqa: E731
    given = []
    if patient_id:
        given = [vaccination_out(v) for v in db.scalars(select(Vaccination).where(Vaccination.patient_id == patient_id).order_by(Vaccination.created_at.desc()))]
    return {"overdue": [item(a) for a in rows if a.due_date < today], "due_today": [item(a) for a in rows if a.due_date == today],
            "upcoming": [item(a) for a in rows if a.due_date > today], "history": given,
            "note": "Pending = scheduled vaccine appointments not yet marked given. This app does not generate vaccine due dates."}


def _postgis(db: Session) -> bool:
    return bool(db.scalar(text("SELECT count(*) FROM information_schema.columns WHERE table_name='households' AND column_name='geog'")))


def nearby(db: Session, user: User, lat: float, lng: float, radius_km: float) -> dict:
    allowed = village_ids(db, user)
    method = "postgis ST_DWithin"
    if _postgis(db):
        q = "SELECT id FROM households WHERE geog IS NOT NULL AND ST_DWithin(geog, ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography, :m)"
        ids = [r[0] for r in db.execute(text(q), {"lat": lat, "lng": lng, "m": radius_km * 1000})]
        hs = db.scalars(select(Household).where(Household.id.in_(ids or [uuid.uuid4()]))).all()
    else:
        method = "bounding box + Haversine (PostGIS not installed)"
        d = radius_km / 111.0
        hs = [h for h in db.scalars(select(Household).where(Household.lat.between(lat - d, lat + d), Household.lng.between(lng - d * 1.2, lng + d * 1.2)))
              if haversine(lat, lng, h.lat, h.lng) <= radius_km]
    if allowed is not None:
        hs = [h for h in hs if h.village_id in allowed]
    today = today_local()
    out = []
    for h in hs:
        pids = [p.id for p in h.members if p.status == "active"]
        if not pids:
            continue
        appts = db.scalars(select(Appointment).where(Appointment.patient_id.in_(pids), Appointment.status == "scheduled", Appointment.due_date <= today + timedelta(days=7))).all()
        if user.role == "asha":
            appts = [a for a in appts if a.assigned_to in (None, user.id)]
        rev = db.scalar(select(func.count()).select_from(Visit).where(Visit.patient_id.in_(pids), Visit.review_status == "pending")) or 0
        if not appts and not rev:
            continue
        names = {p.id: p.name for p in h.members}
        out.append({"household_id": str(h.id), "head_name": h.head_name, "house_no": h.house_no, "distance_km": round(haversine(lat, lng, h.lat, h.lng), 2),
                    "lat": h.lat, "lng": h.lng, "pending_reviews": rev,
                    "due": [{"patient": names.get(a.patient_id), "title": a.title, "due_date": a.due_date.isoformat(), "overdue": a.due_date < today} for a in appts]})
    return {"items": sorted(out, key=lambda x: x["distance_km"]), "radius_km": radius_km, "method": method}


def haversine(lat1, lng1, lat2, lng2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def programme_summary(db: Session, user: User) -> dict:
    """Home cards. Every number is a live query in the caller's scope."""
    today = today_local()
    allowed = village_ids(db, user)
    vf = (lambda col: col.in_(allowed or [uuid.uuid4()])) if allowed is not None else (lambda col: True)
    out = {}
    for code in ("ANC", "PNC_IMM", "NCD"):
        enrolled = db.scalar(select(func.count(func.distinct(Patient.id))).join(Enrolment).where(Enrolment.programme == code, Enrolment.active.is_(True), Patient.status == "active", vf(Patient.village_id))) or 0
        pq = select(Patient.id).join(Enrolment).where(Enrolment.programme == code, Enrolment.active.is_(True), vf(Patient.village_id))
        due_today = db.scalar(select(func.count()).select_from(Appointment).where(Appointment.status == "scheduled", Appointment.due_date == today, Appointment.patient_id.in_(pq))) or 0
        overdue = db.scalar(select(func.count()).select_from(Appointment).where(Appointment.status == "scheduled", Appointment.due_date < today, Appointment.patient_id.in_(pq))) or 0
        vq = select(func.count()).select_from(Visit).where(Visit.programme == code, Visit.review_status == "pending", vf(Visit.village_id))
        if user.role == "asha":
            vq = vq.where(Visit.asha_id == user.id)
        incomplete = db.scalar(select(func.count()).select_from(Visit).where(Visit.programme == code, Visit.status == "incomplete", vf(Visit.village_id))) or 0
        out[code] = {"enrolled": enrolled, "due_today": due_today, "overdue": overdue, "pending_review": db.scalar(vq) or 0, "incomplete": incomplete}
    hh = db.scalar(select(func.count()).select_from(Household).where(Household.status == "active", vf(Household.village_id))) or 0
    surveyed = db.scalar(select(func.count(func.distinct(FamilySurvey.household_id))).where(vf(FamilySurvey.village_id), FamilySurvey.surveyed_on >= today - timedelta(days=365))) or 0
    out["FAMILY"] = {"enrolled": hh, "surveyed_12m": surveyed, "not_surveyed": max(0, hh - surveyed), "due_today": 0, "overdue": 0, "pending_review": 0, "incomplete": 0}
    return {"programmes": out, "as_of": datetime.now(timezone.utc).isoformat(), "today": today.isoformat()}


def coverage(db: Session, user: User) -> dict:
    today = today_local()
    since = today - timedelta(days=30)
    allowed = village_ids(db, user)
    vs = db.scalars(select(Village).where(Village.id.in_(allowed or [uuid.uuid4()])) if allowed is not None else select(Village)).all()
    rows = []
    for v in vs:
        r = {"village": v.name, "village_id": str(v.id)}
        for code in ("ANC", "PNC_IMM", "NCD"):
            enrolled = db.scalars(select(Patient.id).join(Enrolment).where(Enrolment.programme == code, Enrolment.active.is_(True), Patient.village_id == v.id)).all()
            visited = db.scalar(select(func.count(func.distinct(Visit.patient_id))).where(Visit.programme == code, Visit.patient_id.in_(enrolled or [uuid.uuid4()]),
                                                                                       Visit.visited_at >= datetime.combine(since, datetime.min.time(), tzinfo=timezone.utc))) or 0
            r[code] = {"enrolled": len(enrolled), "visited_30d": visited}
        hh = db.scalar(select(func.count()).select_from(Household).where(Household.village_id == v.id)) or 0
        sv = db.scalar(select(func.count(func.distinct(FamilySurvey.household_id))).where(FamilySurvey.village_id == v.id)) or 0
        r["FAMILY"] = {"households": hh, "surveyed": sv}
        rows.append(r)
    return {"period_days": 30, "villages": rows}
