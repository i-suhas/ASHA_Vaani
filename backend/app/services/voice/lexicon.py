"""Loads the shared deployment lexicon (src/config/deployment.json, also used offline by the PWA) and the server
voice grammar (src/config/voice_grammar.json), merging the Tamil and extra terms into one index."""
from __future__ import annotations

import json
from functools import lru_cache

from ...config import ROOT
from .text import normalize_word, phrase_norm

DEPLOY = ROOT / "src" / "config" / "deployment.json"
GRAMMAR = ROOT / "src" / "config" / "voice_grammar.json"


@lru_cache
def deployment() -> dict:
    return json.loads(DEPLOY.read_text(encoding="utf-8"))


@lru_cache
def grammar() -> dict:
    return json.loads(GRAMMAR.read_text(encoding="utf-8"))


def pset(items) -> set[str]:
    return {phrase_norm(x) for x in items if phrase_norm(x)}


def wset(items) -> set[str]:
    return {normalize_word(x) for x in items if normalize_word(x)}


@lru_cache
def number_words() -> dict[str, float]:
    out: dict[str, float] = {}
    for table in deployment()["number_words"].values():
        for w, v in table.items():
            out[normalize_word(w)] = v
    for w, v in grammar()["tamil"]["number_words"].items():
        out.setdefault(normalize_word(w), v)
    return out


@lru_cache
def ambiguous_numbers() -> set[str]:
    return wset(deployment()["ambiguous_number_words"]) | {"aaru", "ettu", "nooru"} - {"nooru"}


@lru_cache
def units() -> dict[str, set[str]]:
    u = {k: set() for k in ("month", "week", "kg", "bp", "hb", "bp_separators", "decimal")}
    for k, v in deployment()["units"].items():
        u.setdefault(k, set()).update(wset(v) | pset(v))
    for k, v in grammar()["tamil"]["units"].items():
        u.setdefault(k, set()).update(wset(v) | pset(v))
    return u


@lru_cache
def negators() -> tuple[set[str], set[str]]:
    n = deployment()["negators"]
    return pset(n["after"]) | pset(grammar()["tamil"]["negators_after"]), wset(n["before"])


@lru_cache
def lexicon_terms() -> list[tuple[dict, str, int]]:
    """(entry, normalised term, n_tokens) for every language — the server does not know the speaker's language in advance."""
    g = grammar()
    extra: dict[str, list[str]] = {}
    for _lang, m in g["extra_lexicon"].items():
        for k, v in m.items():
            extra.setdefault(k, []).extend(v)
    for k, v in g["tamil"]["lexicon"].items():
        extra.setdefault(k, []).extend(v)
    refs = []
    for e in deployment()["lexicon"]:
        terms = [t for ts in e["terms"].values() for t in ts] + extra.get(e["id"], [])
        for t in terms:
            n = phrase_norm(t)
            if n:
                refs.append((e, n, len(n.split())))
    return refs


@lru_cache
def lexicon_by_id() -> dict[str, dict]:
    return {e["id"]: e for e in deployment()["lexicon"]}


@lru_cache
def confirm_grammar() -> dict[str, set[str]]:
    d = deployment()["grammar"]
    t = grammar()["tamil"]
    return {"yes": pset(d["yes"]) | pset(t["yes"]), "no": pset(d["no"]) | pset(t["no"]), "first": pset(d["first"]) | pset(t["first"]),
            "second": pset(d["second"]) | pset(t["second"]), "third": pset(d["third"]), "none": pset(d["none"])}


@lru_cache
def intent_phrases() -> dict[str, set[str]]:
    return {k: pset(v) for k, v in grammar()["intents"].items()}


@lru_cache
def vaccine_aliases() -> list[tuple[str, str, str]]:
    """(code, label, alias_norm) longest first."""
    out = [(v["code"], v["label"], phrase_norm(a)) for v in grammar()["vaccines"]["catalogue"] for a in v["aliases"]]
    return sorted([o for o in out if o[2]], key=lambda x: -len(x[2]))


def stopwords() -> set[str]:
    return wset(deployment()["stopwords"])
