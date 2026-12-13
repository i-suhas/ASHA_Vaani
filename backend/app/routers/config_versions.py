"""Config versioning for risk thresholds: ANM proposes (with reason + source), admin approves or rejects; rollback is a
new audited version. Only numeric BP thresholds that already exist can be changed, within hard plausibility bounds."""
import hashlib
import json

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ConfigVersion, User, now
from ..security import active_user, audit, require
from ..services import clinical

router = APIRouter(prefix="/api/config/versions", tags=["config"])
BOUNDS = {"systolic": (100, 220), "diastolic": (60, 140)}


def out(v: ConfigVersion) -> dict:
    return {"id": v.id, "status": v.status, "sha256": v.sha256, "overrides": v.overrides, "reason": v.reason, "source": v.source,
            "proposed_by": str(v.proposed_by), "decided_by": str(v.decided_by) if v.decided_by else None,
            "decided_at": v.decided_at.isoformat() if v.decided_at else None, "created_at": v.created_at.isoformat()}


class ProposeIn(BaseModel):
    thresholds: dict[str, dict[str, int]] = Field(min_length=1, max_length=8)
    reason: str = Field(min_length=10, max_length=500)
    source: str = Field(min_length=3, max_length=300)


@router.get("")
def list_versions(user: User = Depends(require("anm", "admin")), db: Session = Depends(get_db)):
    base = clinical.rules()
    return {"active_config_version": base["config_version"], "thresholds": base["thresholds"],
            "items": [out(v) for v in db.scalars(select(ConfigVersion).order_by(ConfigVersion.id.desc()).limit(100))]}


@router.post("", status_code=201)
def propose(body: ProposeIn, request: Request, user: User = Depends(require("anm", "admin")), db: Session = Depends(get_db)):
    known = clinical.rules()["thresholds"]
    for key, val in body.thresholds.items():
        if key not in known:
            raise HTTPException(422, f"Unknown threshold {key}")
        if set(val) != {"systolic", "diastolic"}:
            raise HTTPException(422, f"{key} needs systolic and diastolic")
        for part, n in val.items():
            lo, hi = BOUNDS[part]
            if not lo <= n <= hi:
                raise HTTPException(422, f"{key}.{part}={n} is outside {lo}-{hi}")
    payload = {"thresholds": body.thresholds}
    v = ConfigVersion(status="proposed", sha256=hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest(), overrides=payload,
                      reason=body.reason, source=body.source, proposed_by=user.id)
    db.add(v)
    db.flush()
    audit(db, "config_proposed", user, "config_version", str(v.id), request)
    return out(v)


class DecideIn(BaseModel):
    note: str | None = Field(default=None, max_length=300)


@router.post("/{vid}/approve")
def approve(vid: int, body: DecideIn, request: Request, user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    v = db.get(ConfigVersion, vid, with_for_update=True)
    if not v:
        raise HTTPException(404, "Version not found")
    if v.status != "proposed":
        raise HTTPException(409, f"Version is {v.status}")
    if v.proposed_by == user.id:
        raise HTTPException(403, "A change must be approved by someone other than the proposer")
    for old in db.scalars(select(ConfigVersion).where(ConfigVersion.status == "active")):
        old.status = "superseded"
    v.status, v.decided_by, v.decided_at = "active", user.id, now()
    db.flush()
    audit(db, "config_approved", user, "config_version", str(v.id), request, note=body.note)
    db.commit()
    clinical.load_active_overrides(db)
    return out(v)


@router.post("/{vid}/reject")
def reject(vid: int, body: DecideIn, request: Request, user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    v = db.get(ConfigVersion, vid)
    if not v or v.status != "proposed":
        raise HTTPException(409, "Only a proposed version can be rejected")
    v.status, v.decided_by, v.decided_at = "rejected", user.id, now()
    audit(db, "config_rejected", user, "config_version", str(v.id), request, note=body.note)
    return out(v)


@router.post("/rollback")
def rollback(body: DecideIn, request: Request, user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    """Return to the shipped deployment.json thresholds (the active override is superseded, kept for audit)."""
    n = 0
    for old in db.scalars(select(ConfigVersion).where(ConfigVersion.status == "active")):
        old.status, n = "superseded", n + 1
    audit(db, "config_rollback", user, "config_version", None, request, note=body.note)
    db.commit()
    clinical.load_active_overrides(db)
    return {"rolled_back": n, "config_version": clinical.rules()["config_version"]}
