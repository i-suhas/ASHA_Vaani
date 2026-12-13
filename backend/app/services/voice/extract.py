"""Deterministic, evidence-bound field extraction (Python port of src/services/extractionEngine.ts + numberNormaliser.ts,
extended with glucose, vaccines + doses, correction priority and Tamil terms).

Every field carries: value, unit, evidence_span (verbatim substring of the transcript), start/end character offsets,
provenance ('rules'), a confidence *category* derived from explicit evidence (never a made-up percentage) and,
for symptoms, negation."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import lexicon as L
from .text import Token, expand_tokens, match_confidence, tokenize

ORDINALS = {"pehla": 1, "doosra": 2, "teesra": 3, "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5}
PLAUSIBLE = {"bp_systolic": (60, 260), "bp_diastolic": (30, 160), "gestational_month": (1, 10), "gestational_week": (1, 42),
             "weight_kg": (0.5, 200), "hb": (3, 20), "glucose_mg_dl": (20, 600)}


@dataclass
class Num:
    value: float
    frm: int
    to: int


@dataclass
class Field:
    field: str
    value: object
    evidence_span: str
    start: int
    end: int
    unit: str | None = None
    negated: bool = False
    confidence: str = "high"  # high | medium | low (evidence-based category)
    provenance: str = "rules"
    detail: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        d = {"field": self.field, "value": self.value, "evidence_span": self.evidence_span, "start": self.start, "end": self.end,
             "unit": self.unit, "negated": self.negated, "confidence": self.confidence, "provenance": self.provenance}
        if self.detail:
            d["detail"] = self.detail
        return d


@dataclass
class Extraction:
    fields: list[Field]
    rejected: list[dict]
    claimed: set[int]
    numbers: list[Num]


def token_number(norm: str) -> float | None:
    if re.fullmatch(r"\d+(\.\d+)?", norm):
        return float(norm)
    m = re.fullmatch(r"(\d+)(st|nd|rd|th)", norm)
    if m:
        return float(m.group(1))
    if norm in ORDINALS:
        return float(ORDINALS[norm])
    v = L.number_words().get(norm)
    return None if v is None else float(v)


def find_numbers(tokens: list[Token], skip: set[int] | None = None) -> list[Num]:
    skip = skip or set()
    words, amb, units = L.number_words(), L.ambiguous_numbers(), L.units()
    unit_words = set().union(*[units[k] for k in ("month", "week", "kg", "bp", "hb", "bp_separators")])
    raw = [None if t.index in skip else token_number(t.norm) for t in tokens]

    def hard(i):
        return 0 <= i < len(tokens) and raw[i] is not None and tokens[i].norm not in amb

    def unit(i):
        return 0 <= i < len(tokens) and tokens[i].norm in unit_words

    res = []
    for i, v in enumerate(raw):
        if v is None or tokens[i].norm not in amb:
            res.append(v)
            continue
        ok = hard(i - 1) or hard(i + 1) or unit(i + 1) or unit(i - 1) or (i + 1 < len(tokens) and words.get(tokens[i + 1].norm) == 100)
        res.append(v if ok else None)

    spans: list[Num] = []
    cur, frm, to, pend = None, -1, -1, False
    decimal = units.get("decimal", set())

    def flush():
        nonlocal cur, pend
        if cur is not None:
            spans.append(Num(round(cur * 100) / 100, frm, to))
        cur, pend = None, False

    for i, t in enumerate(tokens):
        v = res[i]
        if v is None:
            nxt = res[i + 1] if i + 1 < len(tokens) else None
            if cur is not None and t.norm in ("and", "aur") and cur >= 100 and cur % 100 == 0 and nxt is not None and nxt < 100:
                continue
            if cur is not None and t.norm in decimal and float(cur).is_integer() and nxt is not None and nxt < 10:
                pend = True
                continue
            flush()
            continue
        if cur is None:
            cur, frm, to = v, i, i
            continue
        if pend:
            cur = float(f"{int(cur)}.{int(v)}")
            pend, to = False, i
            continue
        dig = t.norm[0].isdigit()
        pdig = tokens[to].norm[0].isdigit()
        if v == 100 and not dig and (cur < 10 or cur in (1.5, 2.5)):
            cur *= 100
        elif cur >= 100 and cur % 100 == 0 and v < 100 and not (dig and pdig):
            cur += v
        elif cur >= 100 and cur % 10 == 0 and cur % 100 != 0 and v < 10 and not dig:
            cur += v
        elif 1 <= cur < 10 and float(cur).is_integer() and 10 <= v < 100 and v % 10 == 0 and not dig and not pdig:
            cur = cur * 100 + v
        elif 20 <= cur < 100 and cur % 10 == 0 and v < 10 and not dig and not pdig:
            cur += v
        else:
            flush()
            cur, frm = v, i
        to = i
    flush()
    return spans


def _span(text: str, tokens: list[Token], a: int, b: int) -> tuple[str, int, int]:
    s, e = tokens[a].start, tokens[b].end
    return text[s:e], s, e


def _num(v: float):
    return int(v) if float(v).is_integer() else v


def match_lexicon(text: str, tokens: list[Token], claimed: set[int]) -> list[Field]:
    refs = L.lexicon_terms()
    max_n = min(6, max(r[2] for r in refs))
    cands = []
    for n in range(max_n, 0, -1):
        for i in range(len(tokens) - n + 1):
            win = tokens[i:i + n]
            if any(re.fullmatch(r"[\d/.]+", t.norm) for t in win) or any(t.index in claimed for t in win):
                continue
            phrase = " ".join(t.norm for t in win)
            best = None
            for e, term, k in refs:
                if k != n:
                    continue
                c = 0.98 if phrase == term else match_confidence(phrase, term)
                if c > 0 and (not best or c > best[1]):
                    best = (e, c)
            if best and best[1] >= (0.5 if best[0].get("danger") else 0.6):
                cands.append((best[0], i, i + n - 1, best[1]))
    cands.sort(key=lambda c: -(c[3] + 0.15 * (c[2] - c[1])))
    taken: set[int] = set()
    chosen = []
    for e, a, b, c in cands:
        if any(k in taken for k in range(a, b + 1)):
            continue
        taken.update(range(a, b + 1))
        chosen.append([e, a, b, c, False])
    after, before = L.negators()
    out = []
    for item in sorted(chosen, key=lambda x: x[1]):
        e, a, b, c, neg = item
        if e["category"] == "symptom":
            nxt = [" ".join(t.norm for t in tokens[b + 1:b + 1 + k]) for k in (1, 2, 3)]
            p1 = tokens[a - 1].norm if a >= 1 else None
            p2 = tokens[a - 2].norm if a >= 2 else None
            if any(x and x in after for x in nxt):
                neg = True
                for k in range(b + 1, min(len(tokens), b + 4)):
                    if tokens[k].norm in after:
                        b = k
                        break
            elif (p1 and p1 in before) or (p2 and p2 in before and p1 and not p1[0].isdigit()):
                neg = True
                for k in range(a - 1, max(-1, a - 3), -1):
                    if tokens[k].norm in before:
                        a = k
        span, s, en = _span(text, tokens, a, b)
        field_name = "status" if e["category"] == "status" else e["category"]
        conf = "high" if c >= 0.9 else "medium" if c >= 0.75 else "low"
        claimed.update(range(a, b + 1))
        out.append(Field(field_name, e["id"], span, s, en, None, neg, conf, detail={"danger": bool(e.get("danger"))}))
    return out


def extract(text: str, tokens: list[Token] | None = None, *, slot: str | None = None, correction: bool = False) -> Extraction:
    tokens = tokens if tokens is not None else expand_tokens(tokenize(text))
    U = L.units()
    claimed: set[int] = set()
    fields: list[Field] = []
    rejected: list[dict] = []

    # 0 — glucose and vaccine keywords claim their tokens first so their numbers are not read as BP/months
    gw = L.pset(L.grammar()["glucose_words"])
    vacc_fields = extract_vaccines(text, tokens)
    for f in vacc_fields:
        claimed.update(f.detail.pop("_tokens"))
    fields += vacc_fields

    fields += match_lexicon(text, tokens, claimed)
    nums = find_numbers(tokens, claimed)
    used: set[int] = set()
    nn = lambda i: tokens[i].norm if 0 <= i < len(tokens) else None  # noqa: E731
    reject_words = L.pset(L.grammar()["rejection_markers"])

    # glucose: "sugar 180", "fasting sugar 110 mg"
    for idx, n in enumerate(nums):
        kw = None
        for k in range(n.frm - 1, max(-1, n.frm - 4), -1):
            if tokens[k].norm in gw or " ".join(t.norm for t in tokens[max(0, k - 1):k + 1]) in gw:
                kw = k if tokens[k].norm in gw else k - 1
                break
        if kw is None:
            continue
        end = n.to + (1 if nn(n.to + 1) in ("mg", "mgdl", "mg/dl") else 0)
        span, s, e = _span(text, tokens, kw, end)
        used.add(idx)
        lo, hi = PLAUSIBLE["glucose_mg_dl"]
        if not lo <= n.value <= hi:
            rejected.append({"field": "glucose", "evidence_span": span, "reason": "implausible", "detail": n.value})
            continue
        timing = None
        win = " ".join(t.norm for t in tokens[max(0, kw - 3):end + 3])
        for tname, words in L.grammar()["glucose_timing"].items():
            if any(L.phrase_norm(w) in win for w in words):
                timing = tname
        fields.append(Field("glucose", {"value": _num(n.value), "unit": "mg/dL", "timing": timing}, span, s, e, "mg/dL"))

    # BP
    bps = []
    for i in range(len(nums) - 1):
        if i in used or i + 1 in used:
            continue
        a, b = nums[i], nums[i + 1]
        with_sep = b.frm == a.to + 2 and nn(a.to + 1) in U["bp_separators"]
        kw = -1
        for k in range(a.frm - 1, max(-1, a.frm - 4), -1):
            if tokens[k].norm in U["bp"] or (tokens[k].norm == "pressure" and nn(k - 1) == "blood"):
                kw = k - 1 if tokens[k].norm == "pressure" and nn(k - 1) == "blood" else k
                break
        adj = kw >= 0 and b.frm == a.to + 1
        if not (with_sep or adj or (slot == "bp" and b.frm in (a.to + 1, a.to + 2))):
            continue
        span, s, e = _span(text, tokens, kw if kw >= 0 else a.frm, b.to)
        used.update({i, i + 1})
        sy, di = a.value, b.value
        if not (60 <= sy <= 260 and 30 <= di <= 160) or di >= sy:
            rejected.append({"field": "bp", "evidence_span": span, "reason": "implausible", "detail": f"{_num(sy)}/{_num(di)}"})
            continue
        # correction priority: "130/90, not 120/80" / "120/80 alla, 130/90"
        nxt = " ".join(t.norm for t in tokens[b.to + 1:b.to + 3])
        prv = nn(kw - 1 if kw >= 0 else a.frm - 1)
        # English puts 'not' before the rejected value; Indic languages put alla/illa/nahi/kaadu after it
        superseded = prv == "not" or any(nxt == r or nxt.startswith(r + " ") for r in reject_words if r and r != "not")
        bps.append((Field("bp", {"systolic": int(sy), "diastolic": int(di)}, span, s, e, "mmHg", confidence="high" if kw >= 0 or with_sep else "medium"), superseded))
    if len(bps) > 1:
        keep = [f for f, sup in bps if not sup]
        for f, sup in bps:
            if sup:
                rejected.append({"field": "bp", "evidence_span": f.evidence_span, "reason": "superseded_by_correction", "detail": f.value})
        if len(keep) > 1 and correction:
            keep = keep[-1:]  # "change it to …": the last stated value wins
        fields += keep
    else:
        fields += [f for f, _ in bps]

    for idx, n in enumerate(nums):
        if idx in used:
            continue
        u1, u2, prev = nn(n.to + 1), nn(n.to + 2), nn(n.frm - 1)
        if u1 and (u1 in U["month"] or u1 in U["week"]):
            weeks = u1 in U["week"]
            span, s, e = _span(text, tokens, n.frm, n.to + 1)
            used.add(idx)
            key = "gestational_week" if weeks else "gestational_month"
            lo, hi = PLAUSIBLE[key]
            if not float(n.value).is_integer() or not lo <= n.value <= hi:
                rejected.append({"field": "gestational_age", "evidence_span": span, "reason": "implausible", "detail": n.value})
                continue
            # keep the unit the worker used; never convert weeks ↔ months silently
            fields.append(Field("gestational_age", {"value": int(n.value), "unit": "weeks" if weeks else "months"}, span, s, e, "weeks" if weeks else "months"))
            continue
        if (u1 and u1 in U["kg"]) or (u2 and u2 in U["kg"] and u1 == "ka"):
            end = n.to + 1 if u1 in U["kg"] else n.to + 2
            span, s, e = _span(text, tokens, n.frm, end)
            used.add(idx)
            if not 0.5 <= n.value <= 200:
                rejected.append({"field": "weight_kg", "evidence_span": span, "reason": "implausible", "detail": n.value})
                continue
            fields.append(Field("weight_kg", _num(n.value), span, s, e, "kg"))
            continue
        if prev and prev in U["hb"]:
            span, s, e = _span(text, tokens, n.frm - 1, n.to)
            used.add(idx)
            if not 3 <= n.value <= 20:
                rejected.append({"field": "hb", "evidence_span": span, "reason": "implausible", "detail": n.value})
                continue
            fields.append(Field("hb", _num(n.value), span, s, e, "g/dL"))
            continue
        if slot == "gestational_age" and float(n.value).is_integer() and 1 <= n.value <= 10:
            span, s, e = _span(text, tokens, n.frm, n.to)
            used.add(idx)
            fields.append(Field("gestational_age", {"value": int(n.value), "unit": "months"}, span, s, e, "months", confidence="medium"))
    for idx in used:
        claimed.update(range(nums[idx].frm, nums[idx].to + 1))
    for t in tokens:
        if any(t.norm in U[k] for k in ("month", "week", "kg", "bp")):
            claimed.add(t.index)
    # correction semantics inside one utterance: the same symptom said positive then negative → last statement wins
    seen: dict[tuple, Field] = {}
    final = []
    for f in sorted(fields, key=lambda f: f.start):
        if f.field in ("symptom", "medicine"):
            k = (f.field, f.value)
            if k in seen:
                final.remove(seen[k])
            seen[k] = f
        final.append(f)
    return Extraction(final, rejected, claimed, nums)


def extract_vaccines(text: str, tokens: list[Token]) -> list[Field]:
    out = []
    norms = [t.norm for t in tokens]
    dose_words = {L.phrase_norm(w): int(k) for k, ws in L.grammar()["vaccines"]["dose_words"].items() for w in ws}
    taken: set[int] = set()
    for code, label, alias in L.vaccine_aliases():
        k = len(alias.split())
        for i in range(len(tokens) - k + 1):
            if any(j in taken for j in range(i, i + k)) or " ".join(norms[i:i + k]) != alias:
                continue
            if alias in ("mr", "je", "td", "tt") and k == 1 and tokens[i].raw.islower() and len(tokens) > 3:
                # short English words ('mr') only count when written as acronyms or next to a vaccine word
                vw = L.wset(L.grammar()["vaccines"]["vaccine_words"])
                if not any(n in vw for n in norms[max(0, i - 2):i + k + 2]):
                    continue
            a, b = i, i + k - 1
            dose = None
            if b + 1 < len(tokens) and re.fullmatch(r"\d", norms[b + 1]):
                dose, b = int(norms[b + 1]), b + 1
            elif re.fullmatch(r"[a-z]+-?(\d)", tokens[i].norm):
                dose = int(tokens[i].norm[-1])
            else:
                for j in (a - 1, b + 1, b + 2):
                    if 0 <= j < len(tokens) and norms[j] in dose_words:
                        dose = dose_words[norms[j]]
                        a, b = min(a, j), max(b, j)
                        break
            taken.update(range(a, b + 1))
            s, e = tokens[a].start, tokens[b].end
            out.append(Field("vaccine_event", {"vaccine": code, "label": label, "dose": dose}, text[s:e], s, e, detail={"_tokens": set(range(a, b + 1))}))
    # "penta-2" style tokens
    for i, t in enumerate(tokens):
        m = re.fullmatch(r"(penta|opv|rota|pcv|ipv|mr|hepb)-?(\d)", t.norm)
        if m and i not in taken:
            code = {"hepb": "hepb"}.get(m.group(1), m.group(1))
            lbl = next((lab for c, lab, _ in L.vaccine_aliases() if c == code), code)
            out.append(Field("vaccine_event", {"vaccine": code, "label": lbl, "dose": int(m.group(2))}, t.raw, t.start, t.end, detail={"_tokens": {i}}))
    return out
