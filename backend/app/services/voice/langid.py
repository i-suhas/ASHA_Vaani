"""Script- and lexicon-based language evidence for text (typed, Wispr or browser dictation). Reports counts, not
invented probabilities. Hindi vs Marathi in Devanagari, and romanised Indic, are decided only by hint words; when
the evidence is thin the result says 'unknown'. Acoustic language ID comes from the STT provider when it reports one."""
from __future__ import annotations

from collections import Counter

from . import lexicon as L
from .text import Token

SCRIPTS = [("deva", 0x0900, 0x097F), ("beng", 0x0980, 0x09FF), ("guru", 0x0A00, 0x0A7F), ("gujr", 0x0A80, 0x0AFF), ("orya", 0x0B00, 0x0B7F),
           ("taml", 0x0B80, 0x0BFF), ("telu", 0x0C00, 0x0C7F), ("knda", 0x0C80, 0x0CFF), ("mlym", 0x0D00, 0x0D7F)]
SCRIPT_LANG = {"knda": "kn", "telu": "te", "taml": "ta", "mlym": "ml", "beng": "bn", "gujr": "gu", "guru": "pa", "orya": "or"}
MR_DEVA = {"आहे", "नाही", "आणि", "काय", "उद्या", "झाले", "दिली", "किती", "कोण", "तिची", "बाळ", "लस"}


def script_of(word: str) -> str:
    for ch in word:
        o = ord(ch)
        if ch.isascii() and ch.isalpha():
            return "latn"
        for name, lo, hi in SCRIPTS:
            if lo <= o <= hi:
                return name
    return "other"


def identify(tokens: list[Token]) -> dict:
    hints = {k: L.wset(v) for k, v in L.grammar()["lang_hints"].items()}
    segs = []
    counts: Counter = Counter()
    for t in tokens:
        if t.norm.replace(".", "").isdigit() or t.norm == "/":
            continue
        sc = script_of(t.raw)
        if sc == "latn":
            cands = [lang for lang, ws in hints.items() if t.norm in ws]
            lang = cands[0] if len(cands) == 1 else ("mixed" if cands else "latn")
        elif sc == "deva":
            lang = "mr" if t.norm in MR_DEVA else "hi"
        else:
            lang = SCRIPT_LANG.get(sc, "other")
        counts[lang] += 1
        if segs and segs[-1]["lang"] == lang:
            segs[-1]["tokens"] += 1
            segs[-1]["end"] = t.end
        else:
            segs.append({"lang": lang, "script": sc, "start": t.start, "end": t.end, "tokens": 1})
    known = {k: v for k, v in counts.items() if k not in ("latn", "mixed", "other")}
    indic = {k: v for k, v in known.items() if k != "en"}
    dominant = max(indic, key=indic.get) if indic else ("en" if known.get("en") else "unknown")
    if dominant != "unknown" and indic and known.get("en", 0) > sum(indic.values()) * 2:
        dominant = "en"
    scripts_used = {s["script"] for s in segs if s["script"] in ("latn",) or s["script"] in SCRIPT_LANG or s["script"] == "deva"}
    code_mixed = len(known) > 1 or len(scripts_used) > 1
    scripts = Counter(s["script"] for s in segs for _ in range(s["tokens"]))
    return {"dominant": dominant, "code_mixed": bool(code_mixed), "token_counts": dict(counts), "scripts": dict(scripts),
            "romanised": scripts.get("latn", 0) > 0 and dominant not in ("en", "unknown"),
            "method": "script ranges + hint-word lexicon (no acoustic evidence)"}
