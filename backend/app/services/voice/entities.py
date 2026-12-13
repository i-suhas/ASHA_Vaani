"""Scoped entity resolution. The roster passed in is ALREADY limited to the worker's catchment; it is never sent
to an LLM. Matching: full name / first name / alias, phonetic keys of romanised text, native script via a light
Indic→Latin transliteration, and common case/honorific suffixes (Lakshmi-avara, Lakshmi-ki, Lakshmiyavara).
Several plausible people → the caller must ask; fuzzy-only matches are never auto-accepted."""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import lexicon as L
from .text import Token, normalize_word, phonetic_key, similarity

BASES = [0x0900, 0x0980, 0x0A00, 0x0A80, 0x0B00, 0x0B80, 0x0C00, 0x0C80, 0x0D00]
CONS = {0x15: "k", 0x16: "kh", 0x17: "g", 0x18: "gh", 0x19: "ng", 0x1A: "ch", 0x1B: "chh", 0x1C: "j", 0x1D: "jh", 0x1E: "ny", 0x1F: "t", 0x20: "th",
        0x21: "d", 0x22: "dh", 0x23: "n", 0x24: "t", 0x25: "th", 0x26: "d", 0x27: "dh", 0x28: "n", 0x29: "n", 0x2A: "p", 0x2B: "ph", 0x2C: "b",
        0x2D: "bh", 0x2E: "m", 0x2F: "y", 0x30: "r", 0x31: "r", 0x32: "l", 0x33: "l", 0x34: "zh", 0x35: "v", 0x36: "sh", 0x37: "sh", 0x38: "s", 0x39: "h"}
VOW = {0x05: "a", 0x06: "aa", 0x07: "i", 0x08: "ee", 0x09: "u", 0x0A: "oo", 0x0B: "ri", 0x0E: "e", 0x0F: "e", 0x10: "ai", 0x12: "o", 0x13: "o", 0x14: "au"}
SIGN = {0x3E: "aa", 0x3F: "i", 0x40: "ee", 0x41: "u", 0x42: "oo", 0x43: "ri", 0x46: "e", 0x47: "e", 0x48: "ai", 0x4A: "o", 0x4B: "o", 0x4C: "au"}


def translit(word: str) -> str:
    out, pending_a = [], False
    for ch in word:
        o = ord(ch)
        base = next((b for b in BASES if b <= o < b + 0x80), None)
        if base is None:
            if pending_a:
                out.append("a")
                pending_a = False
            out.append(ch)
            continue
        off = o - base
        if off in CONS:
            if pending_a:
                out.append("a")
            out.append(CONS[off])
            pending_a = True
        elif off in SIGN:
            out.append(SIGN[off])
            pending_a = False
        elif off == 0x4D:  # virama
            pending_a = False
        elif off in VOW:
            if pending_a:
                out.append("a")
            out.append(VOW[off])
            pending_a = False
        elif off in (0x01, 0x02):  # anusvara
            if pending_a:
                out.append("a")
            out.append("n")
            pending_a = False
        elif off == 0x3C:  # nukta
            continue
    if pending_a:
        out.append("a")
    return "".join(out)


def latin_key(word: str) -> str:
    w = word if word.isascii() else translit(word)
    return phonetic_key(normalize_word(w))


@dataclass
class Candidate:
    patient: dict
    score: float
    exact: bool
    full: bool
    span: tuple[int, int]  # token indices within the clause
    evidence: str


def _forms(p: dict) -> tuple[list[str], list[str]]:
    names = [p["name"]] + [a for a in (p.get("aliases") or [])]
    full = [" ".join(latin_key(x) for x in n.split()) for n in names if len(n.split()) > 1]
    first = [latin_key(n.split()[0]) for n in names if n.split() and n.split()[0].lower() not in ("baby", "bachcha", "magu")]
    return full, first


def _suffix_strip(key: str) -> list[str]:
    outs = [key]
    for suf in L.grammar()["possessive_suffixes"]:
        k = phonetic_key(suf)
        if k and key.endswith(k) and len(key) - len(k) >= 3:
            outs.append(key[: -len(k)])
    return outs


