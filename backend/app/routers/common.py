"""Serialisers and shared helpers. Phone numbers are masked in every list response."""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Assignment, Household, Notification, Patient, Referral, User, Village, Visit
from ..security import mask_phone


def village_out(v: Village) -> dict:
    return {"id": str(v.id), "name": v.name, "block": v.block, "district": v.district, "state": v.state, "lat": v.lat, "lng": v.lng}


def user_out(db: Session, u: User) -> dict:
    villages = db.scalars(select(Village).join(Assignment, Assignment.village_id == Village.id).where(Assignment.user_id == u.id)).all()
    return {
        "id": str(u.id),
        "name": u.name,
        "phone_masked": mask_phone(u.phone),
        "role": u.role,
        "status": u.status,
        "preferred_lang": u.preferred_lang,
        "preferred_locale": u.preferred_locale,
        "supervisor_id": str(u.supervisor_id) if u.supervisor_id else None,
        "villages": [village_out(v) for v in villages],
        "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
    }


def household_out(h: Household, members: bool = False) -> dict:
    out = {
        "id": str(h.id),
        "village_id": str(h.village_id),
        "village": h.village.name if h.village else None,
        "house_no": h.house_no,
        "address": h.address,
        "head_name": h.head_name,
        "location": {"lat": h.lat, "lng": h.lng, "accuracy_m": h.location_accuracy_m, "at": h.location_at.isoformat() if h.location_at else None, "source": h.location_source}
        if h.lat is not None
        else None,
        "updated_at": h.updated_at.isoformat(),
    }
    if members:
        out["members"] = [patient_out(p) for p in h.members]
    return out


def patient_out(p: Patient, full: bool = False) -> dict:
    out = {
        "id": str(p.id),
        "household_id": str(p.household_id),
        "village_id": str(p.village_id),
        "name": p.name,
        "aliases": p.aliases or [],
        "sex": p.sex,
        "birth_year": p.birth_year,
        "relation": p.relation,
        "programmes": [e.programme for e in p.enrolments if e.active],
        "lmp_date": p.lmp_date.isoformat() if p.lmp_date else None,
        "edd_date": p.edd_date.isoformat() if p.edd_date else None,
        "is_synthetic": p.is_synthetic,
        "version": p.version,
        "updated_at": p.updated_at.isoformat(),
        "phone_masked": mask_phone(p.phone),
    }
    if full:
        out["phone"] = p.phone
        out["rch_id"] = p.rch_id
    return out


def visit_out(v: Visit) -> dict:
    return {
        "id": str(v.id),
        "client_uuid": str(v.client_uuid),
        "patient_id": str(v.patient_id),
        "village_id": str(v.village_id),
        "asha_id": str(v.asha_id),
        "programme": v.programme,
        "visited_at": v.visited_at.isoformat(),
        "transcript_masked": v.transcript_masked,
        "fields": v.fields,
        "risk": {"level": v.risk_level, "matched": v.risk_matches, "rules_version": v.rules_version, "client_level": v.client_risk_level},
        "review": {"status": v.review_status, "action": v.review_action, "note": v.review_note, "at": v.reviewed_at.isoformat() if v.reviewed_at else None},
        "created_at": v.created_at.isoformat(),
        "status": v.status,
        "missing_fields": v.missing_fields or [],
        "version": v.version,
        "provenance": v.provenance,
        "updated_at": v.updated_at.isoformat() if v.updated_at else None,
    }


def referral_out(db: Session, r: Referral) -> dict:
    p = db.get(Patient, r.patient_id)
    authors = {m.author_id for m in r.messages} | {r.created_by}
    names = {u.id: (u.name or "", u.role) for u in db.scalars(select(User).where(User.id.in_(authors)))}
    return {
        "id": str(r.id),
        "client_uuid": str(r.client_uuid) if r.client_uuid else None,
        "patient_id": str(r.patient_id),
        "patient_name": p.name if p else None,
        "visit_id": str(r.visit_id) if r.visit_id else None,
        "village_id": str(r.village_id),
        "created_by": str(r.created_by),
        "anm_id": str(r.anm_id) if r.anm_id else None,
        "urgency": r.urgency,
        "status": r.status,
        "facility_id": str(r.facility_id) if r.facility_id else None,
        "facility_name": r.facility_name,
        "reasons": r.reasons,
        "note": r.note,
        "version": r.version,
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
        "messages": [
            {"id": str(m.id), "author_id": str(m.author_id), "author": names.get(m.author_id, ("", None))[0], "role": names.get(m.author_id, ("", None))[1],
             "kind": m.kind, "body": m.body, "status_to": m.status_to, "created_at": m.created_at.isoformat()}
            for m in r.messages
        ],
    }


def notify(db: Session, user_id: uuid.UUID, kind: str, title: str, body: str | None = None, ref_type: str | None = None, ref_id=None) -> Notification:
    n = Notification(user_id=user_id, kind=kind, title=title, body=body, ref_type=ref_type, ref_id=str(ref_id) if ref_id else None)
    db.add(n)
    db.flush()
    # push after commit so the browser never refetches before the row is visible
    pending = db.info.setdefault("pending_events", [])
    pending.append((user_id, {"type": "notification", "id": str(n.id), "kind": kind, "ref_type": ref_type, "ref_id": n.ref_id}))
    return n
