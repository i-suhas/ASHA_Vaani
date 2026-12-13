"""Relative/explicit date resolution in the deployment time zone (Asia/Kolkata by default) with an injectable clock.
'tomorrow' = the next local calendar day; weekday names = the next such day strictly after today."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from ...config import settings
from . import lexicon as L
from .text import Token

_clock_override: datetime | None = None


def set_clock(dt: datetime | None):
    """Tests only: freeze 'now'."""
    global _clock_override
    _clock_override = dt


def now_local() -> datetime:
    tz = ZoneInfo(settings().app_timezone)
    return (_clock_override or datetime.now(tz)).astimezone(tz)


def today_local() -> date:
    return now_local().date()


def find_date(text: str, tokens: list[Token], today: date | None = None) -> dict | None:
    """Returns {date, evidence_span, start, end, kind} or None."""
    today = today or today_local()
    g = L.grammar()
    norms = [t.norm for t in tokens]

    def span(a, b, d, kind):
        return {"date": d.isoformat(), "evidence_span": text[tokens[a].start:tokens[b].end], "start": tokens[a].start, "end": tokens[b].end, "kind": kind}

    # explicit dd/mm(/yyyy) — searched in the text (tokens split '20/12' like a BP); BP values never fit dd ≤ 31, mm ≤ 12
    from .text import ascii_digits

    for m in re.finditer(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?(?![\d/])", ascii_digits(text)):
        dd, mm = int(m.group(1)), int(m.group(2))
        if not (1 <= dd <= 31 and 1 <= mm <= 12):
            continue
        y = int(m.group(3)) if m.group(3) else today.year
        y = y + 2000 if y < 100 else y
        try:
            d = date(y, mm, dd)
        except ValueError:
            continue
        if not m.group(3) and d < today:
            d = d.replace(year=d.year + 1)
        return {"date": d.isoformat(), "evidence_span": text[m.start():m.end()], "start": m.start(), "end": m.end(), "kind": "explicit"}
    # "15 December" / "December 15"
    months = {L.phrase_norm(a): int(k) for k, v in g["months"].items() for a in v}
    for i, n in enumerate(norms):
        if n in months and n not in ("may", "mar") or (n in months and i > 0 and norms[i - 1].isdigit()):
            day_idx = i - 1 if i > 0 and norms[i - 1].isdigit() else i + 1 if i + 1 < len(norms) and norms[i + 1].isdigit() else None
            if day_idx is None:
                continue
            try:
                d = date(today.year, months[n], int(norms[day_idx]))
            except ValueError:
                continue
            if d < today:
                d = d.replace(year=d.year + 1)
            return span(min(i, day_idx), max(i, day_idx), d, "explicit")
    # "in 3 days" / "3 din baad" / "mooru dina nantara"
    days_words, after = L.wset(g["day_words"]), L.wset(g["after_words"])
    for i, n in enumerate(norms):
        if n in days_words and i > 0:
            from .extract import token_number

            v = token_number(norms[i - 1])
            if v and 0 < v <= 90 and ((i + 1 < len(norms) and norms[i + 1] in after) or (i >= 2 and norms[i - 2] in after)):
                a = i - 2 if i >= 2 and norms[i - 2] in after else i - 1
                b = i + 1 if i + 1 < len(norms) and norms[i + 1] in after else i
                return span(a, b, today + timedelta(days=int(v)), "relative")
    nw = L.pset(g["next_week"])
    from .text import find_phrase

    hit = find_phrase(tokens, nw, 4)
    if hit:
        return span(hit[0], hit[1], today + timedelta(days=7), "relative")
    for k in ("2", "1", "0"):
        hit = find_phrase(tokens, L.pset(g["relative_days"][k]), 4)
        if hit:
            return span(hit[0], hit[1], today + timedelta(days=int(k)), "relative")
    for wd, words in g["weekdays"].items():
        ws = L.wset(words)
        for i, n in enumerate(norms):
            if n in ws:
                delta = (int(wd) - today.weekday()) % 7 or 7
                return span(i, i, today + timedelta(days=delta), "weekday")
    return None
