"""Deterministic multi-intent planner (works with no LLM, no network). Pure function over a scoped context, so it
is unit-testable and benchmarkable without a database.

transcript → normalise (offset-preserving) → language evidence → clause split → per-clause intent + fields + people
→ merge field-only clauses into their visit clause → resolve people (scoped roster, in-command referent, short-lived
context) → typed actions with dependencies → server-decided confirmation + clarifications."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from . import lexicon as L
from .dates import find_date
from .entities import distinction, match_people, resolve
from .extract import extract
from .langid import identify
from .schemas import ROLE_INTENTS, WRITE_INTENTS
from .text import Token, expand_tokens, find_phrase, normalize_text, tokenize

VISIT_FIELDS = {"bp", "gestational_age", "weight_kg", "hb", "glucose", "symptom", "medicine", "status"}
PROG_NAMES = {"ANC": "Pregnancy (ANC)", "PNC_IMM": "Immunisation (PNC)", "NCD": "BP Screening (NCD)", "FAMILY": "Family Survey"}
MANDATORY = {"ANC": ["gestational_age", "bp"], "NCD": ["bp"], "PNC_IMM": [], "FAMILY": []}
FIELD_LABEL = {"gestational_age": "pregnancy month or weeks", "bp": "blood pressure", "weight_kg": "weight", "hb": "haemoglobin", "glucose": "blood sugar"}


@dataclass
class PlanContext:
    role: str
    roster: list[dict]
    today: date
    households: list[dict] = field(default_factory=list)
    selected_programme: str | None = None
    gps: dict | None = None
    context_patient_id: str | None = None
    context_visit: dict | None = None  # {id, patient_id, fields, programme}
    todays_visits: dict = field(default_factory=dict)  # patient_id -> {id, fields, programme}
    open_followups: dict = field(default_factory=dict)  # patient_id -> [{id, due_date, title}]
    resolutions: dict = field(default_factory=dict)


@dataclass
class Clause:
    idx: int
    start: int
    end: int
    text: str
    tokens: list[Token]
    intent: str | None = None
    fields: list[dict] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)
    date: dict | None = None
    people: dict | None = None
    pronoun: bool = False
    question: bool = False
    correction: bool = False
    vaccines: list[dict] = field(default_factory=list)


# ───────────────────────────── clause splitting ─────────────────────────────

def split_clauses(text: str) -> list[tuple[int, int]]:
    g = L.grammar()
    seps = set(g["clause_separators"])
    conns = sorted({L.phrase_norm(c) for c in g["clause_connectors"]}, key=lambda c: -len(c.split()))
    toks = tokenize(text)
    cuts = [0]
    # punctuation
    for i, ch in enumerate(text):
        if ch in seps and not (ch == "." and 0 < i < len(text) - 1 and text[i - 1].isdigit() and text[i + 1].isdigit()):
            cuts.append(i + 1)
    # connector words between tokens
    norms = [t.norm for t in toks]
    i = 0
    while i < len(toks):
        hit = None
        for c in conns:
            n = len(c.split())
            if " ".join(norms[i:i + n]) == c:
                hit = n
                break
        if hit and i > 0:
            cuts.append(toks[i].start)
            i += hit
        else:
            i += 1
    cuts = sorted(set(cuts + [len(text)]))
    spans = []
    for a, b in zip(cuts, cuts[1:]):
        seg = text[a:b]
        if re.search(r"[\wऀ-෿]", seg):
            spans.append((a, b))
    return spans


def _strip_connector(text: str, a: int, b: int) -> tuple[int, int]:
    conns = sorted({L.phrase_norm(c) for c in L.grammar()["clause_connectors"]}, key=lambda c: -len(c))
    seg = text[a:b]
    toks = tokenize(seg)
    for c in conns:
        n = len(c.split())
        if len(toks) > n and " ".join(t.norm for t in toks[:n]) == c:
            return a + toks[n].start, b
    return a, b


# ───────────────────────────── clause analysis ─────────────────────────────

def _has(tokens, key) -> tuple[int, int, str] | None:
    return find_phrase(tokens, L.intent_phrases()[key], 5)


def analyse(cl: Clause, ctx: PlanContext, prev_intent: str | None):
    g = L.grammar()
    tk = cl.tokens
    q_words = L.pset([w for w in g["question_markers"] if w != "?"])
    cl.question = "?" in cl.text or bool(find_phrase(tk, q_words, 3))
    cl.pronoun = any(t.norm in L.wset(g["pronouns"]) for t in tk)
    cl.correction = bool(find_phrase(tk, L.pset(g["correction_markers"]), 3))
    ex = extract(cl.text, tk, correction=cl.correction)
    for f in ex.fields:
        d = f.as_dict()
        d["start"] += cl.start
        d["end"] += cl.start
        (cl.vaccines if f.field == "vaccine_event" else cl.fields).append(d)
    cl.rejected = ex.rejected
    cl.date = find_date(cl.text, tk, ctx.today)
    if cl.date:
        cl.date = {**cl.date, "start": cl.date["start"] + cl.start, "end": cl.date["end"] + cl.start}
    skip = set(ex.claimed)
    for key in ("create_followup", "query_vaccinations", "due_tomorrow", "pending_reviews", "register_location", "query_nearby", "plan_visits", "record_family_survey",
                "register_patient", "create_alert", "find_beneficiary", "patient_history", "update_visit", "record_vaccination", "daily_tasks",
                "overdue_tasks", "coverage_statistics", "schemes", "create_referral", "navigate", "reschedule_followup", "complete_followup", "speak_tasks"):
        h = _has(tk, key)
        if h:
            skip.update(range(h[0], h[1] + 1))
    cl.people = {"cands": match_people(tk, ctx.roster, skip, cl.text), "tokens": tk}

    # fuzzy-only lexicon hits ("table" ≈ "tablet") never start a visit on their own
    has_fields = any(f["field"] in VISIT_FIELDS and not (f["field"] == "status" and f["value"] in ("baby", "pregnant"))
                     and (f["field"] not in ("symptom", "medicine", "status") or f["confidence"] == "high") for f in cl.fields)
    vacc_q = bool(_has(tk, "query_vaccinations")) or (bool(cl.vaccines) and cl.question) or (bool(find_phrase(tk, L.pset(g["vaccines"]["vaccine_words"]), 2)) and (cl.question or bool(find_phrase(tk, L.pset(["pending", "baaki", "baki", "due", "बाकी", "ಬಾಕಿ"]), 1))))
    order = [
        ("register_patient", lambda: _has(tk, "register_patient")),
        ("record_family_survey", lambda: _has(tk, "record_family_survey")),
        ("register_location", lambda: _has(tk, "register_location") and not _has(tk, "query_nearby")),
        # "Plan my nearby pending visits for today" → day route; must win over query_nearby ("nearby") and daily_tasks ("today")
        ("plan_visits", lambda: _has(tk, "plan_visits")),
        ("query_nearby", lambda: _has(tk, "query_nearby")),
        # "…BP 150/100, review kavali" after a visit asks the ANM to review THIS person (alert), it is not the "who needs review" list
        ("pending_reviews", lambda: _has(tk, "pending_reviews") and (cl.question or prev_intent not in ("record_visit", "correct_visit", "create_followup"))),
        ("create_alert", lambda: _has(tk, "create_alert") or _has(tk, "pending_reviews")),
        ("acknowledge_alert", lambda: _has(tk, "acknowledge_alert") and ctx.role == "anm"),
        ("reschedule_followup", lambda: _has(tk, "reschedule_followup")),
        ("query_vaccinations", lambda: vacc_q),
        ("record_vaccination", lambda: cl.vaccines and not cl.question),
        ("complete_followup", lambda: _has(tk, "complete_followup") and not has_fields),
        ("create_followup", lambda: _has(tk, "create_followup") and (cl.date is not None or not has_fields) and not (cl.question and not cl.date)),
        ("correct_visit", lambda: cl.correction and has_fields),
        ("record_visit", lambda: has_fields or (_has(tk, "update_visit") and not cl.question)),
        ("due_tomorrow", lambda: _has(tk, "due_tomorrow") and (cl.question or len(tk) <= 6 or bool(find_phrase(tk, L.pset(["due", "kaam", "work", "kelasa", "pani", "baaki"]), 1)))),
        ("overdue_tasks", lambda: _has(tk, "overdue_tasks")),
        ("speak_tasks", lambda: _has(tk, "speak_tasks")),
        ("daily_tasks", lambda: _has(tk, "daily_tasks") and (cl.question or len(tk) <= 6)),
        ("patient_history", lambda: _has(tk, "patient_history")),
        ("create_referral", lambda: _has(tk, "create_referral")),
        ("schemes", lambda: _has(tk, "schemes")),
        ("coverage_statistics", lambda: _has(tk, "coverage_statistics") and not cl.people["cands"]),
        ("find_beneficiary", lambda: _has(tk, "find_beneficiary")),
        ("navigate", lambda: _has(tk, "navigate")),
        ("search_knowledge", lambda: cl.question),
    ]
    for name, test in order:
        if test():
            cl.intent = name
            break
    forced = ctx.resolutions.get(f"forced@c{cl.idx}")
    if cl.intent is None and forced:
        cl.intent = forced  # LLM label (validated enum + verbatim evidence); all arguments still come from rules


def _merge(clauses: list[Clause], text: str = "") -> list[Clause]:
    """Field-only or name-only fragments join the neighbouring visit clause ("no bleeding, but swelling" stays one visit)."""
    out: list[Clause] = []
    pending: Clause | None = None
    for c in clauses:
        if pending is not None:
            c.fields = pending.fields + c.fields
            c.people["cands"] = pending.people["cands"] + c.people["cands"]
            c.start, c.text = pending.start, pending.text + " " + c.text
            c.pronoun = c.pronoun or pending.pronoun
            pending = None
        visitish = c.intent in ("record_visit", "correct_visit", None)
        if out and visitish and out[-1].intent in ("record_visit", "correct_visit"):
            prev = out[-1]
            same = not c.people["cands"] or not prev.people["cands"] or {x.patient["id"] for x in c.people["cands"]} & {x.patient["id"] for x in prev.people["cands"]}
            if same and (c.intent is None or c.intent == "record_visit" or (c.intent == "correct_visit")):
                prev.fields += c.fields
                prev.people["cands"] += c.people["cands"]
                prev.pronoun = prev.pronoun or c.pronoun
                prev.correction = prev.correction or c.correction
                if c.intent == "correct_visit" and prev.intent == "record_visit":
                    pass  # a correction inside the same command just updates the draft (fields merged below)
                prev.end = c.end
                continue
        if c.intent is None and out and out[-1].intent in ("record_family_survey", "register_patient") and text:
            prev = out[-1]  # "Family survey for Ramesh's house, 5 members, toilet ide" — details belong to the survey
            prev.end = c.end
            prev.text = text[prev.start:prev.end]
            prev.tokens = expand_tokens(tokenize(prev.text))
            prev.people["tokens"] = prev.tokens
            continue
        if c.intent is None:
            if c.people["cands"] and not c.fields:
                pending = c  # "Lakshmi," → belongs to the next clause
                continue
            if out and c.fields:
                out[-1].fields += c.fields
                continue
        out.append(c)
    if pending is not None:
        out.append(pending)
    return out


def _dedupe_fields(fields: list[dict]) -> list[dict]:
    """Scalar fields: last statement wins. Symptoms/medicines: last polarity wins (no positive+negative pair)."""
    scal: dict[str, dict] = {}
    lists: dict[tuple, dict] = {}
    for f in sorted(fields, key=lambda f: f["start"]):
        if f["field"] in ("symptom", "medicine", "status"):
            lists[(f["field"], f["value"])] = f
        else:
            scal[f["field"]] = f
    return sorted(list(scal.values()) + list(lists.values()), key=lambda f: f["start"])


# ───────────────────────────── plan ─────────────────────────────

def plan(transcript: str, ctx: PlanContext) -> dict:
    text = normalize_text(transcript)
    tokens = expand_tokens(tokenize(text))
    lang = identify(tokens)
    spans = [_strip_connector(text, a, b) for a, b in split_clauses(text)]
    clauses = []
    for i, (a, b) in enumerate(spans):
        seg = text[a:b]
        cl = Clause(i, a, b, seg, expand_tokens(tokenize(seg)))
        analyse(cl, ctx, clauses[-1].intent if clauses else None)
        clauses.append(cl)
    clauses = _merge(clauses, text)

    actions: list[dict] = []
    clar: list[dict] = []
    R = ctx.resolutions
    removed = set(R.get("removed", []))
    by_id = {p["id"]: p for p in ctx.roster}
    last_patient: dict | None = None
    last_pending: list[str] = []  # clarification id of an earlier unresolved person in this command
    mentioned: list[str] = []
    n = 0

    def new_id():
        nonlocal n
        n += 1
        return f"a{n}"

    def who(cl: Clause, aid: str, required: bool) -> dict | None:
        nonlocal last_patient
        key = f"patient@c{cl.idx}"
        if key in R:
            p = by_id.get(R[key])
            if p:
                last_patient = p
                return {**p, "_by": "worker_choice"}
        res = resolve(cl.people["cands"], cl.people["tokens"])
        if res["status"] == "missing" and last_pending and not last_patient and (cl.pronoun or required):
            # "Lakshmi … , Monday follow-up" — the follow-up waits on the same person question
            k0 = last_pending[-1]
            if k0 in R and R[k0] in by_id:
                last_patient = by_id[R[k0]]
                return {**last_patient, "_by": "worker_choice"}
            for c in clar:
                if c["id"] == k0:
                    c.setdefault("also_for", []).append(aid)
            pending_for[aid] = k0
            return None
        if res["status"] == "resolved":
            last_patient = res["patient"]
            mentioned.append(res["patient"]["id"])
            return {**res["patient"], "_by": res["by"]}
        if res["status"] in ("ambiguous", "unsure"):
            opts = [{"key": c.patient["id"], "label": distinction(c.patient), "keywords": [c.patient["name"], c.patient.get("village") or "", str(c.patient.get("house_no") or "")]}
                    for c in res["candidates"][:4]]
            heard = res["candidates"][0].evidence
            q = (f"I heard “{heard}”. Which person do you mean?" if res["status"] == "ambiguous" else f"I heard “{heard}”. Did you mean one of these?")
            clar.append({"id": key, "action_id": aid, "kind": "choose_patient", "question": q, "options": opts + [{"key": "none", "label": "None of these", "keywords": []}], "blocking": True})
            last_pending.append(key)
            return None
        # no name: in-command referent first (only if exactly one person named earlier), then pronoun → short-lived context
        if last_patient and (cl.pronoun or required) and len(set(mentioned)) <= 1:
            return {**last_patient, "_by": "earlier_in_command"}
        if cl.pronoun and ctx.context_patient_id and ctx.context_patient_id in by_id:
            last_patient = by_id[ctx.context_patient_id]
            return {**last_patient, "_by": "conversation_context"}
        if required:
            clar.append({"id": key, "action_id": aid, "kind": "choose_patient", "question": "Which person is this for? Say the name.", "options": [], "blocking": True})
        return None

    def ev(*items):
        return [{"text": i["evidence_span"], "start": i["start"], "end": i["end"]} for i in items if i]

    def pref(p):
        return {"patient_id": p["id"], "patient_name": p["name"], "resolved_by": p.get("_by")} if p else {"patient_id": None, "patient_name": None}

    visit_action_for: dict[str, str] = {}
    pending_for: dict[str, str] = {}

    for cl in clauses:
        it = cl.intent
        if it is None:
            continue
        aid = new_id()
        base = {"id": aid, "evidence": [], "depends_on": [], "warnings": [], "errors": [], "status": "proposed"}
        if it in ("record_visit", "correct_visit"):
            fields = _dedupe_fields([f for f in cl.fields if f["field"] in VISIT_FIELDS])
            ov = R.get(f"fields@{aid}")
            if ov:
                fields = _dedupe_fields(fields + ov)
            if it == "correct_visit" and not cl.people["cands"] and ctx.context_visit and ctx.context_visit["patient_id"] in by_id and not last_patient:
                # "Actually, change the BP to 130/90" → the record just saved in this conversation
                p = {**by_id[ctx.context_visit["patient_id"]], "_by": "last_record"}
                last_patient = p
            else:
                p = who(cl, aid, True)
            a = {**base, **pref(p), "intent": it, "fields": fields, "evidence": ev(*fields)}
            if it == "correct_visit":
                target = None
                if ctx.context_visit and (not p or ctx.context_visit["patient_id"] == p["id"]):
                    target = ctx.context_visit
                elif p and p["id"] in ctx.todays_visits:
                    target = ctx.todays_visits[p["id"]]
                if not target:
                    # nothing saved to correct → it becomes a normal visit record with the corrected values
                    a["intent"] = it = "record_visit"
                else:
                    old = {f["field"]: f for f in target.get("fields", [])}
                    a["visit_id"] = target["id"]
                    a["changes"] = [{"field": f["field"], "old": old.get(f["field"], {}).get("value"), "new": f["value"]} for f in fields
                                    if f["field"] not in ("symptom", "medicine", "status")] + \
                                   [{"field": f"{f['field']}:{f['value']}", "old": None, "new": "no" if f["negated"] else "yes"} for f in fields if f["field"] in ("symptom", "medicine", "status")]
                    a["summary"] = f"Correct the saved visit of {a['patient_name'] or 'this person'}: " + "; ".join(_fmt_change(c) for c in a["changes"])
            if it == "record_visit":
                prog = None
                if p:
                    progs = [x for x in (p.get("programmes") or []) if x != "FAMILY"]
                    chosen = R.get(f"programme@{aid}")
                    hint = "ANC" if any(f["field"] == "gestational_age" or (f["field"] == "status" and f["value"] == "pregnant") for f in fields) else \
                        "NCD" if any(f["field"] == "glucose" for f in fields) else None
                    if chosen:
                        prog = chosen
                    elif ctx.selected_programme and ctx.selected_programme != "FAMILY":
                        if ctx.selected_programme in progs:
                            prog = ctx.selected_programme
                            if hint and hint != prog:
                                clar.append({"id": f"programme@{aid}", "action_id": aid, "kind": "programme_switch",
                                             "question": f"You are in {PROG_NAMES[prog]}, but what you said sounds like {PROG_NAMES[hint]}. Which programme?",
                                             "options": [{"key": prog, "label": PROG_NAMES[prog], "keywords": [prog]}, {"key": hint, "label": PROG_NAMES[hint], "keywords": [hint]}], "blocking": True})
                        else:
                            clar.append({"id": f"programme@{aid}", "action_id": aid, "kind": "programme_switch",
                                         "question": f"{p['name']} is not enrolled in {PROG_NAMES[ctx.selected_programme]}. Record under which programme?",
                                         "options": [{"key": x, "label": PROG_NAMES[x], "keywords": [x]} for x in progs], "blocking": True})
                    elif len(progs) == 1:
                        prog = progs[0]
                    elif hint and hint in progs:
                        prog = hint
                        a["warnings"].append(f"Programme chosen from what you said ({PROG_NAMES[hint]}). Change it if wrong.")
                    elif progs:
                        clar.append({"id": f"programme@{aid}", "action_id": aid, "kind": "choose_programme",
                                     "question": f"{p['name']} is in several programmes. Which one is this visit for?",
                                     "options": [{"key": x, "label": PROG_NAMES[x], "keywords": [x]} for x in progs], "blocking": True})
                    else:
                        a["errors"].append(f"{p['name']} is not enrolled in any visit programme. Enrol them first.")
                a["programme"] = prog
                a.setdefault("mode", "create")
                tv = ctx.todays_visits.get(p["id"]) if p else None
                if tv and tv.get("programme") == prog:
                    a["mode"], a["target_visit_id"] = "update", tv["id"]
                # mandatory fields + derivation
                have = {f["field"] for f in fields if not f.get("negated")}
                if tv and a["mode"] == "update":
                    have |= {f["field"] for f in tv.get("fields", [])}
                derived = []
                if prog == "ANC" and "gestational_age" not in have and p and p.get("lmp_date"):
                    days = (ctx.today - date.fromisoformat(p["lmp_date"])).days
                    if 0 < days < 300:
                        derived.append({"field": "gestational_age", "value": {"value": days // 7, "unit": "weeks"}, "source": "derived_from_lmp", "lmp_date": p["lmp_date"]})
                        have.add("gestational_age")
                a["derived"] = derived
                a["missing"] = [m for m in MANDATORY.get(prog or "", []) if m not in have]
                if a["missing"]:
                    clar.append({"id": f"fields@{aid}", "action_id": aid, "kind": "missing_field", "field": a["missing"][0],
                                 "question": "Missing: " + ", ".join(FIELD_LABEL.get(m, m) for m in a["missing"]) + ". Say it now, or confirm to save as INCOMPLETE.",
                                 "options": [], "blocking": False})
                if not fields and a["mode"] == "create":
                    a["warnings"].append("No measurements heard yet.")
                verb = "Update today's" if a["mode"] == "update" else "Record a new"
                a["summary"] = f"{verb} {PROG_NAMES[prog] + ' ' if prog else ''}visit for {a['patient_name'] or '?'}: " + (", ".join(_fmt_field(f) for f in fields) or "no measurements")
            for r in cl.rejected:
                a["warnings"].append(f"Not used: “{r['evidence_span']}” ({r['reason'].replace('_', ' ')}).")
            if p:
                visit_action_for[p["id"]] = aid
        elif it in ("create_followup", "reschedule_followup", "complete_followup"):
            p = who(cl, aid, True)
            a = {**base, **pref(p), "intent": it}
            d = R.get(f"date@{aid}") or (cl.date and cl.date["date"])
            if cl.date:
                a["evidence"] = ev(cl.date)
            if it in ("create_followup", "reschedule_followup") and not d:
                clar.append({"id": f"date@{aid}", "action_id": aid, "kind": "missing_date", "question": "On which date?", "options": [], "blocking": True})
            if it == "create_followup":
                a.update(due_date=d, title="Follow-up visit", kind="follow_up")
                if p and p["id"] in visit_action_for:
                    a["depends_on"] = [visit_action_for[p["id"]]]
                a["summary"] = f"Schedule a follow-up for {a['patient_name'] or '?'} on {_fmt_date(d)}"
            else:
                ups = ctx.open_followups.get(p["id"], []) if p else []
                chosen = R.get(f"followup@{aid}")
                if chosen:
                    ups = [u for u in ups if u["id"] == chosen]
                if p and len(ups) > 1:
                    clar.append({"id": f"followup@{aid}", "action_id": aid, "kind": "choose_followup", "question": "Which follow-up?",
                                 "options": [{"key": u["id"], "label": f"{u['title']} · {u['due_date']}", "keywords": [u["due_date"]]} for u in ups], "blocking": True})
                elif p and not ups:
                    a["errors"].append(f"No open follow-up found for {p['name']}.")
                if len(ups) == 1:
                    a["appointment_id"] = ups[0]["id"]
                if it == "reschedule_followup":
                    a["new_date"] = d
                    a["summary"] = f"Move {a['patient_name'] or '?'}'s follow-up to {_fmt_date(d)}"
                else:
                    a["summary"] = f"Mark {a['patient_name'] or '?'}'s follow-up as done"
        elif it == "record_vaccination":
            p = who(cl, aid, True)
            v = cl.vaccines[0]
            a = {**base, **pref(p), "intent": it, "vaccine": v["value"]["vaccine"], "vaccine_label": v["value"]["label"], "dose": v["value"]["dose"],
                 "evidence": ev(v), "on_date": (cl.date or {}).get("date") or ctx.today.isoformat()}
            given = bool(_has(cl.tokens, "record_vaccination"))
            st = R.get(f"vstatus@{aid}") or ("administered" if given else None)
            if not st:
                clar.append({"id": f"vstatus@{aid}", "action_id": aid, "kind": "vaccine_status", "question": f"Was {v['value']['label']} given today, missed, or refused?",
                             "options": [{"key": "administered", "label": "Given", "keywords": ["given", "diya", "haan", "kottide"]},
                                         {"key": "missed", "label": "Missed", "keywords": ["missed", "chhoot"]},
                                         {"key": "declined", "label": "Refused", "keywords": ["refused", "mana", "beda"]}], "blocking": True})
            a["vaccination_status"] = st
            if len(cl.vaccines) > 1:
                a["warnings"].append("Several vaccines heard; recording the first. Say the others separately.")
            a["summary"] = f"Record {v['value']['label']}{' dose ' + str(v['value']['dose']) if v['value']['dose'] else ''} as {st or '?'} for {a['patient_name'] or '?'} on {_fmt_date(a['on_date'])}"
        elif it == "register_location":
            p = who(cl, aid, True)
            a = {**base, **pref(p), "intent": it, "household_id": p.get("household_id") if p else None}
            gps = R.get(f"gps@{aid}") or ctx.gps
            if not gps:
                clar.append({"id": f"gps@{aid}", "action_id": aid, "kind": "need_location", "question": "Allow location on the phone (or pick the house on the map), then try again.", "options": [], "blocking": True})
            else:
                a.update(lat=gps["lat"], lng=gps["lng"], accuracy_m=gps.get("accuracy_m"))
            consent = R.get(f"consent@{aid}")
            if consent is None:
                clar.append({"id": f"consent@{aid}", "action_id": aid, "kind": "location_consent", "question": "Is this phone inside the household's house now, and did the family agree to save the house location?",
                             "options": [{"key": "yes", "label": "Yes, family agreed", "keywords": ["yes", "haan", "houdu"]}, {"key": "no", "label": "No", "keywords": ["no", "illa", "nahi"]}], "blocking": True})
            elif consent == "no":
                a["errors"].append("Location not saved: the family did not agree or the phone is not at the house.")
            a["consent"] = consent == "yes"
            a["summary"] = f"Save the house location of {a['patient_name'] or '?'}" + (f" (±{round(gps.get('accuracy_m') or 0)} m)" if gps else "")
        elif it == "create_alert":
            p = who(cl, aid, True)
            a = {**base, **pref(p), "intent": it, "note": cl.text.strip()[:300], "summary": f"Ask the ANM to review {pref(p)['patient_name'] or '?'}"}
            if p and p["id"] in visit_action_for:
                a["depends_on"] = [visit_action_for[p["id"]]]
        elif it == "create_referral":
            p = who(cl, aid, True)
            a = {**base, **pref(p), "intent": it, "summary": f"Create a referral for {pref(p)['patient_name'] or '?'}"}
            if p and p["id"] in visit_action_for:
                a["depends_on"] = [visit_action_for[p["id"]]]
        elif it == "acknowledge_alert":
            p = who(cl, aid, False)
            a = {**base, **pref(p), "intent": it, "summary": f"Acknowledge open alerts{' for ' + p['name'] if p else ''}"}
        elif it == "register_patient":
            a = _plan_register(cl, ctx, aid, base, clar, R)
        elif it == "record_family_survey":
            a = _plan_survey(cl, ctx, aid, base, clar, R)
        else:
            needs_p = it in ("patient_history", "schemes")
            p = who(cl, aid, needs_p) if (needs_p or cl.people["cands"] or cl.pronoun) else None
            a = {**base, **pref(p), "intent": it}
            if it == "find_beneficiary":
                h = _has(cl.tokens, "find_beneficiary")
                rest = [t.raw for t in cl.tokens if not h or not (h[0] <= t.index <= h[1])]
                a["query"] = p["name"] if p else " ".join(rest)[:60]
                if not p and cl.people["cands"]:
                    a["query"] = cl.people["cands"][0].evidence
            elif it == "query_nearby":
                km = None
                for f in cl.tokens:
                    if f.norm in ("km", "kilometre", "kilometer", "kilometers"):
                        from .extract import token_number

                        km = token_number(cl.tokens[f.index - 1].norm) if f.index else None
                a["radius_km"] = min(float(km), 10.0) if km else 1.0
                if p and p.get("has_location"):
                    a["center"] = {"type": "household", "household_id": p.get("household_id"), "label": f"{p['name']}'s house"}
                elif p:
                    a["errors"].append(f"{p['name']}'s house location is not saved yet. Say 'save house location' at the house first.")
                elif ctx.gps:
                    a["center"] = {"type": "worker_gps", "lat": ctx.gps["lat"], "lng": ctx.gps["lng"], "label": "your current location"}
                else:
                    clar.append({"id": f"gps@{aid}", "action_id": aid, "kind": "need_location", "question": "Near which house? Say the person's name, or allow location.", "options": [], "blocking": True})
                a["query"] = "pending"
            elif it == "search_knowledge":
                a["query"] = cl.text.strip()
            elif it == "navigate":
                tgt = None
                for key, words in L.grammar()["navigate_targets"].items():
                    if find_phrase(cl.tokens, L.pset(words), 3):
                        tgt = key
                        break
                a["target"] = tgt
                if not tgt:
                    a["errors"].append("I did not catch which screen to open.")
            elif it == "due_tomorrow":
                from datetime import timedelta

                a["on_date"] = (ctx.today + timedelta(days=1)).isoformat()
            a["summary"] = _read_summary(a)
        a.setdefault("summary", "")
        a["write"] = a["intent"] in WRITE_INTENTS
        a["requires_confirmation"] = a["write"]
        if a["write"] and a["intent"] not in ROLE_INTENTS.get(ctx.role, set()):
            a["errors"].append(f"A {ctx.role.upper()} account cannot do this ({a['intent'].replace('_', ' ')}).")
        if aid in removed:
            a["status"] = "skipped"
        actions.append(a)

    if not actions:
        clar.append({"id": "unsupported", "action_id": None, "kind": "unsupported", "blocking": True,
                     "question": "I could not match that to an action. You can say: record a visit with BP, schedule a follow-up, who needs review, what is due tomorrow, pending vaccines, or ask a health question.",
                     "options": []})
    open_ids = {c["action_id"] for c in clar if c["blocking"]} | {x for c in clar if c["blocking"] for x in c.get("also_for", [])}
    for a in actions:
        if a["status"] != "skipped":
            a["status"] = "needs_clarification" if a["id"] in open_ids else ("failed" if a["errors"] else "validated")
    masked = _mask(text, clauses)
    return {"language": lang, "actions": actions, "clarifications": clar, "masked": masked,
            "clauses": [{"text": c.text, "intent": c.intent, "start": c.start, "end": c.end} for c in clauses], "normalised": text}


def _plan_register(cl, ctx, aid, base, clar, R):
    h = _has(cl.tokens, "register_patient")
    stop = L.stopwords() | L.wset(["new", "pregnant", "woman", "lady", "patient", "beneficiary", "name", "named", "called", "hesaru", "naam", "in", "village", "house", "family", "of", "garbhini", "hosa", "naya", "nayi", "please"])
    fx = extract(cl.text, cl.tokens)
    claimed = set(fx.claimed) | (set(range(h[0], h[1] + 1)) if h else set())
    hh = _match_household(cl.tokens, ctx.households)
    words = [t for t in cl.tokens if t.index not in claimed and t.norm not in stop and not t.norm.isdigit() and t.raw[:1].isupper() and t.raw.isascii()]
    if hh:
        words = [t for t in words if t.norm not in {w.lower() for w in hh["head_name"].split()} and t.norm not in {w.lower() for w in (hh.get("village") or "").split()}]
    name = R.get(f"name@{aid}") or (" ".join(t.raw for t in words[:2]) if words else None)
    prog = R.get(f"programme@{aid}") or ("ANC" if any(f.field == "gestational_age" or (f.field == "status" and f.value == "pregnant") for f in fx.fields) else ctx.selected_programme)
    ga = next((f.value for f in fx.fields if f.field == "gestational_age"), None)
    a = {**base, "intent": "register_patient", "name": name, "programme": prog if prog in PROG_NAMES and prog != "FAMILY" else None, "gestational_age": ga}
    hid = R.get(f"household@{aid}") or (hh and hh["id"])
    a["household_id"] = hid
    hrow = next((x for x in ctx.households if x["id"] == hid), None)
    a["household_label"] = f"{hrow['head_name']} · {hrow.get('village', '')}" if hrow else None
    if not name:
        clar.append({"id": f"name@{aid}", "action_id": aid, "kind": "missing_field", "field": "name", "question": "What is the person's name? (Type it if the spelling matters.)", "options": [], "blocking": True})
    if not hid:
        clar.append({"id": f"household@{aid}", "action_id": aid, "kind": "choose_household", "question": "Which household? Say the head of family or house number.",
                     "options": [{"key": x["id"], "label": f"{x['head_name']} · {x.get('village', '')}" + (f" · house {x['house_no']}" if x.get("house_no") else ""),
                                  "keywords": [x["head_name"], str(x.get("house_no") or "")]} for x in ctx.households[:6]], "blocking": True})
    if not a["programme"]:
        clar.append({"id": f"programme@{aid}", "action_id": aid, "kind": "choose_programme", "question": "Register in which programme?",
                     "options": [{"key": k, "label": v, "keywords": [k]} for k, v in PROG_NAMES.items() if k != "FAMILY"], "blocking": True})
    consent = R.get(f"consent@{aid}")
    if consent is None:
        clar.append({"id": f"consent@{aid}", "action_id": aid, "kind": "location_consent", "question": "Did the person agree to have their health record kept?",
                     "options": [{"key": "yes", "label": "Yes, consent given", "keywords": ["yes", "haan", "houdu"]}, {"key": "no", "label": "No", "keywords": ["no", "illa"]}], "blocking": True})
    elif consent == "no":
        a["errors"].append("Not registered: consent is required.")
    a["consent"] = consent == "yes"
    a["summary"] = f"Register {name or '?'} in {PROG_NAMES.get(a['programme'] or '', '?')}" + (f" · household {a['household_label']}" if a["household_label"] else "") + \
        (f" · {ga['value']} {ga['unit']}" if ga else "")
    return a


def _match_household(tokens, households):
    norms = {t.norm for t in tokens}
    from .entities import latin_key

    keys = {latin_key(t.norm) for t in tokens}
    hits = []
    for h in households:
        if h.get("house_no") and str(h["house_no"]).lower() in norms:
            hits.append(h)
            continue
        first = latin_key(h["head_name"].split()[0])
        if first in keys:
            hits.append(h)
    return hits[0] if len(hits) == 1 else None


def _plan_survey(cl, ctx, aid, base, clar, R):
    g = L.grammar()
    hh = _match_household(cl.tokens, ctx.households)
    hid = R.get(f"household@{aid}") or (hh and hh["id"])
    if not hid and ctx.context_patient_id:
        p = next((x for x in ctx.roster if x["id"] == ctx.context_patient_id), None)
        if p and cl.pronoun:
            hid = p.get("household_id")
    a = {**base, "intent": "record_family_survey", "household_id": hid}
    hrow = next((x for x in ctx.households if x["id"] == hid), None)
    a["household_label"] = f"{hrow['head_name']} · {hrow.get('village', '')}" if hrow else None
    # member count: "<n> members/log/jana"
    from .extract import token_number

    mw = L.wset(g["member_words"])
    for t in cl.tokens:
        if t.norm in mw and t.index > 0:
            v = token_number(cl.tokens[t.index - 1].norm)
            if v and 1 <= v <= 30:
                a["member_count"] = int(v)
                a["evidence"].append({"text": cl.text[cl.tokens[t.index - 1].start:t.end], "start": cl.start + cl.tokens[t.index - 1].start, "end": cl.start + t.end})
    # indicators: yes/no only when said; unknown stays absent
    after, before = L.negators()
    ind = {}
    for item in g["family_indicators"]["items"]:
        hit = find_phrase(cl.tokens, L.pset(item["aliases"]), 3)
        if not hit:
            continue
        nxt = " ".join(t.norm for t in cl.tokens[hit[1] + 1:hit[1] + 3])
        prv = cl.tokens[hit[0] - 1].norm if hit[0] else ""
        neg = any(nxt == x or nxt.startswith(x + " ") for x in after) or prv in before
        ind[item["key"]] = not neg
    a["indicators"] = R.get(f"indicators@{aid}") or ind
    if not hid:
        clar.append({"id": f"household@{aid}", "action_id": aid, "kind": "choose_household", "question": "Which household is this survey for?",
                     "options": [{"key": x["id"], "label": f"{x['head_name']} · {x.get('village', '')}", "keywords": [x["head_name"], str(x.get("house_no") or "")]} for x in ctx.households[:6]], "blocking": True})
    consent = R.get(f"consent@{aid}")
    if consent is None:
        clar.append({"id": f"consent@{aid}", "action_id": aid, "kind": "location_consent", "question": "Did the family agree to the survey?",
                     "options": [{"key": "yes", "label": "Yes", "keywords": ["yes", "haan", "houdu"]}, {"key": "no", "label": "No", "keywords": ["no", "illa"]}], "blocking": True})
    elif consent == "no":
        a["errors"].append("Survey not saved without the family's consent.")
    a["consent"] = consent == "yes"
    labels = {i["key"]: i["label"] for i in g["family_indicators"]["items"]}
    a["summary"] = f"Family survey for {a['household_label'] or '?'}" + (f": {a.get('member_count')} members" if a.get("member_count") else "") + \
        ("; " + ", ".join(f"{labels[k]}: {'yes' if v else 'no'}" for k, v in a["indicators"].items()) if a["indicators"] else "")
    return a


def _fmt_date(d) -> str:
    if not d:
        return "?"
    dd = date.fromisoformat(str(d))
    return dd.strftime("%a %d %b %Y")


def _fmt_field(f: dict) -> str:
    v = f["value"]
    if f["field"] == "bp":
        return f"BP {v['systolic']}/{v['diastolic']}"
    if f["field"] == "gestational_age":
        return f"{v['value']} {v['unit']} pregnant"
    if f["field"] == "glucose":
        return f"sugar {v['value']} mg/dL" + (f" ({v['timing']})" if v.get("timing") else "")
    if f["field"] == "weight_kg":
        return f"weight {v} kg"
    if f["field"] == "hb":
        return f"Hb {v} g/dL"
    return ("no " if f.get("negated") else "") + str(v).replace("_", " ")


def _fmt_change(c: dict) -> str:
    def s(v):
        if isinstance(v, dict) and "systolic" in v:
            return f"{v['systolic']}/{v['diastolic']}"
        if isinstance(v, dict) and "value" in v:
            return f"{v['value']} {v.get('unit', '')}".strip()
        return "—" if v is None else str(v)
    return f"{c['field'].replace('_', ' ')} {s(c['old'])} → {s(c['new'])}"


def _read_summary(a: dict) -> str:
    who = a.get("patient_name")
    return {
        "query_vaccinations": "List pending vaccinations" + (f" for {who}" if who else " (all children in your area)"),
        "due_tomorrow": f"List what is due tomorrow ({_fmt_date(a.get('on_date'))})",
        "daily_tasks": "List today's visits", "speak_tasks": "Read out today's visits", "overdue_tasks": "List overdue follow-ups",
        "pending_reviews": "List visits waiting for ANM review", "find_beneficiary": f"Find “{a.get('query') or ''}”",
        "patient_history": f"Show {who or '?'}'s history", "query_nearby": f"Pending visits within {a.get('radius_km') or 1} km of {(a.get('center') or {}).get('label', '?')}",
        "coverage_statistics": "Show programme coverage", "schemes": f"Check government schemes for {who or '?'}", "search_knowledge": "Look up the health guideline",
        "navigate": f"Open {(a.get('target') or '?').replace('programme:', '')}",
    }.get(a["intent"], a["intent"])


def _mask(text: str, clauses: list[Clause]) -> str:
    spans = []
    for c in clauses:
        for cand in c.people["cands"]:
            t = c.people["tokens"]
            a, b = cand.span
            spans.append((c.start + t[a].start, c.start + t[b].end))
    merged: list[list[int]] = []  # overlapping candidates ("Lakshmi" inside "Lakshmi Gowda") must be masked once
    for s, e in sorted(set(spans)):
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    out = text
    for s, e in reversed(merged):
        out = out[:s] + "[P]" + out[e:]
    return re.sub(r"\d{6,}", "[number]", out)


def parse_choice(text: str, options: list[dict]) -> str | None:
    """Closed-grammar choice for a clarification: ordinal, option keyword, yes/no for two-way questions."""
    from .entities import latin_key

    toks = expand_tokens(tokenize(normalize_text(text)))
    if not toks:
        return None
    cg = L.confirm_grammar()
    keys = {latin_key(t.norm) for t in toks} | {t.norm for t in toks}
    best = None
    for o in options:
        for kw in o.get("keywords") or []:
            if not kw:
                continue
            k = latin_key(kw.split()[0]) if not kw.isdigit() else kw
            if k and (k in keys or kw.lower() in keys):
                if best and best != o["key"]:
                    best = "__ambiguous__"
                else:
                    best = o["key"]
    if best and best != "__ambiguous__":
        return best
    for i, key in enumerate(("first", "second", "third")):
        if i < len(options) and find_phrase(toks, cg[key], 2):
            return options[i]["key"]
    yes, no = bool(find_phrase(toks, cg["yes"], 3)), bool(find_phrase(toks, cg["no"], 3))
    keys_ = [o["key"] for o in options]
    if yes and not no and "yes" in keys_:
        return "yes"
    if no and not yes and "no" in keys_:
        return "no"
    if find_phrase(toks, cg["none"], 3) and "none" in keys_:
        return "none"
    return None


CONFIRM_WORDS = {
    "yes", "yeah", "yep", "ok", "okay", "save", "saved", "confirm", "confirmed", "proceed", "ahead", "correct", "right", "done", "sure",
    "haan", "ha", "haa", "han", "ji", "theek", "thik", "sahi", "karo", "kar", "do", "sev", "हाँ", "हां", "सेव", "ठीक", "करो", "पक्का",
    "houdu", "haudu", "sari", "aaytu", "ulisi", "maadi", "madi", "ಹೌದು", "ಸರಿ", "ಉಳಿಸಿ", "ಮಾಡಿ", "ಆಯ್ತು",
    "aamaam", "seri", "சரி", "ஆமாம்", "avunu", "sare", "అవును", "సరే", "ho", "हो",
}
CANCEL_WORDS = {"no", "nope", "cancel", "stop", "dont", "don't", "nahi", "nahin", "mat", "radd", "band", "beda", "illa", "bedagilla",
                "ನಿಲ್ಲಿಸಿ", "ಬೇಡ", "ಇಲ್ಲ", "ರದ್ದು", "नहीं", "रद्द", "मत", "வேண்டாம்", "இல்லை", "వద్దు", "లేదు"}
CONFIRM_FILLER = {"all", "it", "please", "the", "record", "records", "this", "that", "now", "go", "everything", "hai", "hain",
                  "na", "kar", "do", "it's", "its", "fine", "good", "pls", "sab", "sabko", "ella", "ellaa", "ಎಲ್ಲ", "सब", "है", "please."}


def parse_confirmation(text: str) -> str:
    """yes | no | correct | unknown. Closed grammar, separate from dictation."""
    t = normalize_text(text.strip())
    if t in ("__yes__",):
        return "yes"
    # Whole-utterance confirmation / cancel phrases first ("Save all", "Okay, save it", "ಉಳಿಸಿ", "cancel"),
    # so a command word is never read as a name or a correction.
    words = [w for w in re.split(r"[\s,.!?।]+", text.strip().lower()) if w]
    if words:
        cg0 = L.confirm_grammar()
        yes_like = CONFIRM_WORDS | {w for w in cg0["yes"] if " " not in w}
        no_like = CANCEL_WORDS | {w for w in cg0["no"] if " " not in w}
        if all(w in yes_like or w in no_like or w in CONFIRM_FILLER for w in words):
            if any(w in no_like for w in words):
                return "no"  # "don't save", "no, cancel it": any refusal wins; "no" never saves
            if any(w in yes_like for w in words):
                return "yes"
    toks = expand_tokens(tokenize(t))
    if not toks:
        return "unknown"
    cg = L.confirm_grammar()
    lead_yes = any(" ".join(x.norm for x in toks[:n]) in cg["yes"] for n in (1, 2, 3))
    lead_no = any(" ".join(x.norm for x in toks[:n]) in cg["no"] for n in (1, 2, 3))
    ex = extract(t, toks)
    if lead_no and not lead_yes:
        return "correct" if ex.fields else "no"
    if lead_yes and not lead_no:
        rest = [x for x in toks if x.norm not in cg["yes"]]
        if ex.fields:
            return "correct"
        return "yes" if len(rest) <= 2 else "unknown"
    if ex.fields:
        return "correct"
    return "unknown"
