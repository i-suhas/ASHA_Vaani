"""Operator commands. Run from backend/:  python -m app.cli <command> --help

  create-admin   make a phone number an active administrator
  ingest         load the guideline summary pack and any PDFs in knowledge/pdfs into the RAG index
  seed-finale    hackathon demo: fixed numbers, synthetic Karnataka village, flagged visit, pending referral
  seed-demo      create one village with SYNTHETIC people for a demonstration (marked is_synthetic)
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import uuid
from datetime import date, timedelta

from sqlalchemy import select

from .config import ROOT, settings
from .db import session_factory
from .models import Appointment, Assignment, Patient, User, Village, now
from .security import normalise_phone, phone_hash


def _user(db, phone: str, role: str, name: str | None) -> User:
    cc, num = ("+" + phone[1:3], phone[3:]) if phone.startswith("+") else ("+91", phone)
    e164 = normalise_phone(cc, num)
    u = db.scalar(select(User).where(User.phone_hash == phone_hash(e164)))
    if not u:
        u = User(phone_hash=phone_hash(e164), phone=e164)
        db.add(u)
    u.role, u.status = role, "active"
    if name:
        u.name = name
    db.flush()
    return u


def create_admin(a):
    with session_factory()() as db:
        u = _user(db, a.phone, "admin", a.name)
        db.commit()
        print(f"Administrator ready: {u.id}")


def ingest(a):
    from .services import rag

    with session_factory()() as db:
        out = rag.ingest_dir(db)
        db.commit()
    print(json.dumps(out, ensure_ascii=False))


def seed_demo(a):
    """Synthetic data only. The village centre is whatever the operator passes (or none); households get NO coordinates —
    the ASHA captures them on the device with GPS. Names come from the synthetic roster in deployment.json."""
    from .routers.patients import HouseholdIn, PatientIn, create_household, create_patient
    from .routers.visits import FieldIn, VisitIn, create_visit

    cfg = json.loads((ROOT / "src" / "config" / "deployment.json").read_text(encoding="utf-8"))
    roster = cfg["beneficiaries"]
    rnd = random.Random(7)
    with session_factory()() as db:
        v = db.scalar(select(Village).where(Village.name == a.village, Village.district == a.district, Village.state == a.state))
        if not v:
            v = Village(name=a.village, district=a.district, state=a.state, block=a.block, lat=a.lat, lng=a.lng)
            db.add(v)
            db.flush()
        asha = _user(db, a.asha_phone, "asha", a.asha_name)
        anm = _user(db, a.anm_phone, "anm", a.anm_name)
        asha.supervisor_id = anm.id
        for u in (asha, anm):
            if not db.scalar(select(Assignment).where(Assignment.user_id == u.id, Assignment.village_id == v.id)):
                db.add(Assignment(user_id=u.id, village_id=v.id))
        db.flush()
        if db.scalar(select(Patient).where(Patient.village_id == v.id, Patient.is_synthetic.is_(True))):
            print("Synthetic people already exist in this village; nothing added.")
            db.commit()
            return
        n = 0
        for b in roster[: a.count]:
            h = create_household(db, asha, HouseholdIn(village_id=v.id, head_name=b["name"], house_no=str(n + 1)))
            gm = b.get("gestational_month_at_seed")
            lmp = date.today() - timedelta(days=int(gm * 30.4)) if gm else None
            p = create_patient(db, asha, PatientIn(household_id=h.id, name=b["name"], aliases=b["aliases"][:6], sex="F", birth_year=date.today().year - b["age"],
                                                   programmes=[b["program"]], lmp_date=lmp, consent_care_records=True, allow_duplicate=True))
            p.is_synthetic = True
            for hist in b["history"]:
                fields = []
                if hist.get("bp"):
                    s, d = hist["bp"].split("/")
                    fields.append(FieldIn(field="bp", value={"systolic": int(s), "diastolic": int(d)}, source="seed"))
                if hist.get("gestational_month"):
                    fields.append(FieldIn(field="gestational_month", value=hist["gestational_month"], source="seed"))
                fields += [FieldIn(field="symptom", value=x, source="seed") for x in hist.get("symptoms", [])]
                fields += [FieldIn(field="medicine", value=x, source="seed") for x in hist.get("medicines", [])]
                fields += [FieldIn(field="vaccine", value=x, source="seed") for x in hist.get("vaccines", [])]
                at = now() - timedelta(days=hist["days_ago"], hours=rnd.randint(0, 3))
                create_visit(db, asha, VisitIn(client_uuid=uuid.uuid4(), patient_id=p.id, programme=hist.get("program", b["program"]), visited_at=at,
                                               fields=fields, confirmed=True))
            for due in b.get("next_due", []):
                kind = {"td_2": "vaccine", "imm_6wk": "vaccine", "anc_checkup": "anc_checkup", "ncd_followup": "ncd_screening"}.get(due["type"], "follow_up")
                db.add(Appointment(patient_id=p.id, village_id=v.id, assigned_to=asha.id, kind=kind, title=due["type"].replace("_", " "),
                                   due_date=date.today() + timedelta(days=due["due_in_days"]), created_by=asha.id))
            n += 1
        db.commit()
        print(f"Seeded {n} SYNTHETIC people in {v.name}, {v.district}, {v.state}. ASHA {asha.id}, ANM {anm.id}.")


FINALE_PEOPLE = [
    # household key, house no, (lat, lng) or None, name, aliases, sex, age, programmes, pregnancy month
    ("hegde", "12", (12.2652, 76.5731), "Kavya Hegde", ["Kavya"], "F", 24, ["ANC"], 8),
    ("gowda", "7", (12.2638, 76.5702), "Lakshmi Gowda", ["Lakshmi"], "F", 27, ["ANC"], 5),
    ("gowda", "7", None, "Manjunath Gowda", ["Manjunath", "Manju"], "M", 58, ["NCD"], None),
    ("shetty", "21", (12.2671, 76.5759), "Roopa Shetty", ["Roopa"], "F", 26, ["PNC_IMM"], None),
    ("shetty", "21", None, "Baby of Roopa Shetty", ["Roopa baby", "Baby Roopa"], "F", 0, ["PNC_IMM"], None),
    ("naik", "3", (12.2619, 76.5688), "Savitha Naik", ["Savitha"], "F", 30, ["ANC"], 3),
    ("shanthamma", "15", (12.2685, 76.5715), "Shanthamma", ["Shantha"], "F", 63, ["NCD"], None),
    ("rao", "28", None, "Meghana Rao", ["Meghana"], "F", 22, ["ANC"], 6),  # no saved location → shows as "skipped" in route planning
]


def seed_finale(a):
    """Hackathon finale demo: fixed demo numbers, one SYNTHETIC Karnataka village near Mysuru, 8 synthetic people with
    house coordinates, upcoming vaccinations, pregnancies, a high-risk flagged visit, a pending referral, a pending sign-up,
    one administrator-verified facility and one awaiting verification. Safe to run twice (no duplicates)."""
    from .models import Facility, Household, Referral
    from .routers.patients import HouseholdIn, LocationIn, PatientIn, create_household, create_patient
    from .routers.visits import FieldIn, ReferralIn, VisitIn, create_referral, create_visit

    with session_factory()() as db:
        admin = _user(db, "9800000001", "admin", "Demo Administrator")
        v = db.scalar(select(Village).where(Village.name == "Hosahalli (synthetic)", Village.district == "Mysuru"))
        if not v:
            v = Village(name="Hosahalli (synthetic)", block="Mysuru taluk", district="Mysuru", state="Karnataka", lat=12.2650, lng=76.5725, created_by=admin.id)
            db.add(v)
            db.flush()
        asha = _user(db, "9800000002", "asha", "Savitri (demo ASHA)")
        anm = _user(db, "9800000003", "anm", "Nirmala (demo ANM)")
        asha.supervisor_id = anm.id
        asha.preferred_lang = "en"
        for u in (asha, anm):
            if not db.scalar(select(Assignment).where(Assignment.user_id == u.id, Assignment.village_id == v.id)):
                db.add(Assignment(user_id=u.id, village_id=v.id))
        # a pending sign-up for the "approve a user" demo step
        e164 = normalise_phone("+91", "9800000004")
        if not db.scalar(select(User).where(User.phone_hash == phone_hash(e164))):
            db.add(User(phone_hash=phone_hash(e164), phone=e164, name="New ASHA (pending demo)", status="pending"))
        for name, kind, lat, lng, verified, notes in [
            ("Primary Health Centre Hosahalli (synthetic)", "phc", 12.2701, 76.5792, True, "Synthetic demo facility, verified by the demo administrator."),
            ("Sub-centre Kalludi (synthetic)", "sub_centre", 12.2580, 76.5650, False, "Synthetic demo facility awaiting administrator verification."),
        ]:
            if not db.scalar(select(Facility).where(Facility.name == name)):
                db.add(Facility(name=name, kind=kind, lat=lat, lng=lng, source="admin", verified=verified, verified_by=admin.id if verified else None,
                                verified_at=now() if verified else None, notes=notes, phone="+91 00000 00000" if verified else None))
        db.flush()
        if db.scalar(select(Patient).where(Patient.village_id == v.id, Patient.is_synthetic.is_(True))):
            _seed_v3(db, admin, asha, anm, v)
            db.commit()
            print("Finale demo data already present; users and facilities refreshed.")
            return
        homes: dict[str, Household] = {}
        people: dict[str, Patient] = {}
        for key, no, loc, name, aliases, sex, age, progs, month in FINALE_PEOPLE:
            if key not in homes:
                body = HouseholdIn(village_id=v.id, head_name=name if key != "gowda" else "Manjunath Gowda", house_no=no, address=f"House {no}, Hosahalli (synthetic)",
                                   location=LocationIn(lat=loc[0], lng=loc[1], accuracy_m=8, source="manual") if loc else None)
                homes[key] = create_household(db, asha, body)
            lmp = date.today() - timedelta(days=int(month * 30.4)) if month else None
            p = create_patient(db, asha, PatientIn(household_id=homes[key].id, name=name, aliases=aliases, sex=sex, birth_year=date.today().year - age,
                                                   programmes=progs, lmp_date=lmp, consent_care_records=True, allow_duplicate=True))
            p.is_synthetic = True
            people[name] = p
        db.flush()

        def visit(person, prog, days_ago, bp=None, month=None, symptoms=(), medicines=(), vaccines=()):
            f = []
            if bp:
                f.append(FieldIn(field="bp", value={"systolic": bp[0], "diastolic": bp[1]}, source="seed"))
            if month:
                f.append(FieldIn(field="gestational_month", value=month, source="seed"))
            f += [FieldIn(field="symptom", value=x, source="seed") for x in symptoms]
            f += [FieldIn(field="medicine", value=x, source="seed") for x in medicines]
            f += [FieldIn(field="vaccine", value=x, source="seed") for x in vaccines]
            vis, _ = create_visit(db, asha, VisitIn(client_uuid=uuid.uuid4(), patient_id=people[person].id, programme=prog,
                                                    visited_at=now() - timedelta(days=days_ago, hours=2), fields=f, confirmed=True))
            return vis

        visit("Lakshmi Gowda", "ANC", 9, bp=(112, 72), month=5, medicines=["iron_folic_acid", "calcium"])
        visit("Savitha Naik", "ANC", 14, bp=(108, 70), month=3, vaccines=["td_vaccine"], medicines=["iron_folic_acid"])
        visit("Roopa Shetty", "PNC_IMM", 6, symptoms=["no_complaints"])
        visit("Shanthamma", "NCD", 20, bp=(146, 92))  # amber: raised BP on screening
        # High-risk example: severe hypertension at 8 months → red, flagged for ANM review, with a pending referral
        hr = visit("Kavya Hegde", "ANC", 1, bp=(164, 112), month=8, symptoms=["severe_headache", "swelling_face_hands"], medicines=["iron_folic_acid"])
        fac = db.scalar(select(Facility).where(Facility.name.like("Primary Health Centre Hosahalli%")))
        if not db.scalar(select(Referral).where(Referral.patient_id == people["Kavya Hegde"].id)):
            create_referral(db, asha, ReferralIn(client_uuid=uuid.uuid4(), patient_id=people["Kavya Hegde"].id, visit_id=hr.id, urgency="urgent",
                                                 facility_id=fac.id if fac else None, facility_name=fac.name if fac else None,
                                                 note="Synthetic demo: BP 164/112 at 8 months with headache. Please review today.", send_now=True))
        from .services.voice.dates import today_local

        today = today_local()
        for person, kind, title, days in [
            ("Baby of Roopa Shetty", "vaccine", "Pentavalent-2, OPV-2, Rota-2 (10 weeks)", 2),
            ("Savitha Naik", "vaccine", "Td-2 (pregnancy)", 1),
            ("Kavya Hegde", "anc_checkup", "ANC check-up (4th visit)", 0),
            ("Meghana Rao", "anc_checkup", "ANC check-up and Hb test", -1),
            ("Manjunath Gowda", "ncd_screening", "BP and sugar screening (30+)", 3),
            ("Lakshmi Gowda", "vaccine", "Td booster due", 5),
        ]:
            db.add(Appointment(patient_id=people[person].id, village_id=v.id, assigned_to=asha.id, kind=kind, title=title,
                               due_date=today + timedelta(days=days), created_by=asha.id))
        db.flush()
        _seed_v3(db, admin, asha, anm, v)
        db.commit()
        print(f"Finale demo ready: {len(people)} SYNTHETIC people in {v.name}, {v.district}, {v.state} (+ Kalludi judge-mode village).")
        print("Sign in (development OTP is shown on screen): admin 9800000001 · ASHA 9800000002 · ANM 9800000003 · pending 9800000004")


def _seed_v3(db, admin, asha, anm, v):
    """Judge-mode additions (idempotent): a second village, a second 'Lakshmi' in the same catchment (forces voice
    disambiguation), a child with an overdue vaccine, a reviewed case, a family survey, and a Family-programme household."""
    from .models import Appointment, FamilySurvey, Household, Visit
    from .routers.patients import HouseholdIn, LocationIn, PatientIn, create_household, create_patient
    from .services.voice.dates import today_local

    k = db.scalar(select(Village).where(Village.name == "Kalludi (synthetic)", Village.district == "Mysuru"))
    if k:
        return
    k = Village(name="Kalludi (synthetic)", block="Mysuru taluk", district="Mysuru", state="Karnataka", lat=12.2731, lng=76.5841, created_by=admin.id)
    db.add(k)
    db.flush()
    for u in (asha, anm):
        db.add(Assignment(user_id=u.id, village_id=k.id))
    db.flush()
    h1 = create_household(db, asha, HouseholdIn(village_id=k.id, head_name="Ramesh Naik", house_no="4", address="House 4, Kalludi (synthetic)",
                                                location=LocationIn(lat=12.2734, lng=76.5846, accuracy_m=10, source="manual")))
    h2 = create_household(db, asha, HouseholdIn(village_id=k.id, head_name="Geetha Kumar", house_no="9", address="House 9, Kalludi (synthetic)",
                                                location=LocationIn(lat=12.2726, lng=76.5833, accuracy_m=12, source="manual")))
    year = today_local().year
    ln = create_patient(db, asha, PatientIn(household_id=h1.id, name="Lakshmi Naik", aliases=["Lakshmi", "Laxmi"], sex="F", birth_year=year - 52,
                                            programmes=["NCD"], consent_care_records=True, allow_duplicate=True))
    ln.is_synthetic = True
    rn = create_patient(db, asha, PatientIn(household_id=h1.id, name="Ramesh Naik", aliases=["Ramesh"], sex="M", birth_year=year - 55,
                                            programmes=["NCD"], consent_care_records=True, allow_duplicate=True))
    rn.is_synthetic = True
    gk = create_patient(db, asha, PatientIn(household_id=h2.id, name="Geetha Kumar", aliases=["Geetha"], sex="F", birth_year=year - 25,
                                            programmes=["PNC_IMM"], consent_care_records=True, allow_duplicate=True))
    gk.is_synthetic = True
    gb = create_patient(db, asha, PatientIn(household_id=h2.id, name="Baby of Geetha Kumar", aliases=["Geetha baby"], sex="M", birth_year=year,
                                            programmes=["PNC_IMM"], consent_care_records=True, allow_duplicate=True))
    gb.is_synthetic = True
    db.flush()
    t = today_local()
    for pt, kind, title, days in [(gb, "vaccine", "Pentavalent-1, OPV-1, Rota-1 (6 weeks)", -3), (ln, "ncd_screening", "Repeat BP check", 1),
                                  (rn, "ncd_screening", "BP and sugar screening (30+)", 0)]:
        db.add(Appointment(patient_id=pt.id, village_id=k.id, assigned_to=asha.id, kind=kind, title=title, due_date=t + timedelta(days=days), created_by=asha.id))
    # a case the ANM has already reviewed (shows in the Reviewed tab)
    sh = db.scalar(select(Visit).where(Visit.programme == "NCD", Visit.risk_level == "amber", Visit.village_id == v.id))
    if sh and sh.review_status == "pending":
        sh.review_status, sh.review_action, sh.review_note, sh.reviewed_by, sh.reviewed_at = "reviewed", "visit_today", "Synthetic: repeat BP in 1 week.", anm.id, now()
        from .models import Alert

        for al in db.scalars(select(Alert).where(Alert.visit_id == sh.id)):
            al.status, al.resolved_by, al.resolved_at, al.resolution_note = "resolved", anm.id, now(), "Reviewed (synthetic)"
    gowda = db.scalar(select(Household).where(Household.head_name == "Manjunath Gowda", Household.village_id == v.id))
    if gowda:
        db.add(FamilySurvey(household_id=gowda.id, village_id=v.id, asha_id=asha.id, surveyed_on=t - timedelta(days=40), consent=True,
                            indicators={"toilet": True, "safe_water": True, "ration_card": True}, member_count=4, status="complete"))
    db.flush()


def _reset_cmd(a):
    if not a.yes:
        print("Refusing: add --yes to delete synthetic demo records (real records are never touched).")
        return
    with session_factory()() as db:
        n = reset_synthetic(db)
        db.commit()
    print(f"Removed {n['patients']} synthetic people and their records.")
    seed_finale(a)


def reset_synthetic(db) -> dict:
    """Deletes ONLY synthetic demo records (patients flagged is_synthetic and their households/visits/alerts…). Real users stay."""
    from sqlalchemy import delete

    from .models import (ActionPlan, Alert, Appointment, Consent, Enrolment, FamilySurvey, Household, Measurement, Referral, ReferralMessage, Vaccination,
                         Visit, VisitRevision, VoiceCommand, VoiceContext)

    pids = list(db.scalars(select(Patient.id).where(Patient.is_synthetic.is_(True))))
    hids = list(db.scalars(select(Patient.household_id).where(Patient.id.in_(pids)))) if pids else []
    vids = list(db.scalars(select(Visit.id).where(Visit.patient_id.in_(pids)))) if pids else []
    rids = list(db.scalars(select(Referral.id).where(Referral.patient_id.in_(pids)))) if pids else []
    n = {"patients": len(pids)}
    db.execute(delete(VoiceContext))
    db.execute(delete(Appointment).where(Appointment.patient_id.in_(pids)))
    db.execute(delete(ReferralMessage).where(ReferralMessage.referral_id.in_(rids)))
    db.execute(delete(Referral).where(Referral.id.in_(rids)))
    db.execute(delete(Alert).where(Alert.patient_id.in_(pids)))
    db.execute(delete(Vaccination).where(Vaccination.patient_id.in_(pids)))
    db.execute(delete(VisitRevision).where(VisitRevision.visit_id.in_(vids)))
    db.execute(delete(Measurement).where(Measurement.patient_id.in_(pids)))
    db.execute(delete(Visit).where(Visit.id.in_(vids)))
    db.execute(delete(Consent).where(Consent.patient_id.in_(pids)))
    db.execute(delete(Enrolment).where(Enrolment.patient_id.in_(pids)))
    db.execute(delete(Patient).where(Patient.id.in_(pids)))
    db.execute(delete(FamilySurvey).where(FamilySurvey.household_id.in_(hids)))
    db.execute(delete(Household).where(Household.id.in_(hids), ~Household.id.in_(select(Patient.household_id))))
    syn = list(db.scalars(select(Village.id).where(Village.name.like("%(synthetic)"))))
    db.execute(delete(Assignment).where(Assignment.village_id.in_(syn)))
    db.execute(delete(ActionPlan).where(ActionPlan.command_id.in_(select(VoiceCommand.id))))
    db.execute(delete(VoiceCommand))
    from .models import Facility

    db.execute(delete(Village).where(Village.id.in_(syn)))
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m app.cli")
    sub = ap.add_subparsers(required=True)
    p = sub.add_parser("create-admin")
    p.add_argument("--phone", required=True, help="+91XXXXXXXXXX")
    p.add_argument("--name")
    p.set_defaults(fn=create_admin)
    p = sub.add_parser("ingest")
    p.set_defaults(fn=ingest)
    p = sub.add_parser("reset-demo", help="delete ONLY synthetic demo records, then re-seed the finale demo (needs --yes)")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(fn=_reset_cmd)
    p = sub.add_parser("seed-finale", help="fixed demo numbers + synthetic Karnataka village (hackathon finale)")
    p.set_defaults(fn=seed_finale)
    p = sub.add_parser("seed-demo")
    p.add_argument("--village", required=True)
    p.add_argument("--district", required=True)
    p.add_argument("--state", required=True)
    p.add_argument("--block")
    p.add_argument("--lat", type=float, help="village centre, if you know it (optional)")
    p.add_argument("--lng", type=float)
    p.add_argument("--asha-phone", required=True)
    p.add_argument("--asha-name", default="Demo ASHA")
    p.add_argument("--anm-phone", required=True)
    p.add_argument("--anm-name", default="Demo ANM")
    p.add_argument("--count", type=int, default=8)
    p.set_defaults(fn=seed_demo)
    a = ap.parse_args(argv)
    problems = settings().check()
    if problems and settings().is_production:
        sys.exit("; ".join(problems))
    a.fn(a)


if __name__ == "__main__":
    main()
