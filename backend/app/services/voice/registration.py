"""Voice registration for all four programmes — guided (one question at a time) and one-shot (one sentence).

Both modes use the SAME draft schema and the SAME commit operation. The draft lives in the client until the worker
confirms the read-back; nothing is written per answer. Values come only from what was said (never invented); an
unclear answer is asked again; corrections ("change the age to 26", "BP is actually 130 over 90") update only the
named field. After "yes" the commit runs in one transaction with an idempotency key.
"""
from __future__ import annotations

import re
import uuid
from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...models import Patient, Village
from ...security import village_ids
from . import lexicon as L
from .dates import find_date, today_local
from .entities import latin_key
from .extract import extract, find_numbers
from .planner import parse_confirmation
from .text import expand_tokens, normalize_text, similarity, tokenize

NS = uuid.UUID("5b0e6a43-7f0e-4a3b-9a55-1f0b2c7d9e10")

# field → (mandatory, question per language). Order = order of questions.
SCHEMA: dict[str, list[tuple[str, bool]]] = {
    "ANC": [("name", True), ("age", True), ("village", True), ("gestational_age", True), ("bp", False)],
    "PNC_IMM": [("name", True), ("age", True), ("sex", True), ("village", True), ("weight_kg", False)],
    "NCD": [("name", True), ("age", True), ("sex", True), ("village", True), ("bp", False), ("glucose", False)],
    "FAMILY": [("head_name", True), ("village", True), ("house_no", False), ("member_count", True), ("consent", True)],
}
Q = {
    "en": {"name": "What is the patient's name?", "head_name": "What is the name of the head of the family?", "age": "What is the age?",
           "village": "Which village does the family live in?", "gestational_age": "How many months pregnant is she?",
           "bp": "What is the blood pressure? Say skip if not measured.", "sex": "Is this a boy or a girl, male or female?",
           "weight_kg": "What is the weight in kilograms? Say skip if not measured.", "glucose": "What is the sugar reading? Say skip if not measured.",
           "house_no": "What is the house number? Say skip if none.", "member_count": "How many people live in the house?",
           "consent": "Does the family agree to this survey and to keeping these records? Say yes or no.",
           "again": "Sorry, I did not catch that.", "confirm": "Is this correct?", "saved": "registration has been saved.",
           "dup": "is already registered in", "same": "Is this the same person?"},
    "kn": {"name": "ರೋಗಿಯ ಹೆಸರು ಏನು?", "head_name": "ಮನೆಯ ಯಜಮಾನರ ಹೆಸರು ಏನು?", "age": "ವಯಸ್ಸು ಎಷ್ಟು?", "village": "ಯಾವ ಊರು?",
           "gestational_age": "ಎಷ್ಟು ತಿಂಗಳ ಗರ್ಭಿಣಿ?", "bp": "ಬಿಪಿ ಎಷ್ಟು? ಅಳೆದಿಲ್ಲದಿದ್ದರೆ skip ಎನ್ನಿ.", "sex": "ಗಂಡು ಅಥವಾ ಹೆಣ್ಣು?",
           "weight_kg": "ತೂಕ ಎಷ್ಟು ಕೆಜಿ? ಇಲ್ಲದಿದ್ದರೆ skip.", "glucose": "ಶುಗರ್ ಎಷ್ಟು? ಇಲ್ಲದಿದ್ದರೆ skip.", "house_no": "ಮನೆ ಸಂಖ್ಯೆ? ಇಲ್ಲದಿದ್ದರೆ skip.",
           "member_count": "ಮನೆಯಲ್ಲಿ ಎಷ್ಟು ಜನ?", "consent": "ಕುಟುಂಬ ಒಪ್ಪಿದೆಯೇ? ಹೌದು ಅಥವಾ ಇಲ್ಲ.", "again": "ಕ್ಷಮಿಸಿ, ಸರಿಯಾಗಿ ಕೇಳಲಿಲ್ಲ.",
           "confirm": "ಇದು ಸರಿಯೇ?", "saved": "ನೋಂದಣಿ ಉಳಿಸಲಾಗಿದೆ.", "dup": "ಈಗಾಗಲೇ ನೋಂದಾಯಿಸಲಾಗಿದೆ:", "same": "ಇವರು ಅದೇ ವ್ಯಕ್ತಿಯೇ?"},
    "hi": {"name": "मरीज़ का नाम क्या है?", "head_name": "परिवार के मुखिया का नाम क्या है?", "age": "उम्र कितनी है?", "village": "कौन सा गाँव?",
           "gestational_age": "कितने महीने की गर्भवती है?", "bp": "बीपी कितना है? नहीं नापा तो skip कहें।", "sex": "लड़का या लड़की, पुरुष या महिला?",
           "weight_kg": "वज़न कितने किलो? नहीं तो skip।", "glucose": "शुगर कितनी है? नहीं तो skip।", "house_no": "मकान नंबर? नहीं तो skip।",
           "member_count": "घर में कितने लोग रहते हैं?", "consent": "क्या परिवार सहमत है? हाँ या नहीं।", "again": "माफ़ कीजिए, समझ नहीं आया।",
           "confirm": "क्या यह सही है?", "saved": "पंजीकरण सहेज लिया गया।", "dup": "पहले से पंजीकृत है:", "same": "क्या यह वही व्यक्ति है?"},
}
SKIP = {"skip", "next", "not measured", "dont know", "don't know", "pata nahi", "gottilla", "illa", "nahi", "no", "none", "nahin", "beda", "ಗೊತ್ತಿಲ್ಲ", "पता नहीं"}
CANCEL = {"cancel", "cancel this", "cancel registration", "stop", "radd", "band karo", "beda", "nillisu", "ರದ್ದು", "रद्द"}
SAVE_WORDS = {"save", "save it", "save the record", "sari", "theek hai", "ಉಳಿಸಿ", "सेव"}
FOLLOW_WORDS = {"follow up", "follow-up", "followup", "next visit", "schedule", "agla visit", "mundina bheti"}
FEMALE = {"female", "girl", "woman", "f", "hennu", "ladki", "mahila", "aurat", "stree", "ಹೆಣ್ಣು", "लड़की", "महिला"}
MALE = {"male", "boy", "man", "m", "gandu", "ladka", "purush", "ಗಂಡು", "लड़का", "पुरुष"}
FIELD_WORDS = {
    "age": {"age", "years", "year", "yrs", "vayassu", "umar", "umr", "varsha", "saal", "ವಯಸ್ಸು", "उम्र"},
    "name": {"name", "naam", "hesaru", "ಹೆಸರು", "नाम"},
    "village": {"village", "gaon", "gram", "ooru", "ಊರು", "गाँव"},
    "member_count": {"members", "people", "persons", "jana", "log", "ಜನ", "लोग"},
    "house_no": {"house", "house number", "mane", "ghar", "makan"},
}
FILLER = {"her", "his", "the", "patient", "patients", "name", "is", "naam", "hai", "hesaru", "avara", "avaru", "register", "new", "please", "it", "its", "called",
          "named", "change", "to", "actually", "mrs", "mr", "smt", "shri", "of", "and", "pregnant", "woman", "lady", "head", "family", "ka", "ki", "ke"}


