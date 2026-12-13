"""Persistence + execution around the pure planner: build the scoped context from the database, store plans
server-side (owner, version, expiry, payload hash), run read-only actions with authorization, and execute confirmed
writes in one transaction with idempotent receipts. Nothing is reported as done unless the database committed it."""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ...config import settings
from ...models import (ActionPlan, ActionReceipt, Alert, Appointment, Household, Patient, User, Visit, VoiceCommand, VoiceContext, now)
from ...security import assert_village, audit, village_ids
from .. import records as R
from . import llm, planner
from .dates import now_local, today_local
from .schemas import ROLE_INTENTS, WRITE_INTENTS

NS = uuid.UUID("6f1c2a3e-8a7b-4c1d-9e2f-a5b6c7d8e9f0")

T = {  # short spoken/read templates in the preferred response language
    "confirm": {"en": "Please check. Say yes to save, or no to cancel.", "kn": "ದಯವಿಟ್ಟು ಪರಿಶೀಲಿಸಿ. ಉಳಿಸಲು ಹೌದು ಎನ್ನಿ, ರದ್ದುಮಾಡಲು ಇಲ್ಲ ಎನ್ನಿ.",
                "hi": "कृपया जाँच लें। सेव करने के लिए हाँ बोलें, रद्द करने के लिए नहीं।", "te": "దయచేసి సరిచూడండి. సేవ్ చేయడానికి అవును అనండి, రద్దుకు లేదు అనండి.",
                "mr": "कृपया तपासा. जतन करण्यासाठी हो म्हणा, रद्द करण्यासाठी नाही.", "ta": "சரிபார்க்கவும். சேமிக்க ஆமாம் என்று சொல்லுங்கள், ரத்து செய்ய இல்லை."},
    "saved": {"en": "Saved", "kn": "ಉಳಿಸಲಾಗಿದೆ", "hi": "सेव हो गया", "te": "సేవ్ అయింది", "mr": "जतन झाले", "ta": "சேமிக்கப்பட்டது"},
    "failed": {"en": "Not saved", "kn": "ಉಳಿಸಲಾಗಿಲ್ಲ", "hi": "सेव नहीं हुआ", "te": "సేవ్ కాలేదు", "mr": "जतन झाले नाही", "ta": "சேமிக்கப்படவில்லை"},
    "items": {"en": "{n} found", "kn": "{n} ಸಿಕ್ಕಿವೆ", "hi": "{n} मिले", "te": "{n} దొరికాయి", "mr": "{n} सापडले", "ta": "{n} கிடைத்தன"},
    "none": {"en": "Nothing found", "kn": "ಏನೂ ಇಲ್ಲ", "hi": "कुछ नहीं मिला", "te": "ఏమీ లేదు", "mr": "काही नाही", "ta": "எதுவும் இல்லை"},
}


def tr(key: str, lang: str, **kw) -> str:
    return T[key].get(lang, T[key]["en"]).format(**kw)


