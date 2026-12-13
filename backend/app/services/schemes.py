"""Government scheme helper: deterministic first-pass eligibility from the person's own record (no AI, no guessing).
Each suggestion says why it applies, what the ASHA should do, which documents to collect, and the official source."""
from __future__ import annotations

import json
from datetime import date, timedelta
from functools import lru_cache

from ..config import ROOT


@lru_cache
def catalogue() -> dict:
    return json.loads((ROOT / "src" / "config" / "schemes.json").read_text(encoding="utf-8"))


def next_ninth(today: date) -> date:
    if today.day <= 9:
        return today.replace(day=9)
    y, m = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
    return date(y, m, 9)


def facts(sex: str | None, birth_year: int | None, programmes: list[str], lmp: date | None, today: date) -> dict:
    age = today.year - birth_year if birth_year else None
    preg_month = None
    if lmp and "ANC" in (programmes or []):
        days = (today - lmp).days
        if 0 <= days <= 300:
            preg_month = min(10, int(days / 30.44) + 1)
    return {"age": age, "sex": sex, "pregnant": preg_month is not None, "month": preg_month,
            "child_under_1": age is not None and age <= 1 and "PNC_IMM" in (programmes or []) and sex is not None,
            "child_under_5": age is not None and age < 5, "newborn": age == 0 and "PNC_IMM" in (programmes or [])}


def suggest(sex: str | None, birth_year: int | None, programmes: list[str], lmp: date | None, state: str | None, today: date | None = None) -> list[dict]:
    today = today or date.today()
    f = facts(sex, birth_year, programmes, lmp, today)
    c = catalogue()
    out = []
    for s in c["schemes"]:
        why = None
        rule = s["for"]
        if rule == "pregnant_2nd_3rd_trimester" and f["pregnant"] and f["month"] >= 4:
            why = f"Pregnant, month {f['month']} (2nd/3rd trimester). Next PMSMA day: {next_ninth(today).isoformat()}."
        elif rule == "pregnant_or_infant" and (f["pregnant"] or f["child_under_1"]):
            why = f"Pregnant, month {f['month']}." if f["pregnant"] else "Infant under 1 year."
        elif rule == "pregnant" and f["pregnant"]:
            why = f"Pregnant, month {f['month']}."
        elif rule == "pregnant_or_child_under_5" and (f["pregnant"] or f["child_under_5"]):
            why = "Pregnant (Td vaccine)." if f["pregnant"] else f"Child aged {f['age']} year(s)."
        elif rule == "newborn" and f["newborn"]:
            why = "Newborn in the first weeks of life."
        elif rule == "age_70_plus" and f["age"] is not None and f["age"] >= 70:
            why = f"Aged {f['age']}."
        elif rule == "age_30_plus" and f["age"] is not None and f["age"] >= 30 and not f["pregnant"]:
            why = f"Aged {f['age']} (30 or older)."
        elif rule == "everyone":
            why = "Available to everyone, with consent."
        if not why:
            continue
        # "confirmed" = eligibility follows from the record alone. "potential" = likely, but a condition outside the
        # record (income card, first child, SECC listing) still has to be verified with documents. Never fabricate.
        item = {"id": s["id"], "name": s["name"], "why": why, "status": s.get("status", "potential"), "check": s.get("check"),
                "steps": s["steps"], "documents": s["documents"], "source": s["source"], "ask": s.get("ask")}
        if s["id"] == "jsy":
            lps = (state or "") in c["jsy_lps_states"]
            item["benefit"] = s["benefit_lps"] if lps else s["benefit_hps"]
            item["why"] += f" {state or 'This state'} is a {'low' if lps else 'high'}-performing state under JSY."
            # In low-performing states every pregnant woman is entitled; in high-performing states eligibility
            # additionally depends on BPL/SC/ST status, which the record cannot show.
            item["status"] = "confirmed" if lps else "potential"
        else:
            item["benefit"] = s["benefit"]
        if s["id"] == "pmsma":
            item["next_date"] = next_ninth(today).isoformat()
        if s["id"] in ("jsy", "pmmvy") and f["pregnant"]:
            edd = lmp + timedelta(days=280)  # expected delivery from LMP (Naegele's rule)
            if edd >= today:
                item["next_date"] = edd.isoformat()
                item["next_date_label"] = "expected delivery"
        out.append(item)
    return out