def _lang(lang: str) -> str:
    return lang if lang in Q else "en"


def _villages(db: Session, user) -> list[Village]:
    ids = village_ids(db, user)
    st = select(Village)
    if ids is not None:
        st = st.where(Village.id.in_(ids or [uuid.uuid4()]))
    return list(db.scalars(st.order_by(Village.name)))


def _match_village(text: str, villages: list[Village]) -> tuple[Village | None, list[Village]]:
    words = [latin_key(t.norm) for t in expand_tokens(tokenize(normalize_text(text))) if len(t.norm) >= 3]
    best, cands = None, []
    for v in villages:
        vk = latin_key(v.name.split("(")[0].strip().split()[0])
        s = max([similarity(w, vk) for w in words] or [0])
        if s >= 0.82:
            cands.append((s, v))
    cands.sort(key=lambda x: -x[0])
    if cands and (len(cands) == 1 or cands[0][0] - cands[1][0] >= 0.1):
        best = cands[0][1]
    return best, [v for _, v in cands]


def _has_any(norm: str, words: set[str]) -> bool:
    return any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", norm) for w in words)


def _name_from(text: str, expect: bool) -> str | None:
    toks = expand_tokens(tokenize(normalize_text(text)))
    claimed = set(extract(text, toks).claimed)
    out = []
    started = False
    for t in toks:
        if t.index in claimed or re.fullmatch(r"[\d/.,]+", t.norm) or t.norm in FILLER or t.norm in SKIP:
            if started:
                break
            continue
        if any(t.norm in ws for ws in FIELD_WORDS.values()) or t.norm in FEMALE | MALE:
            if started:
                break
            continue
        if not expect and not (t.raw[:1].isupper() or not t.raw.isascii()):
            if started:
                break
            continue
        out.append(t.raw.strip(",."))
        started = True
        if len(out) == 3:
            break
    name = " ".join(out).strip()
    return name.title() if name and name.isascii() else (name or None)


