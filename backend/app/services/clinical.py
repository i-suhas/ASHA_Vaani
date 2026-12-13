"""Deterministic clinical rules — the server is the authority. Same rule file as the PWA
(src/config/deployment.json), so offline results on the phone and the stored result match; if they ever
differ (e.g. an outdated rule file on the phone), the server result wins and the difference is recorded.

No AI model is involved here. Every alert carries the observation, the rule and the source guideline."""
from __future__ import annotations

import json
from functools import lru_cache

from fastapi import HTTPException

from ..config import ROOT

RULES_PATH = ROOT / "src" / "config" / "deployment.json"

# plausible ranges: values outside are rejected, never silently stored
PLAUSIBLE = {
    "bp_systolic": (60, 260),
    "bp_diastolic": (30, 160),
    "gestational_month": (1, 10),
    "weight_kg": (0.5, 200),
    "hb": (3, 20),
    "gestational_week": (1, 42),
    "glucose": (20, 600),
}


_overrides: dict = {"version": None, "thresholds": {}}


def set_overrides(version_id: int | None, thresholds: dict) -> None:
    """Apply an admin-approved config version (thresholds only). Rules text and sources never change at runtime."""
    _overrides["version"], _overrides["thresholds"] = version_id, dict(thresholds or {})
    rules.cache_clear()


@lru_cache
def rules() -> dict:
    d = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    out = {k: d[k] for k in ("config_version", "risk_rules", "thresholds", "escalation", "programs", "lexicon")}
    if _overrides["thresholds"]:
        out["thresholds"] = {**out["thresholds"], **_overrides["thresholds"]}
        out["config_version"] = f"{out['config_version']}+db{_overrides['version']}"
    return out


def load_active_overrides(db) -> None:
    from sqlalchemy import select

    from ..models import ConfigVersion

    v = db.scalar(select(ConfigVersion).where(ConfigVersion.status == "active").order_by(ConfigVersion.id.desc()).limit(1))
    set_overrides(v.id if v else None, (v.overrides or {}).get("thresholds", {}) if v else {})


def lexicon_ids() -> set[str]:
    return {e["id"] for e in rules()["lexicon"]}


def validate_fields(fields: list[dict]) -> dict:
    """Validate extracted fields; returns the normalised risk input. Raises 422 on implausible values."""
    pos = [f for f in fields if not f.get("negated")]
    out: dict = {"symptoms": []}
    for f in fields:
        name = f.get("field")
        v = f.get("value")
        if name == "bp":
            try:
                s, d = int(v["systolic"]), int(v["diastolic"])
            except Exception:
                raise HTTPException(422, "BP must have systolic and diastolic numbers")
            for k, x in (("bp_systolic", s), ("bp_diastolic", d)):
                lo, hi = PLAUSIBLE[k]
                if not lo <= x <= hi:
                    raise HTTPException(422, f"BP {s}/{d} is outside the plausible range — please re-measure")
            if d >= s:
                raise HTTPException(422, f"BP {s}/{d}: the lower number must be smaller than the upper")
        elif name == "gestational_month":
            lo, hi = PLAUSIBLE["gestational_month"]
            if not isinstance(v, (int, float)) or not lo <= v <= hi:
                raise HTTPException(422, f"Pregnancy month {v} is not plausible")
        elif name in ("weight_kg", "hb"):
            lo, hi = PLAUSIBLE[name]
            if not isinstance(v, (int, float)) or not lo <= v <= hi:
                raise HTTPException(422, f"{'Weight' if name == 'weight_kg' else 'Haemoglobin'} {v} is not plausible — please re-measure")
        elif name == "gestational_week":
            lo, hi = PLAUSIBLE["gestational_week"]
            if not isinstance(v, (int, float)) or not lo <= v <= hi:
                raise HTTPException(422, f"Pregnancy week {v} is not plausible")
        elif name == "glucose":
            try:
                g = float(v["value"])
            except Exception:
                raise HTTPException(422, "Blood sugar must have a number in mg/dL")
            lo, hi = PLAUSIBLE["glucose"]
            if not lo <= g <= hi:
                raise HTTPException(422, f"Blood sugar {g} mg/dL is not plausible — please re-check")
        elif name in ("symptom", "medicine", "vaccine", "status") and v not in lexicon_ids():
            raise HTTPException(422, f"Unknown symptom code {v}")
    for f in pos:
        if f["field"] == "bp":
            out["bp"] = {"systolic": int(f["value"]["systolic"]), "diastolic": int(f["value"]["diastolic"])}
        elif f["field"] == "gestational_month":
            out["gestational_month"] = f["value"]
        elif f["field"] == "gestational_week" and "gestational_month" not in out:
            # rules are written in months; weeks are converted for rule evaluation only (the record keeps weeks)
            out["gestational_month"] = min(10, int(f["value"] // 4.345) + 1)
        elif f["field"] == "symptom":
            out["symptoms"].append(f["value"])
    return out


def _bp_at_least(bp, t) -> bool:
    return bool(bp) and (bp["systolic"] >= t["systolic"] or bp["diastolic"] >= t["diastolic"])


def _cond(c: dict, inp: dict) -> bool:
    r = rules()
    if "any" in c:
        return any(_cond(x, inp) for x in c["any"])
    if "all" in c:
        return all(_cond(x, inp) for x in c["all"])
    if "not" in c:
        return not _cond(c["not"], inp)
    if "bp_at_least" in c:
        return _bp_at_least(inp.get("bp"), r["thresholds"][c["bp_at_least"]])
    if "symptom_any" in c:
        return any(s in inp["symptoms"] for s in c["symptom_any"])
    if "gestational_month_at_least" in c:
        return (inp.get("gestational_month") or 0) >= c["gestational_month_at_least"]
    raise ValueError(f"Unknown condition {c}")


def _observation(c: dict, inp: dict) -> list[str]:
    obs = []
    if "bp_at_least" in c and inp.get("bp"):
        obs.append(f"BP {inp['bp']['systolic']}/{inp['bp']['diastolic']}")
    if "symptom_any" in c:
        obs += [s for s in c["symptom_any"] if s in inp["symptoms"]]
    for k in ("any", "all"):
        for x in c.get(k, []):
            obs += _observation(x, inp)
    return obs


def evaluate(programme: str, inp: dict) -> dict:
    r = rules()
    prog = r["risk_rules"].get(programme)
    if not prog:
        raise HTTPException(422, f"Unknown programme {programme}")
    matched = []
    for level in ("red", "amber"):
        for rule in prog[level]:
            if _cond(rule["when"], inp):
                matched.append({"rule_id": rule["id"], "level": level, "reason": rule["reason"], "observation": sorted(set(_observation(rule["when"], inp))),
                                "source": rule.get("source"), "why": rule.get("why"), "next_step": rule.get("next_step"),
                                "recommend": rule.get("recommend") or ("referral" if level == "red" else "anm_review")})
    level = "red" if any(m["level"] == "red" for m in matched) else "amber" if matched else "green"
    esc = r["escalation"]
    return {"level": level, "matched": matched, "action_key": prog["actions"][level], "rules_version": r["config_version"],
            "escalation_hours": esc["red_hours"] if level == "red" else esc["amber_hours"] if level == "amber" else None}


def missing_mandatory(programme: str, fields: list[dict]) -> list[str]:
    need = rules()["programs"].get(programme, {}).get("mandatory_fields", [])
    have = {f["field"] for f in fields if not f.get("negated")} | {"name"}
    if "gestational_week" in have:
        have.add("gestational_month")
    return [n for n in need if n not in have]
