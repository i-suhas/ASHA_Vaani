"""Tokenisation with character offsets, native digits → ASCII, Indic-aware phonetic key. Python port of
src/services/textUtils.ts so the server and the offline PWA normalise speech the same way."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_DIGIT_BASES = [0x0966, 0x0CE6, 0x0C66, 0x0AE6, 0x09E6, 0x0BE6, 0x0D66, 0x0A66, 0x0B66]  # Deva, Knda, Telu, Gujr, Beng, Taml, Mlym, Guru, Orya
_DIGITS = {chr(b + i): str(i) for b in _DIGIT_BASES for i in range(10)}
_IND = "\u0900-\u0963\u0966-\u0DFF"
_TOKEN = re.compile(r"[\w" + _IND + r"]+(?:[./:'’][\w" + _IND + r"]+)*\.?", re.UNICODE)


@dataclass
class Token:
    raw: str
    norm: str
    start: int
    end: int
    index: int


def ascii_digits(s: str) -> str:
    return "".join(_DIGITS.get(c, c) for c in s)


def normalize_text(s: str) -> str:
    """NFC + native digits. Offsets are preserved (1 char → 1 char), so spans stay valid against the raw transcript."""
    return ascii_digits(unicodedata.normalize("NFC", s))


def normalize_word(s: str) -> str:
    w = ascii_digits(unicodedata.normalize("NFC", s).lower())
    w = re.sub(r"[’'\"“”‘`]", "", w)
    w = re.sub(r"(?<!\d)\.|\.(?!\d)", "", w)
    w = re.sub(r"^[^\w/" + _IND + r"]+|[^\w/" + _IND + r"]+$", "", w)
    return w.replace("_", "")


def tokenize(text: str) -> list[Token]:
    out: list[Token] = []
    for m in _TOKEN.finditer(text):
        raw, start = m.group(0), m.start()
        end = start + len(raw)
        if raw.endswith(".") and not re.fullmatch(r"(?:\w\.){2,}", raw):
            raw, end = raw[:-1], end - 1
        # possessive 's ("Lakshmi's") → token "lakshmi"
        if re.search(r"['’]s$", raw, re.I):
            raw, end = raw[:-2], end - 2
        norm = normalize_word(raw)
        if not norm:
            continue
        out.append(Token(raw, norm, start, end, len(out)))
    return out


def expand_tokens(tokens: list[Token]) -> list[Token]:
    """Split '150/100' into 150, '/', 100 keeping offsets."""
    out: list[Token] = []
    for t in tokens:
        m = re.fullmatch(r"(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)", t.norm)
        if m:
            i = t.raw.index("/")
            out += [Token(t.raw[:i], m.group(1), t.start, t.start + i, 0), Token("/", "/", t.start + i, t.start + i + 1, 0),
                    Token(t.raw[i + 1:], m.group(2), t.start + i + 1, t.end, 0)]
        else:
            out.append(Token(t.raw, t.norm, t.start, t.end, 0))
    for i, t in enumerate(out):
        t.index = i
    return out


_LATIN = re.compile(r"^[a-z0-9\s/.]+$")


def phonetic_key(s: str) -> str:
    s = s.lower().strip()
    if not _LATIN.match(s):
        return re.sub(r"\s+", " ", s)
    for a, b in [("x", "ks"), ("chh", "c"), ("ch", "c"), ("sh", "s"), ("kh", "k"), ("gh", "g"), ("th", "t"), ("dh", "d"), ("ph", "f"),
                 ("bh", "b"), ("jh", "j"), ("w", "v"), ("z", "j"), ("q", "k"), ("ee", "i"), ("ii", "i"), ("oo", "u"), ("uu", "u"), ("aa", "a"), ("ou", "au")]:
        s = s.replace(a, b)
    s = re.sub(r"y(?=[^aeiou]|$)", "i", s)
    s = re.sub(r"([b-df-hj-np-tv-z])h", r"\1", s)
    s = re.sub(r"([a-z])\1+", r"\1", s)
    s = re.sub(r"(\w{3,})a\b", r"\1", s)
    return re.sub(r"\s+", " ", s)


def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a or not b:
        return len(a) or len(b)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def similarity(a: str, b: str) -> float:
    m = max(len(a), len(b))
    return 1.0 if not m else 1 - levenshtein(a, b) / m


def match_confidence(heard: str, term: str) -> float:
    h, t = phonetic_key(heard), phonetic_key(term)
    if h == t:
        return 0.98
    min_len = min(len(h.replace(" ", "")), len(t.replace(" ", "")))
    if min_len <= 4:
        return 0.0
    e = levenshtein(h, t)
    if min_len <= 6 and e > 1:
        return 0.0
    sim = 1 - e / max(len(h), len(t))
    if sim < 0.6:
        return 0.0
    return round(0.98 * sim ** 1.5, 2)


def phrase_norm(p: str) -> str:
    return " ".join(t.norm for t in tokenize(p))


def find_phrase(tokens: list[Token], phrases: set[str], max_len: int = 5, start: int = 0) -> tuple[int, int, str] | None:
    """Longest phrase match. Returns (from, to, phrase)."""
    for n in range(max_len, 0, -1):
        for i in range(start, len(tokens) - n + 1):
            p = " ".join(t.norm for t in tokens[i:i + n])
            if p in phrases:
                return i, i + n - 1, p
    return None


def find_all_phrases(tokens: list[Token], phrases: set[str], max_len: int = 5) -> list[tuple[int, int, str]]:
    hits, taken = [], set()
    for n in range(max_len, 0, -1):
        for i in range(len(tokens) - n + 1):
            if any(k in taken for k in range(i, i + n)):
                continue
            p = " ".join(t.norm for t in tokens[i:i + n])
            if p in phrases:
                hits.append((i, i + n - 1, p))
                taken.update(range(i, i + n))
    return sorted(hits)