def _age(text: str, expect: bool, toks) -> int | None:
    nums = find_numbers(toks)
    norm = " ".join(t.norm for t in toks)
    for n in nums:
        # "25 years" / "age 25" / "umar 25"
        after = toks[n.to + 1].norm if n.to + 1 < len(toks) else ""
        before = {toks[i].norm for i in range(max(0, n.frm - 3), n.frm)}  # "age 25", "age to 26", "age is 26"
        if after in FIELD_WORDS["age"] or before & FIELD_WORDS["age"] or (expect and len(nums) == 1):
            v = int(n.value)
            return v if 0 <= v <= 110 else None
    if expect and nums:
        return None
    return None if not _has_any(norm, FIELD_WORDS["age"]) else None


def parse(db: Session, user, programme: str, draft: dict, text: str, expect: str | None, lang: str = "en") -> dict:
    """Apply one utterance to the draft. Returns {draft, status, next, say, readback, ...}."""
    if programme not in SCHEMA:
        raise HTTPException(422, "Unknown programme")
    lg = _lang(lang)
    d = {k: v for k, v in (draft or {}).items()}
    d.setdefault("asked", [])
    d.setdefault("skipped", [])
    text = (text or "").strip()[:600]
    norm = normalize_text(text).lower()
    toks = expand_tokens(tokenize(normalize_text(text)))
    said: list[str] = []
    stage = d.get("_stage")
    save_after = False

    if text and _has_any(norm, CANCEL) and len(toks) <= 4:
        return {"draft": d, "status": "cancelled", "say": "Cancelled. Nothing was saved.", "next": None}

    # ── confirmation stage: yes / no / corrections (+ extra intents like a follow-up) ──
    if stage in ("confirm", "duplicate") and text:
        c = parse_confirmation(text)
        wants_save = _has_any(norm, SAVE_WORDS)
        fu = find_date(text, toks, today_local()) if _has_any(norm, FOLLOW_WORDS) or "visit" in norm else None
        if fu:
            d["followup_date"] = fu["date"] if isinstance(fu.get("date"), str) else str(fu.get("date"))
            said.append("followup_date")
        if stage == "duplicate":
            if c == "yes":
                return {"draft": d, "status": "existing", "existing": d.get("duplicate"), "say": "Okay, I will open the existing record. Nothing new was registered.", "next": None}
            if c == "no":
                d["allow_duplicate"] = True
                d["_stage"] = "confirm"
                return _finish(db, user, programme, d, lg, [])
        if c == "yes" and not said:
            return {"draft": d, "status": "ready", "say": None, "next": None, "readback": readback(programme, d, lg)}
        if c == "no" and not said:
            d["_stage"] = "correct"
            return {"draft": d, "status": "asking", "next": {"field": None}, "say": "What should I change?", "readback": readback(programme, d, lg)}
        save_after = stage == "confirm" and (c == "yes" or wants_save)
        expect = None  # fall through: correction text — any field may be named
    elif text and stage == "asking" and expect and expect != "consent":
        # "Save all" / "yes" / "ok" while a question is open is never an answer (never a name): ask the question again
        c0 = parse_confirmation(text)
        optional = not dict(SCHEMA[programme]).get(expect, True)
        if c0 == "yes" or (c0 == "no" and not optional and not _has_any(norm, SKIP)):
            r = _finish(db, user, programme, d, lg, [], expect=expect, heard=False)
            if r.get("status") == "asking":
                r["say"] = "Not saved yet. I still need this. " + (r.get("say") or "")
            return r
    if stage == "correct":
        expect = None

    # ── field extraction (only what was said) ──
    ex = extract(text, toks)
    fields = {f.field: f for f in ex.fields}
    if programme in ("ANC", "NCD") and "bp" in fields:
        v = fields["bp"].value
        d["bp"] = {"systolic": v["systolic"], "diastolic": v["diastolic"]}
        said.append("bp")
    if programme == "ANC" and "gestational_age" in fields:
        d["gestational_age"] = fields["gestational_age"].value
        said.append("gestational_age")
    elif programme == "ANC" and expect == "gestational_age":
        n = find_numbers(toks)
        if len(n) == 1 and 1 <= n[0].value <= 10:
            d["gestational_age"] = {"value": int(n[0].value), "unit": "months"}
            said.append("gestational_age")
    if "weight_kg" in fields and programme in ("PNC_IMM", "ANC", "NCD"):
        d["weight_kg"] = fields["weight_kg"].value
        said.append("weight_kg")
    elif expect == "weight_kg":
        n = find_numbers(toks)
        if len(n) == 1 and 0.5 <= n[0].value <= 200:
            d["weight_kg"] = n[0].value
            said.append("weight_kg")
    if programme == "NCD" and "glucose" in fields:
        g = fields["glucose"].value
        d["glucose"] = g if isinstance(g, dict) else {"value": g}
        said.append("glucose")
    elif programme == "NCD" and expect == "glucose":
        n = find_numbers(toks)
        if len(n) == 1 and 20 <= n[0].value <= 600:
            d["glucose"] = {"value": int(n[0].value)}
            said.append("glucose")
    # age
    if programme != "FAMILY":
        a = _age(text, expect == "age", toks)
        if a is not None and not (expect == "gestational_age"):
            d["age"] = a
            said.append("age")
    # sex
    if programme in ("PNC_IMM", "NCD"):
        if _has_any(norm, FEMALE):
            d["sex"], _ = "F", said.append("sex")
        elif _has_any(norm, MALE):
            d["sex"], _ = "M", said.append("sex")
    # members / house no / consent (family)
    if programme == "FAMILY":
        n = find_numbers(toks)
        if n and (expect == "member_count" or _has_any(norm, FIELD_WORDS["member_count"])):
            v = int(n[0].value if expect == "member_count" else next((x.value for x in n if x.to + 1 < len(toks) and toks[x.to + 1].norm in FIELD_WORDS["member_count"]), n[0].value))
            if 1 <= v <= 40:
                d["member_count"] = v
                said.append("member_count")
        if expect == "house_no" and n:
            d["house_no"] = str(int(n[0].value))
            said.append("house_no")
        elif _has_any(norm, {"house number", "house no", "mane number", "makan number"}) and n:
            d["house_no"] = str(int(n[-1].value))
            said.append("house_no")
        if expect == "consent" or "consent" in norm or "agree" in norm:
            c = parse_confirmation(text)
            if expect != "consent" and c not in ("yes", "no"):
                c = "no" if re.search(r"\b(no|not|without|refused|nahi|illa)\b", norm) else "yes"
            if c in ("yes", "no"):
                d["consent"] = c == "yes"
                said.append("consent")
    # village
    villages = _villages(db, user)
    if expect == "village" or _has_any(norm, FIELD_WORDS["village"]) or not expect:
        v, cands = _match_village(text, villages)
        if v:
            d["village_id"], d["village"] = str(v.id), v.name
            said.append("village")
        elif expect == "village" and text:
            d["_village_heard"] = text[:60]
    # name (expected answer, explicit "name is", or one-shot "register X ...")
    nk = "head_name" if programme == "FAMILY" else "name"
    if expect == nk or _has_any(norm, FIELD_WORDS["name"]) or (not expect and nk not in d):
        nm = _name_from(text, expect == nk)
        if nm and len(nm) >= 2 and (not d.get("village") or latin_key(nm) != latin_key(d["village"].split()[0])):
            d[nk] = nm
            said.append(nk)
    # skip an optional question
    if expect and expect not in said and _has_any(norm, SKIP) and not dict(SCHEMA[programme]).get(expect, True):
        d["skipped"] = sorted(set(d["skipped"]) | {expect})
        said.append(f"skip:{expect}")
    if programme == "ANC":
        d["sex"] = "F"
    r = _finish(db, user, programme, d, lg, said, expect=expect, villages=villages, heard=bool(text))
    if save_after and r.get("status") == "confirm":
        # "Change age to 26 and save it": the change is applied, then read back once more before saving (clinical safety)
        r["say"] = "Changed. " + (r.get("say") or "")
    return r


