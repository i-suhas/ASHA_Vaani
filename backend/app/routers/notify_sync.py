"""Notifications (persisted) + live push (SSE) + offline synchronisation."""
from __future__ import annotations

import asyncio
import json
import secrets
import time
import uuid

import jwt

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db, session_factory
from ..models import Notification, SyncOperation, User, now
from ..security import active_user, audit, current_user
from ..services import events
from .common import household_out, patient_out, referral_out, visit_out
from .patients import HouseholdIn, PatientIn, create_household, create_patient
from .visits import ReferralIn, VisitIn, create_referral, create_visit

router = APIRouter(prefix="/api", tags=["notifications", "sync"])


@router.get("/notifications")
def list_notifications(unread: bool = False, user: User = Depends(current_user), db: Session = Depends(get_db)):
    stmt = select(Notification).where(Notification.user_id == user.id)
    if unread:
        stmt = stmt.where(Notification.read_at.is_(None))
    rows = db.scalars(stmt.order_by(Notification.created_at.desc()).limit(100))
    return [{"id": str(n.id), "kind": n.kind, "title": n.title, "body": n.body, "ref_type": n.ref_type, "ref_id": n.ref_id,
             "read": n.read_at is not None, "created_at": n.created_at.isoformat()} for n in rows]


class ReadIn(BaseModel):
    ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    all: bool = False


@router.post("/notifications/read")
def mark_read(body: ReadIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    stmt = update(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))
    if not body.all:
        stmt = stmt.where(Notification.id.in_(body.ids))
    db.execute(stmt.values(read_at=now()))
    return {"ok": True}


# Short-lived signed tickets so the access token never appears in an EventSource URL. Signed (not stored) so any API
# process can accept a ticket issued by another; each process refuses a ticket it has already seen.
_used: dict[str, float] = {}


@router.post("/events/ticket")
def event_ticket(user: User = Depends(current_user)):
    exp = int(time.time()) + 60
    return {"ticket": jwt.encode({"sub": str(user.id), "typ": "sse", "jti": secrets.token_urlsafe(12), "exp": exp}, settings().secret_key, algorithm="HS256")}


@router.get("/events")
async def event_stream(ticket: str, request: Request):
    try:
        claims = jwt.decode(ticket, settings().secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired event ticket")
    if claims.get("typ") != "sse" or claims.get("jti") in _used:
        raise HTTPException(401, "Invalid or expired event ticket")
    t = time.time()
    for k, e in list(_used.items()):
        if e < t:
            _used.pop(k, None)
    _used[claims["jti"]] = claims["exp"]
    user_id = uuid.UUID(claims["sub"])
    q = events.subscribe(user_id)

    async def gen():
        try:
            yield "event: ready\ndata: {}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=20)
                    yield f"event: {ev.get('type', 'message')}\ndata: {json.dumps(ev)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            events.unsubscribe(user_id, q)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ───────────────────────── offline sync ─────────────────────────


class Op(BaseModel):
    op_id: uuid.UUID
    type: str = Field(pattern="^(household.create|patient.create|visit.create|referral.create)$")
    payload: dict


class SyncIn(BaseModel):
    operations: list[Op] = Field(max_length=200)


@router.post("/sync")
def sync(body: SyncIn, request: Request, user: User = Depends(active_user)):
    """Applies queued offline operations in order. Each operation is idempotent: replaying the same op_id
    (or the same client_uuid inside it) never creates a second record. Each op runs in its own transaction so
    one bad record does not block the rest of the queue."""
    results = []
    Sess = session_factory()
    for op in body.operations:
        with Sess() as db:
            prior = db.scalar(select(SyncOperation).where(SyncOperation.op_id == op.op_id))
            if prior:
                results.append({"op_id": str(op.op_id), "status": "duplicate", "result": prior.result})
                continue
            try:
                u = db.get(User, user.id)
                if op.type == "household.create":
                    h = create_household(db, u, HouseholdIn(**op.payload), request)
                    db.flush()
                    db.refresh(h)
                    res, status = {"household": household_out(h)}, "applied"
                elif op.type == "patient.create":
                    p = create_patient(db, u, PatientIn(**op.payload), request)
                    db.flush()
                    db.refresh(p)
                    res, status = {"patient": patient_out(p)}, "applied"
                elif op.type == "visit.create":
                    v, created = create_visit(db, u, VisitIn(**op.payload), request)
                    res, status = {"visit": visit_out(v)}, "applied" if created else "duplicate"
                else:
                    r, created = create_referral(db, u, ReferralIn(**op.payload), request)
                    res, status = {"referral": referral_out(db, r)}, "applied" if created else "duplicate"
                db.add(SyncOperation(op_id=op.op_id, user_id=user.id, op_type=op.type, status=status, result=json.loads(json.dumps(res, default=str))))
                db.commit()
                results.append({"op_id": str(op.op_id), "status": status, "result": res})
            except HTTPException as e:
                db.rollback()
                status = "conflict" if e.status_code == 409 else "rejected"
                results.append({"op_id": str(op.op_id), "status": status, "error": e.detail, "http_status": e.status_code})
            except (IntegrityError, ValueError) as e:
                db.rollback()
                results.append({"op_id": str(op.op_id), "status": "rejected", "error": e.__class__.__name__})
    with Sess() as db:
        audit(db, "sync", db.get(User, user.id), request=request, n=len(results), statuses=[r["status"] for r in results])
        db.commit()
    return {"results": results}
