"""India-wide location → language recommendation.

Order (first match wins the top slot; the rest are kept as alternatives, de-duplicated):
  1. explicit user preference  2. GPS state/UT + district (or the assigned village's state)
  3. browser languages  4. popular languages in India  5. English fallback
Every suggestion carries a plain-language reason. The catalogue says honestly which languages have translated screens.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from functools import lru_cache

from ..config import ROOT

BCP47 = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z]{4})?(-([A-Za-z]{2}|[0-9]{3}))?(-([A-Za-z0-9]{5,8}|[0-9][A-Za-z0-9]{3}))*$")


@lru_cache
def catalogue() -> dict:
    return json.loads((ROOT / "src" / "config" / "india_languages.json").read_text(encoding="utf-8"))


def _norm(s: str | None) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = s.replace("&", "and")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def lang_by_code(code: str) -> dict | None:
    return next((l for l in catalogue()["languages"] if l["code"] == code), None)


def valid_locale(tag: str) -> bool:
    tag = (tag or "").replace("_", "-")
    return bool(tag) and len(tag) <= 35 and bool(BCP47.match(tag))


def canonical_locale(tag: str) -> str:
    parts = tag.replace("_", "-").split("-")
    out = [parts[0].lower()]
    for p in parts[1:]:
        out.append(p.title() if len(p) == 4 and p.isalpha() else p.upper() if len(p) == 2 else p)
    return "-".join(out)


def find_region(state: str | None = None, iso: str | None = None) -> dict | None:
    regs = catalogue()["regions"]
    if iso:
        r = next((r for r in regs if iso.upper() in r["iso"]), None)
        if r:
            return r
    n = _norm(state)
    if not n:
        return None
    for r in regs:
        if n == _norm(r["name"]) or n in (_norm(a) for a in r["aliases"]):
            return r
    return None


def district_languages(region: dict, district: str | None) -> tuple[list[str], str | None]:
    n = _norm(district).replace(" district", "")
    if n:
        for k, v in region["districts"].items():
            if _norm(k) == n or _norm(k) in n.split(" ") or n.startswith(_norm(k)):
                return v, k
    return region["languages"], None


def nearest_region(lat: float, lng: float) -> dict:
    """Very rough offline fallback: the region whose capital is nearest. Always reported as approximate."""
    return min(catalogue()["regions"], key=lambda r: math.hypot(r["lat"] - lat, (r["lng"] - lng) * math.cos(math.radians(lat))))


def _ui(code: str) -> str:
    l = lang_by_code(code)
    return (l or {}).get("ui") or "en"


def suggestion(code: str, source: str, reason: str, locale: str | None = None) -> dict:
    l = lang_by_code(code) or {"code": code, "name": code, "native": code, "locale": locale or code, "ui": None}
    return {"code": l["code"], "locale": locale or l["locale"], "name": l["name"], "native": l["native"], "source": source, "reason": reason,
            "ui_lang": l.get("ui") or "en", "ui_translated": bool(l.get("ui")) and l.get("ui") != "en" or l["code"] == "en"}


def recommend(explicit: str | None = None, state: str | None = None, iso: str | None = None, district: str | None = None,
              village_state: str | None = None, browser: list[str] | None = None) -> dict:
    out: list[dict] = []
    seen: set[str] = set()

    def add(s: dict):
        if s["locale"].lower() not in seen:
            seen.add(s["locale"].lower())
            out.append(s)

    if explicit and explicit != "auto" and valid_locale(explicit):
        loc = canonical_locale(explicit)
        base = loc.split("-")[0].lower()
        if lang_by_code(base):
            add(suggestion(base, "explicit", "You chose this language.", loc))
        else:
            add({"code": base, "locale": loc, "name": loc, "native": loc, "source": "explicit", "reason": "You chose this custom locale.",
                 "ui_lang": "en", "ui_translated": False})
    region = find_region(state, iso)
    where = None
    if region:
        langs, matched = district_languages(region, district)
        where = f"{matched} district, {region['name']}" if matched else region["name"]
        for i, c in enumerate(langs):
            add(suggestion(c, "location", f"{'Most used' if i == 0 else 'Also widely used'} in {where} (your current location)."))
    vreg = find_region(village_state)
    if vreg and vreg is not region:
        for i, c in enumerate(vreg["languages"][:4]):
            add(suggestion(c, "village", f"{'Main' if i == 0 else 'Also used'} language of {vreg['name']}, where your assigned village is."))
    for b in browser or []:
        if valid_locale(b):
            base = b.split("-")[0].lower()
            if lang_by_code(base):
                add(suggestion(base, "browser", f"Your phone or browser is set to {lang_by_code(base)['name']}."))
    for c in catalogue()["popular"]:
        add(suggestion(c, "popular", "Widely spoken across India."))
    add(suggestion("en", "fallback", "English fallback."))
    return {"recommended": out[0], "options": out, "region": region and {"name": region["name"], "type": region["type"], "languages": region["languages"]},
            "matched": where}