def _finish(db, user, programme, d, lg, said, expect=None, villages=None, heard=True) -> dict:
    q = Q[lg]
    plaus = []
    if d.get("bp") and not (60 <= d["bp"]["systolic"] <= 260 and 30 <= d["bp"]["diastolic"] <= 160 and d["bp"]["diastolic"] < d["bp"]["systolic"]):
        plaus.append(f"BP {d['bp']['systolic']}/{d['bp']['diastolic']} is not plausible")
        d.pop("bp")
    ga = d.get("gestational_age")
    if ga and not ((ga["unit"] == "months" and 1 <= ga["value"] <= 10) or (ga["unit"] == "weeks" and 1 <= ga["value"] <= 42)):
        plaus.append("pregnancy duration is not plausible")
        d.pop("gestational_age")
    missing = [f for f, mand in SCHEMA[programme] if (f not in d and not (f == "village" and d.get("village_id"))) and (mand or f not in d["skipped"])]
    out = {"draft": d, "heard": said, "warnings": plaus}
    prefix = ""
    if heard and expect and expect not in said and not any(s.startswith("skip:") for s in said):
        prefix = q["again"] + " "
        if expect == "village" and villages is not None:
            names = ", ".join(v.name.split(" (")[0] for v in villages[:6])
            prefix += f"Your villages are: {names}. "
            out["options"] = [{"key": str(v.id), "label": v.name} for v in villages[:12]]
    if plaus:
        prefix = "; ".join(plaus) + ". " + prefix
    # duplicate check before read-back (same name in the same village)
    nk = "head_name" if programme == "FAMILY" else "name"
    if programme != "FAMILY" and not d.get("allow_duplicate") and d.get(nk) and d.get("village_id"):
        dup = db.scalar(select(Patient).where(Patient.village_id == uuid.UUID(d["village_id"]), Patient.status == "active", Patient.name_norm == _norm(d[nk])))
        if dup:
            d["_stage"] = "duplicate"
            d["duplicate"] = {"id": str(dup.id), "name": dup.name, "birth_year": dup.birth_year}
            return {**out, "status": "duplicate", "next": {"field": None}, "say": f"{dup.name} {q['dup']} {d['village'].split(' (')[0]}. {q['same']}"}
    if missing:
        f = missing[0]
        d["_stage"] = "asking"
        if f not in d["asked"]:
            d["asked"].append(f)
        out.update(status="asking", next={"field": f, "question": q[f]}, say=(prefix + q[f]).strip())
        if f == "village" and villages is not None and "options" not in out:
            out["options"] = [{"key": str(v.id), "label": v.name} for v in villages[:12]]
        return out
    d["_stage"] = "confirm"
    rb = readback(programme, d, lg)
    return {**out, "status": "confirm", "next": {"field": None}, "readback": rb, "say": (prefix + rb + " " + q["confirm"]).strip()}