def match_people(tokens: list[Token], roster: list[dict], skip: set[int], text: str) -> list[Candidate]:
    stop = (L.stopwords() | L.wset(L.grammar()["pronouns"])) - {"baby"}
    usable = [t for t in tokens if t.index not in skip and t.norm not in stop and not re.fullmatch(r"[\d/.]+", t.norm) and len(t.norm) >= 3]
    keys = {t.index: latin_key(t.norm) for t in usable}
    # second word of a full name/alias may be a lexicon word ("Roopa baby"): allow it inside a bigram only
    bikeys = {**{t.index: latin_key(t.norm) for t in tokens if not re.fullmatch(r"[\d/.]+", t.norm) and len(t.norm) >= 2}, **keys}
    res: list[Candidate] = []
    for p in roster:
        full, first = _forms(p)
        best: Candidate | None = None
        for t in usable:
            nxt = tokens[t.index + 1] if t.index + 1 < len(tokens) else None
            if nxt is not None and nxt.index in bikeys:
                bi = f"{keys[t.index]} {bikeys[nxt.index]}"
                for f in full:
                    if bi == f or (bi.split()[0] == f.split()[0] and any(x == f.split()[1] for x in _suffix_strip(bikeys[nxt.index]))):
                        c = Candidate(p, 1.0, True, True, (t.index, nxt.index), text[t.start:nxt.end])
                        if not best or c.score > best.score:
                            best = c
            for f in first:
                for k in _suffix_strip(keys[t.index]):
                    if k == f:
                        c = Candidate(p, 0.97, True, False, (t.index, t.index), t.raw)
                    else:
                        sim = similarity(k, f)
                        if sim < 0.8 or min(len(k), len(f)) < 4:
                            continue
                        c = Candidate(p, round(0.9 * sim, 3), False, False, (t.index, t.index), t.raw)
                    if not best or c.score > best.score:
                        best = c
        if best:
            res.append(best)
    res = _prefer_baby(res, tokens, roster, text)
    return sorted(res, key=lambda c: -c.score)


_BABY = {"baby", "babu", "magu", "maga", "makkalu", "bachcha", "bachche", "bacha", "shishu", "kuzhandhai", "bidda", "bala", "ಮಗು", "बच्चा", "बच्चे", "शिशु", "బిడ్డ", "बाळ", "குழந்தை"}


def _prefer_baby(res: list[Candidate], tokens: list[Token], roster: list[dict], text: str) -> list[Candidate]:
    """"Baby of Geetha Kumar" / "Geetha Kumar's baby" / "Geetha magu" names the child record, not the mother."""
    by_name = {p["name"].lower(): p for p in roster}
    out = []
    for c in res:
        a, b = c.span
        near = [tokens[i].norm for i in range(max(0, a - 2), a)] + [tokens[i].norm for i in range(b + 1, min(len(tokens), b + 3))]
        child = by_name.get(f"baby of {c.patient['name'].lower()}")
        if child and any(w in _BABY for w in near):
            out.append(Candidate(child, 1.0, True, True, c.span, c.evidence))
        else:
            out.append(c)
    # the child candidate makes the mother's candidate for the same span redundant
    child_spans = {x.span for x in out if x.patient["name"].lower().startswith("baby of ")}
    return [x for x in out if x.patient["name"].lower().startswith("baby of ") or x.span not in child_spans or not x.full]


def resolve(cands: list[Candidate], tokens: list[Token]) -> dict:
    """→ {status: resolved|ambiguous|unsure|missing, patient?, candidates, by}"""
    if not cands:
        return {"status": "missing", "candidates": []}
    exact = [c for c in cands if c.exact]
    if not exact:
        return {"status": "unsure", "candidates": cands[:3]}
    full = [c for c in exact if c.full]
    group = full or exact
    # one evidence span can only name one person: keep the best per span
    if len({c.patient["id"] for c in group}) == 1:
        return {"status": "resolved", "patient": group[0].patient, "candidates": group[:1], "by": "full_name" if group[0].full else "name"}
    norms = {latin_key(t.norm) for t in tokens}
    by_village = [c for c in group if c.patient.get("village") and latin_key(c.patient["village"].split()[0]) in norms]
    if len(by_village) == 1:
        return {"status": "resolved", "patient": by_village[0].patient, "candidates": by_village, "by": "village"}
    by_house = [c for c in group if c.patient.get("house_no") and normalize_word(str(c.patient["house_no"])) in {t.norm for t in tokens}]
    if len(by_house) == 1:
        return {"status": "resolved", "patient": by_house[0].patient, "candidates": by_house, "by": "house_no"}
    return {"status": "ambiguous", "candidates": group}


def distinction(p: dict) -> str:
    """Safe distinguishing details to read out (no phone / ids)."""
    bits = [p["name"]]
    if p.get("village"):
        bits.append(p["village"].replace(" (synthetic)", ""))
    if p.get("house_no"):
        bits.append(f"house {p['house_no']}")
    progs = {"ANC": "pregnancy", "PNC_IMM": "immunisation", "NCD": "BP screening", "FAMILY": "family"}
    if p.get("programmes"):
        bits.append(", ".join(progs.get(x, x) for x in p["programmes"]))
    return " · ".join(bits)