def _h(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


# ───────────────────────── context ─────────────────────────

def roster(db: Session, user: User) -> tuple[list[dict], list[dict]]:
    allowed = village_ids(db, user)
    st = select(Patient).options(selectinload(Patient.enrolments), selectinload(Patient.household).selectinload(Household.village)).where(Patient.status == "active")
    if allowed is not None:
        st = st.where(Patient.village_id.in_(allowed or [uuid.uuid4()]))
    pts = db.scalars(st.limit(5000)).all()
    rs = [{"id": str(p.id), "name": p.name, "aliases": p.aliases or [], "village": p.household.village.name if p.household and p.household.village else None,
           "house_no": p.household.house_no if p.household else None, "household_id": str(p.household_id), "programmes": [e.programme for e in p.enrolments if e.active],
           "sex": p.sex, "birth_year": p.birth_year, "lmp_date": p.lmp_date.isoformat() if p.lmp_date else None,
           "has_location": bool(p.household and p.household.lat is not None)} for p in pts]
    hs = db.scalars(R.scope(db, user, select(Household).options(selectinload(Household.village)).where(Household.status == "active"), Household.village_id).limit(2000)).all()
    hh = [{"id": str(h.id), "head_name": h.head_name, "house_no": h.house_no, "village": h.village.name if h.village else None} for h in hs]
    return rs, hh


def build_context(db: Session, user: User, selected_programme: str | None, gps: dict | None, resolutions: dict) -> planner.PlanContext:
    rs, hh = roster(db, user)
    today = today_local()
    start = datetime.combine(today, datetime.min.time(), tzinfo=now_local().tzinfo)
    tv = {}
    if user.role == "asha":
        for v in db.scalars(select(Visit).where(Visit.asha_id == user.id, Visit.visited_at >= start).order_by(Visit.visited_at)):
            tv[str(v.patient_id)] = {"id": str(v.id), "patient_id": str(v.patient_id), "fields": _pfields(v.fields), "programme": v.programme, "version": v.version}
    ups: dict = {}
    for a in db.scalars(R.scope(db, user, select(Appointment).where(Appointment.status == "scheduled"), Appointment.village_id).order_by(Appointment.due_date).limit(2000)):
        ups.setdefault(str(a.patient_id), []).append({"id": str(a.id), "due_date": a.due_date.isoformat(), "title": a.title})
    cv, cp = None, None
    ctx = db.get(VoiceContext, user.id)
    if ctx and ctx.expires_at > now():
        cp = str(ctx.patient_id) if ctx.patient_id else None
        if ctx.visit_id:
            v = db.get(Visit, ctx.visit_id)
            if v and v.asha_id == user.id:
                cv = {"id": str(v.id), "patient_id": str(v.patient_id), "fields": _pfields(v.fields), "programme": v.programme, "version": v.version}
    return planner.PlanContext(role=user.role or "asha", roster=rs, households=hh, today=today, selected_programme=selected_programme, gps=gps,
                               context_patient_id=cp, context_visit=cv, todays_visits=tv, open_followups=ups, resolutions=resolutions)


def _pfields(stored: list[dict]) -> list[dict]:
    """Stored visit fields → planner field shape (for before/after previews)."""
    out = []
    for f in stored or []:
        k, v = f["field"], f["value"]
        if k == "gestational_month":
            out.append({"field": "gestational_age", "value": {"value": v, "unit": "months"}})
        elif k == "gestational_week":
            out.append({"field": "gestational_age", "value": {"value": v, "unit": "weeks"}})
        else:
            out.append({"field": k, "value": v, "negated": f.get("negated", False)})
    return out


def to_visit_fields(fields: list[dict], derived: list[dict] | None = None) -> list[dict]:
    out = []
    for f in fields:
        k, v = f["field"], f["value"]
        src = f"voice:{f.get('provenance', 'rules')}:{f.get('confidence', 'high')}"
        base = {"evidence_span": f.get("evidence_span"), "negated": bool(f.get("negated")), "source": src}
        if k == "gestational_age":
            out.append({**base, "field": "gestational_week" if v["unit"] == "weeks" else "gestational_month", "value": v["value"]})
        elif k in ("bp", "weight_kg", "hb", "glucose", "symptom", "medicine", "status"):
            out.append({**base, "field": k, "value": v})
    for d in derived or []:
        out.append({"field": "gestational_week", "value": d["value"]["value"], "evidence_span": f"derived from LMP {d['lmp_date']}", "negated": False, "source": "derived_from_lmp"})
    return out


# ───────────────────────── plan / clarify ─────────────────────────

def make_plan(db: Session, user: User, transcript: str, *, input_mode: str, stt_provider: str | None, spoken_lang: str | None, response_lang: str,
              selected_programme: str | None, gps: dict | None, client=None) -> dict:
    t0 = time.perf_counter()
    if not transcript.strip():
        raise HTTPException(422, "Empty command")
    ctx = build_context(db, user, selected_programme, gps, {})
    out = planner.plan(transcript, ctx)
    plan_kind = "rules"
    llm_note = None
    if not [a for a in out["actions"]]:
        try:
            labels, prov, ms = llm.label(out["masked"], client=client)
            forced = {}
            for lab in labels:
                for c in out["clauses"]:
                    if lab["evidence"] and planner.normalize_text(lab["evidence"]).replace("[P]", "") in c["text"] or c["text"].strip() in lab["evidence"]:
                        forced.setdefault(f"forced@c{out['clauses'].index(c)}", lab["intent"])
            if forced:
                ctx.resolutions.update(forced)
                out = planner.plan(transcript, ctx)
                plan_kind = f"rules+{prov}"
        except llm.LLMUnavailable as e:
            llm_note = str(e)
    cmd = VoiceCommand(user_id=user.id, transcript=transcript[:4000], transcript_masked=out["masked"][:4000], input_mode=input_mode, stt_provider=stt_provider,
                       spoken_lang=spoken_lang, lang_evidence=out["language"], selected_programme=selected_programme)
    db.add(cmd)
    db.flush()
    p = ActionPlan(command_id=cmd.id, user_id=user.id, version=1, status="proposed", planner=plan_kind, actions=out["actions"], clarifications=out["clarifications"],
                   payload_hash=_h(out["actions"]), inputs={"selected_programme": selected_programme, "gps": gps, "resolutions": ctx.resolutions, "response_lang": response_lang},
                   expires_at=now() + timedelta(minutes=settings().plan_ttl_minutes))
    db.add(p)
    db.flush()
    resp = _finish(db, user, p, out, response_lang)
    cmd.timings = {"plan_ms": round((time.perf_counter() - t0) * 1000)}
    resp["timings"] = cmd.timings
    if llm_note:
        resp["llm_note"] = llm_note
    audit(db, "voice_plan", user, "action_plan", p.id, None, intents=[a["intent"] for a in out["actions"]], planner=plan_kind)
    return resp


def _finish(db: Session, user: User, p: ActionPlan, out: dict, lang: str) -> dict:
    blocking = [c for c in p.clarifications if c.get("blocking")]
    writes = [a for a in p.actions if a["write"] and a["status"] not in ("skipped",)]
    results = []
    for a in p.actions:
        if not a["write"] and a["status"] == "validated":
            try:
                res = run_read(db, user, a, p.inputs.get("gps"))
                a["status"] = "executed"
                results.append({"action_id": a["id"], "intent": a["intent"], "status": "executed", "result": res})
            except HTTPException as e:
                a["status"] = "failed"
                a["errors"].append(str(e.detail))
                results.append({"action_id": a["id"], "intent": a["intent"], "status": "failed", "error": str(e.detail)})
    p.results = results
    if blocking:
        p.status = "needs_clarification"
    elif any(a["status"] == "validated" for a in writes):
        p.status = "proposed"
    else:
        p.status = "executed" if results else ("failed" if writes else "needs_clarification")
        p.executed_at = now() if results else None
    p.actions = list(p.actions)
    speak = []
    for r in results:
        speak.append(_speak_result(r, lang))
    if blocking:
        speak.append(blocking[0]["question"])
    elif p.status == "proposed":
        speak += [a["summary"] for a in writes if a["status"] == "validated"]
        speak.append(tr("confirm", lang))
    return {"plan_id": str(p.id), "version": p.version, "status": p.status, "planner": p.planner, "expires_at": p.expires_at.isoformat(),
            "language": out.get("language") if out else None, "transcript_masked": out.get("masked") if out else None, "normalised": out.get("normalised") if out else None,
            "clauses": out.get("clauses") if out else None, "actions": p.actions, "clarifications": p.clarifications, "results": results,
            "needs_confirmation": p.status == "proposed", "speak": " ".join(s for s in speak if s), "response_lang": lang}


def _speak_result(r: dict, lang: str) -> str:
    if r["status"] != "executed":
        return r.get("error") or ""
    res = r["result"]
    items = res.get("items")
    if items is None and "overdue" in res:
        items = res["overdue"] + res["due_today"] + res["upcoming"]
    if isinstance(items, list):
        if not items:
            return tr("none", lang)
        names = ", ".join(sorted({str(i.get("patient") or i.get("name") or i.get("head_name") or "") for i in items[:6]} - {""}))
        return tr("items", lang, n=len(items)) + (f": {names}" if names else "")
    if r["intent"] == "search_knowledge":
        g = res.get("guidance") or {}
        return g.get("answer") or g.get("message") or "The knowledge base is not ready."
    return ""


def load_plan(db: Session, user: User, plan_id: uuid.UUID, version: int, lock: bool = False) -> ActionPlan:
    st = select(ActionPlan).where(ActionPlan.id == plan_id)
    if lock:
        st = st.with_for_update()
    p = db.scalar(st)
    if not p or p.user_id != user.id:
        raise HTTPException(404, "Plan not found")
    if p.version != version:
        raise HTTPException(409, detail={"message": "This plan was changed. Review the latest version.", "current_version": p.version})
    return p


def clarify(db: Session, user: User, plan_id: uuid.UUID, version: int, answers: dict, text: str | None, remove: list[str], gps: dict | None) -> dict:
    p = load_plan(db, user, plan_id, version, lock=True)
    if p.status in ("executed", "cancelled", "failed", "partially_failed"):
        raise HTTPException(409, f"Plan already {p.status}")
    if p.expires_at < now():
        p.status = "expired"
        raise HTTPException(410, "This plan expired. Please say the command again.")
    res = dict(p.inputs.get("resolutions") or {})
    if gps:
        p.inputs = {**p.inputs, "gps": gps}
    pending = [c for c in p.clarifications]
    for cid, val in (answers or {}).items():
        c = next((x for x in pending if x["id"] == cid), None)
        if not c:
            raise HTTPException(422, f"Unknown question {cid}")
        if c["options"] and val not in {o["key"] for o in c["options"]}:
            raise HTTPException(422, "Not one of the offered choices")
        if val == "none":
            raise HTTPException(422, "Say the full name, or register the person first.")
        res[cid] = val
    if text and text.strip():
        open_c = [c for c in pending if c.get("blocking")] or [c for c in pending if c["kind"] == "missing_field"]
        handled = False
        if open_c:
            c = open_c[0]
            if c["options"]:
                k = planner.parse_choice(text, c["options"])
                if k and k != "none":
                    res[c["id"]] = k
                    handled = True
            elif c["kind"] == "missing_date":
                from .dates import find_date
                from .text import expand_tokens, tokenize

                d = find_date(text, expand_tokens(tokenize(text)), today_local())
                if d:
                    res[c["id"]] = d["date"]
                    handled = True
            elif c["kind"] == "missing_field" and c.get("field") == "name":
                res[c["id"]] = text.strip()[:120]
                handled = True
        if not handled:
            # free speech while reviewing = correction of the draft visit fields ("actually 130 by 90", "no fever")
            from .extract import extract

            ex = extract(planner.normalize_text(text), correction=True, slot=(open_c[0].get("field") if open_c and open_c[0]["kind"] == "missing_field" else None))
            target = next((a for a in p.actions if a["intent"] in ("record_visit", "correct_visit")), None)
            flds = [f.as_dict() for f in ex.fields if f.field in planner.VISIT_FIELDS]
            if target and flds:
                for f in flds:
                    f["provenance"] = "rules:follow-up-utterance"
                key = f"fields@{target['id']}"
                res[key] = planner._dedupe_fields((res.get(key) or []) + flds)
                handled = True
        if not handled:
            raise HTTPException(422, "I did not understand that answer. Please choose one of the options.")
    res["removed"] = sorted(set(res.get("removed", [])) | set(remove or []))
    cmd = db.get(VoiceCommand, p.command_id)
    ctx = build_context(db, user, p.inputs.get("selected_programme"), p.inputs.get("gps"), res)
    out = planner.plan(cmd.transcript, ctx)
    p.version += 1
    p.actions, p.clarifications, p.payload_hash = out["actions"], out["clarifications"], _h(out["actions"])
    p.inputs = {**p.inputs, "resolutions": res}
    p.expires_at = now() + timedelta(minutes=settings().plan_ttl_minutes)
    resp = _finish(db, user, p, out, p.inputs.get("response_lang", "en"))
    audit(db, "voice_clarify", user, "action_plan", p.id, None, version=p.version)
    return resp


# ───────────────────────── confirm / execute ─────────────────────────

def confirm(db: Session, user: User, plan_id: uuid.UUID, version: int, idem_key: str, spoken: str | None, request=None) -> dict:
    p = load_plan(db, user, plan_id, version, lock=True)
    if p.status in ("executed", "partially_failed", "failed") and p.confirm_key:
        if p.confirm_key != idem_key:
            raise HTTPException(409, "This plan was already confirmed by another request")
        return _receipts_out(db, p, replay=True)
    if p.status != "proposed":
        raise HTTPException(409, f"Plan is {p.status}; it cannot be confirmed")
    if p.expires_at < now():
        p.status = "expired"
        raise HTTPException(410, "This plan expired. Please say the command again.")
    if spoken is not None:
        ans = planner.parse_confirmation(spoken)
        if ans == "no":
            p.status = "cancelled"
            audit(db, "voice_cancel", user, "action_plan", p.id, request)
            return {"plan_id": str(p.id), "status": "cancelled", "receipts": [], "speak": "Cancelled. Nothing was saved."}
        if ans == "correct":
            return {**clarify(db, user, plan_id, version, {}, spoken, [], None), "corrected": True}
        if ans != "yes":
            raise HTTPException(422, detail={"message": "Please say yes to save or no to cancel.", "heard": ans})
    if p.payload_hash != _h(p.actions):
        raise HTTPException(409, "Plan integrity check failed")
    p.confirm_key = idem_key
    writes = [a for a in p.actions if a["write"] and a["status"] == "validated"]
    receipts: list[ActionReceipt] = []
    done: dict[str, dict] = {}
    try:
        with db.begin_nested():  # all related writes commit together or not at all
            for a in writes:
                key = _h([str(user.id), str(p.id), p.version, a["id"], p.payload_hash])[:64]
                prior = db.scalar(select(ActionReceipt).where(ActionReceipt.idempotency_key == key))
                if prior:
                    receipts.append(prior)
                    continue
                if any(d not in done and any(w["id"] == d for w in writes) for d in a["depends_on"]):
                    raise RuntimeError(f"dependency of {a['id']} not executed")
                t0 = now()
                etype, eid, result = execute_write(db, user, a, p, key, request)
                r = ActionReceipt(plan_id=p.id, user_id=user.id, action_id=a["id"], intent=a["intent"], status="executed", idempotency_key=key, payload_hash=p.payload_hash,
                                  entity_type=etype, entity_id=eid, result=result, started_at=t0, finished_at=now())
                db.add(r)
                db.flush()
                receipts.append(r)
                done[a["id"]] = result
                a["status"] = "executed"
        p.status = "executed"
    except (HTTPException, RuntimeError, ValueError) as e:
        msg = str(e.detail) if isinstance(e, HTTPException) else str(e)
        failed_id = next((a["id"] for a in writes if a["id"] not in done), None)
        receipts = []
        for a in writes:
            st = "failed" if a["id"] == failed_id else "rolled_back"
            a["status"] = st
            r = ActionReceipt(plan_id=p.id, user_id=user.id, action_id=a["id"], intent=a["intent"], status=st,
                              idempotency_key=_h([str(user.id), str(p.id), p.version, a["id"], p.payload_hash, "fail", st])[:64], payload_hash=p.payload_hash,
                              error=msg[:300] if st == "failed" else "rolled back because another action failed", finished_at=now())
            db.add(r)
            receipts.append(r)
        p.status = "failed"
    p.actions = [dict(a) for a in p.actions]
    p.payload_hash = _h(p.actions)
    p.executed_at = now()
    if p.status == "executed":
        _update_context(db, user, writes, done)
    db.flush()
    audit(db, "voice_execute", user, "action_plan", p.id, request, status=p.status, n=len(writes))
    return _receipts_out(db, p)


def _receipts_out(db: Session, p: ActionPlan, replay: bool = False) -> dict:
    rs = db.scalars(select(ActionReceipt).where(ActionReceipt.plan_id == p.id).order_by(ActionReceipt.started_at)).all()
    lang = (p.inputs or {}).get("response_lang", "en")
    ok = [r for r in rs if r.status == "executed"]
    speak = (tr("saved", lang) + ": " + "; ".join(r.result.get("summary", r.intent) for r in ok)) if p.status == "executed" else \
        tr("failed", lang) + ": " + "; ".join(r.error or "" for r in rs if r.status == "failed")
    return {"plan_id": str(p.id), "version": p.version, "status": p.status, "replay": replay,
            "receipts": [{"action_id": r.action_id, "intent": r.intent, "status": r.status, "entity_type": r.entity_type, "entity_id": r.entity_id, "result": r.result,
                          "error": r.error, "started_at": r.started_at.isoformat(), "finished_at": r.finished_at.isoformat() if r.finished_at else None} for r in rs],
            "actions": p.actions, "speak": speak}


def _update_context(db: Session, user: User, writes: list[dict], done: dict):
    pid = next((a.get("patient_id") for a in reversed(writes) if a.get("patient_id")), None)
    vid = next((done[a["id"]].get("visit_id") for a in reversed(writes) if a["id"] in done and done[a["id"]].get("visit_id")), None)
    c = db.get(VoiceContext, user.id) or VoiceContext(user_id=user.id)
    if pid:
        c.patient_id = uuid.UUID(pid)
    if vid:
        c.visit_id = uuid.UUID(vid)
    c.expires_at = now() + timedelta(minutes=settings().plan_ttl_minutes)
    db.merge(c)


def _patient(db: Session, user: User, pid: str | None) -> Patient:
    if not pid:
        raise HTTPException(422, "No person selected")
    p = db.get(Patient, uuid.UUID(pid))
    if not p or p.status != "active":
        raise HTTPException(404, "Person not found")
    assert_village(db, user, p.village_id)  # re-checked at execution time
    return p


def execute_write(db: Session, user: User, a: dict, plan: ActionPlan, key: str, request) -> tuple[str, str, dict]:
    if a["intent"] not in ROLE_INTENTS.get(user.role or "", set()) or a["intent"] not in WRITE_INTENTS:
        raise HTTPException(403, f"Not allowed: {a['intent']}")
    it = a["intent"]
    cmd = db.get(VoiceCommand, plan.command_id)
    if it == "record_visit":
        from ...routers.visits import VisitIn, create_visit

        p = _patient(db, user, a["patient_id"])
        fields = to_visit_fields(a["fields"], a.get("derived"))
        if a.get("mode") == "update" and a.get("target_visit_id"):
            v = db.get(Visit, uuid.UUID(a["target_visit_id"]))
            v, rev = R.correct_visit(db, user, v, [f for f in fields if f["source"] != "derived_from_lmp"], "Voice update of today's visit", "voice", request=request)
            return "visit", str(v.id), {"visit_id": str(v.id), "revision": rev.revision, "risk": v.risk_level, "status": v.status, "summary": a["summary"]}
        body = VisitIn(client_uuid=uuid.uuid5(NS, key), patient_id=p.id, programme=a["programme"], visited_at=datetime.now(timezone.utc), fields=fields,
                       transcript_masked=(cmd.transcript_masked or "")[:2000], confirmed=True, provenance="voice")
        v, _ = create_visit(db, user, body, request)
        return "visit", str(v.id), {"visit_id": str(v.id), "risk": v.risk_level, "status": v.status, "missing": v.missing_fields, "review": v.review_status,
                                    "summary": a["summary"] + (" (INCOMPLETE)" if v.status == "incomplete" else "")}
    if it == "correct_visit":
        v = db.get(Visit, uuid.UUID(a["visit_id"]))
        if not v:
            raise HTTPException(404, "Visit not found")
        v, rev = R.correct_visit(db, user, v, to_visit_fields(a["fields"]), a.get("reason") or "Voice correction", "voice", request=request)
        return "visit", str(v.id), {"visit_id": str(v.id), "revision": rev.revision, "risk": v.risk_level, "review": v.review_status, "summary": a["summary"]}
    if it == "create_followup":
        p = _patient(db, user, a["patient_id"])
        ap = R.create_followup(db, user, p, date.fromisoformat(str(a["due_date"])), a.get("kind", "follow_up"), a.get("title") or "Follow-up visit", "Created by voice", request)
        return "appointment", str(ap.id), {"appointment_id": str(ap.id), "due_date": ap.due_date.isoformat(), "summary": a["summary"]}
    if it in ("reschedule_followup", "complete_followup"):
        ap = db.get(Appointment, uuid.UUID(a["appointment_id"])) if a.get("appointment_id") else None
        if not ap:
            raise HTTPException(404, "Follow-up not found")
        assert_village(db, user, ap.village_id)
        if ap.status != "scheduled":
            raise HTTPException(409, f"Follow-up is already {ap.status}")
        if it == "reschedule_followup":
            nd = date.fromisoformat(str(a["new_date"]))
            if nd < today_local():
                raise HTTPException(422, "Cannot move a follow-up into the past")
            ap.due_date = nd
        else:
            ap.status = "done"
        audit(db, "appointment_updated", user, "appointment", ap.id, request, via="voice", status=ap.status)
        return "appointment", str(ap.id), {"appointment_id": str(ap.id), "due_date": ap.due_date.isoformat(), "status": ap.status, "summary": a["summary"]}
    if it == "record_vaccination":
        p = _patient(db, user, a["patient_id"])
        v = R.record_vaccination(db, user, p, a["vaccine"], a.get("dose"), a["vaccination_status"], date.fromisoformat(str(a["on_date"])), "voice", uuid.uuid5(NS, key), request)
        return "vaccination", str(v.id), {"vaccination_id": str(v.id), "appointment_reconciled": str(v.appointment_id) if v.appointment_id else None, "summary": a["summary"]}
    if it == "register_location":
        p = _patient(db, user, a["patient_id"])
        if not a.get("consent"):
            raise HTTPException(422, "Location consent not recorded")
        h = db.get(Household, p.household_id)
        from ...routers.patients import LocationIn, _set_location

        _set_location(h, LocationIn(lat=a["lat"], lng=a["lng"], accuracy_m=a.get("accuracy_m"), source="gps"))
        h.location_consent = True
        h.version += 1
        audit(db, "household_location_set", user, "household", h.id, request, via="voice", accuracy_m=a.get("accuracy_m"))
        return "household", str(h.id), {"household_id": str(h.id), "summary": a["summary"]}
    if it == "create_alert":
        p = _patient(db, user, a["patient_id"])
        al = R.raise_alert(db, user, "asha_request", "info", p, None, f"ASHA asks for review: {p.name}", a.get("note"))
        return "alert", str(al[0].id), {"alert_id": str(al[0].id), "summary": a["summary"]}
    if it == "acknowledge_alert":
        st = R.scope(db, user, select(Alert).where(Alert.status == "open"), Alert.village_id)
        if a.get("patient_id"):
            st = st.where(Alert.patient_id == uuid.UUID(a["patient_id"]))
        rows = db.scalars(st.limit(20)).all()
        if not rows:
            raise HTTPException(404, "No open alerts")
        for al in rows:
            R.transition_alert(db, user, al, "acknowledged", "Acknowledged by voice", request)
        return "alert", str(rows[0].id), {"count": len(rows), "summary": a["summary"]}
    if it == "create_referral":
        from ...routers.visits import ReferralIn, create_referral

        p = _patient(db, user, a["patient_id"])
        last = db.scalar(select(Visit).where(Visit.patient_id == p.id).order_by(Visit.visited_at.desc()))
        r, _ = create_referral(db, user, ReferralIn(client_uuid=uuid.uuid5(NS, key), patient_id=p.id, visit_id=last.id if last else None,
                                                    urgency="urgent" if not last or last.risk_level != "red" else "emergency", send_now=True), request)
        return "referral", str(r.id), {"referral_id": str(r.id), "summary": a["summary"]}
    if it == "register_patient":
        from ...routers.patients import PatientIn, create_patient

        if not a.get("household_id"):
            raise HTTPException(422, "Household required")
        lmp = None
        ga = a.get("gestational_age")
        if ga:
            days = int(ga["value"] * (30.44 if ga["unit"] == "months" else 7)) - (15 if ga["unit"] == "months" else 3)
            lmp = today_local() - timedelta(days=max(days, 0))
        pt = create_patient(db, user, PatientIn(client_uuid=uuid.uuid5(NS, key), household_id=uuid.UUID(a["household_id"]), name=a["name"], sex="F" if a.get("programme") == "ANC" else None,
                                                programmes=[a["programme"]], lmp_date=lmp, consent_care_records=bool(a.get("consent"))), request)
        return "patient", str(pt.id), {"patient_id": str(pt.id), "lmp_estimated": lmp.isoformat() if lmp else None, "summary": a["summary"]}
    if it == "record_family_survey":
        h = db.get(Household, uuid.UUID(a["household_id"])) if a.get("household_id") else None
        if not h:
            raise HTTPException(404, "Household not found")
        s = R.record_survey(db, user, h, today_local(), bool(a.get("consent")), a.get("indicators") or {}, a.get("member_count"), None, "complete", "voice", uuid.uuid5(NS, key), request)
        return "family_survey", str(s.id), {"survey_id": str(s.id), "summary": a["summary"]}
    raise HTTPException(400, f"Unsupported action {it}")


# ───────────────────────── reads ─────────────────────────

def run_read(db: Session, user: User, a: dict, gps: dict | None) -> dict:
    it = a["intent"]
    pid = uuid.UUID(a["patient_id"]) if a.get("patient_id") else None
    if pid:
        _patient(db, user, a["patient_id"])
    if it == "query_vaccinations":
        return R.vaccination_backlog(db, user, pid)
    if it == "due_tomorrow":
        return {"items": R.appointments_on(db, user, "tomorrow"), "date": a.get("on_date")}
    if it in ("daily_tasks", "speak_tasks"):
        return {"items": R.appointments_on(db, user, "today") + R.appointments_on(db, user, "overdue")}
    if it == "overdue_tasks":
        return {"items": R.appointments_on(db, user, "overdue")}
    if it == "pending_reviews":
        return {"items": R.pending_reviews(db, user)}
    if it == "find_beneficiary":
        from ...routers.common import patient_out
        from ...routers.patients import norm_name

        q = norm_name(a.get("query") or "")
        if pid:
            rows = [db.get(Patient, pid)]
        else:
            first = q.split()[0] if q else ""
            rows = [p for p in db.scalars(R.scope(db, user, select(Patient).where(Patient.status == "active"), Patient.village_id).limit(2000))
                    if first and (first in p.name_norm or any(first in norm_name(x) for x in (p.aliases or [])))][:10]
        return {"items": [{**patient_out(p), "name": p.name} for p in rows if p]}
    if it == "patient_history":
        vs = db.scalars(select(Visit).where(Visit.patient_id == pid).order_by(Visit.visited_at.desc()).limit(5)).all()
        return {"items": [{"visit_id": str(v.id), "programme": v.programme, "visited_at": v.visited_at.isoformat(), "risk": v.risk_level, "status": v.status,
                           "fields": v.fields} for v in vs]}
    if it == "query_nearby":
        c = a.get("center") or {}
        if c.get("type") == "household":
            h = db.get(Household, uuid.UUID(c["household_id"]))
            lat, lng = h.lat, h.lng
        else:
            lat, lng = c.get("lat"), c.get("lng")
        if lat is None:
            raise HTTPException(422, "No location for the search centre")
        return R.nearby(db, user, lat, lng, float(a.get("radius_km") or 1.0))
    if it == "plan_visits":
        from ...routers.geo import plan_day_route

        return plan_day_route(db, user, gps)
    if it == "coverage_statistics":
        return R.coverage(db, user)
    if it == "schemes":
        from ...routers.patients import patient_schemes

        return patient_schemes(pid, user, db)
    if it == "search_knowledge":
        from .. import rag

        names = [x["name"] for x in roster(db, user)[0]]
        return {"guidance": rag.answer(db, a.get("query") or "", "en", redact_names=names)}
    if it == "navigate":
        return {"navigate": a.get("target")}
    raise HTTPException(400, f"Unsupported read {it}")