def _norm(name: str) -> str:
    from ...routers.patients import norm_name

    return norm_name(name)


def readback(programme: str, d: dict, lg: str = "en") -> str:
    bits = [d.get("head_name") or d.get("name") or "?"]
    if d.get("age") is not None:
        bits.append(f"age {d['age']}")
    if d.get("sex") and programme != "ANC":
        bits.append({"F": "female", "M": "male"}.get(d["sex"], d["sex"]))
    if d.get("village"):
        bits.append("from " + d["village"].split(" (")[0])
    if d.get("gestational_age"):
        g = d["gestational_age"]
        bits.append(f"{g['value']} {g['unit']} pregnant")
    if d.get("bp"):
        bits.append(f"blood pressure {d['bp']['systolic']} over {d['bp']['diastolic']}")
    if d.get("weight_kg"):
        bits.append(f"weight {d['weight_kg']} kg")
    if d.get("glucose"):
        bits.append(f"sugar {d['glucose']['value']}")
    if d.get("house_no"):
        bits.append(f"house {d['house_no']}")
    if d.get("member_count"):
        bits.append(f"{d['member_count']} members")
    if programme == "FAMILY" and "consent" in d:
        bits.append("consent given" if d["consent"] else "consent NOT given")
    if d.get("followup_date"):
        bits.append(f"next visit {date.fromisoformat(d['followup_date']).strftime('%a %d %b')}")
    return ", ".join(bits) + "."


def commit(db: Session, user, programme: str, d: dict, key: str, request=None) -> dict:
    """Save the confirmed draft: household (+ patient + enrolment + consent) (+ first visit) (+ follow-up) in one transaction."""
    from ...routers.patients import HouseholdIn, PatientIn, create_household, create_patient
    from ...routers.visits import FieldIn, VisitIn, create_visit
    from . import service
    from .. import records as R

    missing = [f for f, mand in SCHEMA[programme] if mand and f not in d and not (f == "village" and d.get("village_id"))]
    if missing:
        raise HTTPException(422, f"Missing: {', '.join(missing)}")
    if programme == "FAMILY" and not d.get("consent"):
        raise HTTPException(422, "The family has not given consent; nothing can be saved")
    u = lambda s: uuid.uuid5(NS, f"{key}:{s}")  # noqa: E731 — replay of the same key returns the same rows
    vid = uuid.UUID(d["village_id"])
    today = today_local()
    with db.begin_nested():
        head = d.get("head_name") or d["name"]
        h = create_household(db, user, HouseholdIn(client_uuid=u("household"), village_id=vid, head_name=head, house_no=d.get("house_no")), request)
        result: dict = {"household_id": str(h.id)}
        if programme == "FAMILY":
            s = R.record_survey(db, user, h, today, True, {}, d.get("member_count"), None, "draft", "voice", u("survey"), request)
            result["survey_id"] = str(s.id)
            summary = f"Family of {head} registered"
        else:
            lmp = None
            ga = d.get("gestational_age")
            if ga:
                lmp = today - timedelta(days=round(ga["value"] * (30.4 if ga["unit"] == "months" else 7)))
            age = d.get("age")
            by = today.year - age if age is not None and age < 120 else None
            p = create_patient(db, user, PatientIn(client_uuid=u("patient"), household_id=h.id, name=d["name"], sex=d.get("sex"), birth_year=by,
                                                   relation="self", programmes=[programme], lmp_date=lmp, allow_duplicate=bool(d.get("allow_duplicate")),
                                                   consent_care_records=True), request)
            result.update(patient_id=str(p.id), lmp_estimated=lmp.isoformat() if lmp else None)
            fields = []
            if d.get("bp"):
                fields.append({"field": "bp", "value": d["bp"], "evidence_span": "voice registration", "source": "voice:registration"})
            if d.get("weight_kg"):
                fields.append({"field": "weight_kg", "value": d["weight_kg"], "evidence_span": "voice registration", "source": "voice:registration"})
            if d.get("glucose"):
                fields.append({"field": "glucose", "value": d["glucose"], "evidence_span": "voice registration", "source": "voice:registration"})
            if ga:
                fields.append({"field": "gestational_week" if ga["unit"] == "weeks" else "gestational_month", "value": ga["value"], "evidence_span": "voice registration", "source": "voice:registration"})
            if any(f["field"] in ("bp", "weight_kg", "glucose") for f in fields):
                from datetime import datetime, timezone

                v, _ = create_visit(db, user, VisitIn(client_uuid=u("visit"), patient_id=p.id, programme=programme, visited_at=datetime.now(timezone.utc),
                                                      fields=[FieldIn(**f) for f in fields], confirmed=True, provenance="voice"), request)
                result.update(visit_id=str(v.id), risk=v.risk_level, visit_status=v.status)
            if d.get("followup_date"):
                ap = R.create_followup(db, user, p, date.fromisoformat(d["followup_date"]), request=request)
                result["appointment_id"] = str(ap.id)
            summary = f"{p.name} registered in {programme}"
        db.flush()
    del service
    return {"status": "saved", "summary": summary, **result}
