from __future__ import annotations

import threading
import time
import uuid
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Appointment, Assignment, Facility, Household, Patient, User, Village, Visit, now
from ..security import active_user, assert_village, audit, client_ip, rate_limited
from ..services import languages
from ..services.geo import (GeoError, haversine_km, nominatim_facilities, nominatim_reverse, nominatim_search, offline_reverse, offline_search, osrm_route,
                            overpass_facilities, overpass_nearby, straight_line_route)

router = APIRouter(prefix="/api", tags=["maps"])


def fac_out(f: Facility, lat: float, lng: float) -> dict:
    return {"id": str(f.id), "name": f.name, "kind": f.kind, "lat": f.lat, "lng": f.lng, "source": f.source, "verified": f.verified,
            "phone": f.phone if f.verified else None, "notes": f.notes, "distance_km": round(haversine_km(lat, lng, f.lat, f.lng), 2),
            "disclaimer": None if f.verified else "From OpenStreetMap; not verified by your administrator. Services and opening status unknown."}


def _upsert_facilities(db: Session, items: list[dict]) -> None:
    """Cache OSM facility rows in the database, refreshing entries fetched more than 7 days ago."""
    for item in items:
        f = db.scalar(select(Facility).where(Facility.osm_id == item["osm_id"]))
        if f:
            f.fetched_at = now()
            if not f.verified:
                f.name, f.lat, f.lng = item["name"], item["lat"], item["lng"]
        else:
            db.add(Facility(source="osm", verified=False, **item))


@router.get("/facilities/nearby")
def facilities_nearby(lat: float = Query(ge=-90, le=90), lng: float = Query(ge=-180, le=180), radius_km: float = Query(default=15, ge=1, le=50),
                      refresh: bool = True, user: User = Depends(active_user), db: Session = Depends(get_db)):
    warning = None
    dlat = radius_km / 111
    near = lambda: db.scalars(select(Facility).where(Facility.lat.between(lat - dlat, lat + dlat), Facility.lng.between(lng - dlat * 1.3, lng + dlat * 1.3))).all()
    rows = near()
    stale = not any(f.source == "osm" and f.fetched_at > now() - timedelta(days=7) for f in rows)
    if refresh and stale:
        try:
            _upsert_facilities(db, overpass_facilities(lat, lng, int(radius_km * 1000)))
            db.flush()
            rows = near()
        except GeoError as e:
            # The Overpass directory is down or unreachable: fall back to Nominatim's bounded search (same OSM data).
            try:
                _upsert_facilities(db, nominatim_facilities(lat, lng, int(radius_km * 1000)))
                db.flush()
                rows = near()
                warning = f"{e} Showing live results from the OpenStreetMap search fallback instead; not verified by your administrator."
            except GeoError as e2:
                warning = f"{e2} Showing {len(rows)} saved facilities only."
    out = sorted((fac_out(f, lat, lng) for f in rows), key=lambda x: x["distance_km"])
    out = [f for f in out if f["distance_km"] <= radius_km]
    return {"facilities": out[:100], "warning": warning, "source": "OpenStreetMap contributors (ODbL) + administrator-verified records"}


class Point(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class RouteIn(BaseModel):
    origin: Point
    household_ids: list[uuid.UUID] = Field(default_factory=list, max_length=24)
    destinations: list[Point] = Field(default_factory=list, max_length=24)
    optimise: bool = True
    prioritise: bool = True


def _visit_priority(db: Session, h: Household) -> dict:
    """Healthcare priority for the visit order: overdue appointments, risk-flagged visits and 3rd-trimester pregnancies go first."""
    today = date.today()
    patients = db.scalars(select(Patient).where(Patient.household_id == h.id, Patient.status == "active")).all()
    pids = [p.id for p in patients]
    last = db.scalar(select(Visit).where(Visit.patient_id.in_(pids)).order_by(Visit.visited_at.desc()).limit(1)) if pids else None
    for p in patients:
        progs = [e.programme for e in p.enrolments if e.active]
        if "ANC" in progs and p.lmp_date:
            days = (today - p.lmp_date).days
            if 0 <= days <= 300 and days >= 196:  # week 28+
                return {"priority": "high", "reason": f"3rd-trimester pregnancy ({p.name})"}
    if last and last.risk_level in ("amber", "red"):
        return {"priority": "high", "reason": f"risk-flagged visit ({last.risk_level})"}
    overdue = len(db.scalars(select(Appointment).where(Appointment.patient_id.in_(pids), Appointment.status == "scheduled", Appointment.due_date < today)).all()) if pids else 0
    if overdue:
        return {"priority": "high", "reason": f"{overdue} overdue visit(s)"}
    return {"priority": "normal", "reason": None}


def _optimise_route_stops(origin: tuple[float, float], stops: list[dict], prioritise: bool) -> dict:
    """Priority-aware route optimisation. 'high' priority stops are visited first (overdue, risk-flagged, 3rd-trimester),
    proximity-optimised within each tier by OSRM; each tier starts where the last one ended. If the routing service is
    unreachable, a clearly labelled straight-line estimate is used so the ASHA always gets an order of visits."""
    tiers = [[s for s in stops if s.get("priority") == "high"], [s for s in stops if s.get("priority") != "high"]] if prioritise else [list(stops)]
    tiers = [t for t in tiers if t]
    ordered, geometry, legs, warnings = [], [], [], []
    total_d, total_t, engines = 0.0, 0.0, set()
    cur = origin
    for tier in tiers:
        pts = [cur] + [(s["lat"], s["lng"]) for s in tier]
        try:
            res = osrm_route(pts, True)
            engines.add("osrm")
        except GeoError as e:
            res = straight_line_route(pts, True)
            engines.add("straight-line estimate")
            warnings.append(f"{e}. Showing a straight-line estimate, not a road route.")
        pos = res.get("waypoint_order") or list(range(len(pts)))
        order_idx = sorted(range(1, len(pts)), key=lambda i: pos[i])
        t_ordered = [tier[i - 1] for i in order_idx]
        ordered.extend(t_ordered)
        coords = (res.get("geometry") or {}).get("coordinates") or []
        if coords:
            geometry.append(coords)
        legs.extend(res["legs"])
        total_d += res["distance_km"]
        total_t += res["duration_min"]
        if t_ordered:
            cur = (t_ordered[-1]["lat"], t_ordered[-1]["lng"])
    return {"distance_km": round(total_d, 2), "duration_min": round(total_t),
            "geometry": {"type": "LineString", "coordinates": [c for seg in geometry for c in seg]}, "legs": legs,
            "ordered": ordered,
            "engine": "straight-line estimate" if engines == {"straight-line estimate"} else ("osrm + straight-line fallback" if len(engines) > 1 else ("osrm" if "osrm" in engines else "straight-line estimate")),
            "order_basis": "priority first (overdue / high-priority / risk), then shortest road order (OSRM)" if prioritise else "shortest road order (OSRM)",
            "warning": warnings[0] if warnings else None}


def plan_day_route(db: Session, user: User, gps: dict | None) -> dict:
    """Today's pending visits (due today + overdue, inside the assigned villages) as one priority-aware route,
    starting from the worker's current GPS fix. Read-only: nothing is written or rescheduled."""
    if not gps or gps.get("lat") is None or gps.get("lng") is None:
        raise HTTPException(422, "Start from your current location: allow location (or tap the location button on the Map screen), then say 'plan my visits' again.")
    from ..services.records import appointments_on

    aps = appointments_on(db, user, "today") + appointments_on(db, user, "overdue")
    stops, skipped = [], []
    seen: set[str] = set()
    for ap in aps:
        p = db.get(Patient, uuid.UUID(ap["patient_id"])) if ap.get("patient_id") else None
        if not p or not p.household_id:
            continue
        h = db.get(Household, p.household_id)
        if str(h.id) in seen:
            continue
        seen.add(str(h.id))
        if h.lat is None or h.lng is None:
            skipped.append({"head_name": h.head_name, "reason": "no saved location — capture it on the Map"})
            continue
        d0 = haversine_km(gps["lat"], gps["lng"], h.lat, h.lng)
        if d0 > 20:
            skipped.append({"head_name": h.head_name, "reason": f"saved location looks wrong ({d0:.0f} km away) — re-capture it on the map"})
            continue
        pr = _visit_priority(db, h)
        pr["reason"] = pr["reason"] or (f"{'overdue' if ap['overdue'] else 'due today'}: {ap['title']} ({p.name})")
        stops.append({"household_id": str(h.id), "head_name": h.head_name, "lat": h.lat, "lng": h.lng,
                      "patient": ap["patient"], "title": ap["title"], "due_date": ap["due_date"], "overdue": ap["overdue"], **pr})
    if not stops:
        if skipped:
            return {"items": [], "distance_km": 0, "duration_min": 0, "engine": None, "order_basis": None,
                    "warning": "No visit today or overdue has a saved house location yet.", "skipped": skipped,
                    "items_note": f"{len(skipped)} home(s) need a location: open the Map and tap 'Save here' at the house."}
        return {"items": [], "distance_km": 0, "duration_min": 0, "engine": None, "order_basis": None,
                "warning": None, "skipped": [], "items_note": "Nothing is due today and nothing is overdue."}
    res = _optimise_route_stops((gps["lat"], gps["lng"]), stops, True)
    warning = res.pop("warning", None)
    ordered = res.pop("ordered")
    items = []
    for n, s in enumerate(ordered, 1):
        s["order"] = n
        if n - 1 < len(res["legs"]):
            s["leg"] = res["legs"][n - 1]
        items.append({"order": n, "household_id": s["household_id"], "head_name": s["head_name"], "patient": s.get("patient"),
                      "title": s.get("title"), "due_date": s.get("due_date"), "overdue": s.get("overdue"),
                      "priority": s["priority"], "reason": s["reason"], "leg_km": s["leg"]["distance_km"], "leg_min": s["leg"]["duration_min"]})
    return {**res, "items": items, "warning": warning, "skipped": skipped,
            "route": {"origin": {"lat": gps["lat"], "lng": gps["lng"]}, "household_ids": [s["household_id"] for s in ordered]}}


@router.post("/routes/plan")
def plan_route(body: RouteIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    stops, skipped = [], []
    for hid in body.household_ids:
        h = db.get(Household, hid)
        if not h:
            continue
        try:
            assert_village(db, user, h.village_id)
        except HTTPException:
            # Keep the plan usable: out-of-scope houses are skipped with a clear reason, not a dead end.
            skipped.append({"household_id": str(h.id), "head_name": h.head_name, "reason": "outside your assigned villages"})
            continue
        if h.lat is None:
            skipped.append({"household_id": str(h.id), "head_name": h.head_name, "reason": "no saved location"})
            continue
        # Implausible-location guard: a stop tens of kilometres from the start (a bad GPS capture) would ruin
        # the plan for the whole day — skip it with a re-capture hint instead of building a 1000 km route.
        d0 = haversine_km(body.origin.lat, body.origin.lng, h.lat, h.lng)
        if d0 > 20:
            skipped.append({"household_id": str(h.id), "head_name": h.head_name,
                            "reason": f"saved location looks wrong ({d0:.0f} km away, ±{h.location_accuracy_m or '?'} m) — re-capture it on the map"})
            continue
        stops.append({"household_id": str(h.id), "head_name": h.head_name, "lat": h.lat, "lng": h.lng, **_visit_priority(db, h)})
    stops += [{"lat": p.lat, "lng": p.lng} for p in body.destinations]
    if not stops:
        if skipped:
            raise HTTPException(422, "No plannable stop left: " + "; ".join(f"{s.get('head_name') or 'stop'} — {s['reason']}" for s in skipped))
        raise HTTPException(422, "None of the stops has a saved location yet")
    res = _optimise_route_stops((body.origin.lat, body.origin.lng), stops, body.prioritise)
    warning = res.pop("warning", None)
    ordered = res.pop("ordered")
    for n, s in enumerate(ordered, 1):
        s["order"] = n
        if s.get("household_id") and n - 1 < len(res["legs"]):
            s["leg"] = res["legs"][n - 1]
    return {**res, "stops": ordered, "skipped": skipped, "warning": warning}


@router.get("/geo/reverse")
def reverse(lat: float = Query(ge=-90, le=90), lng: float = Query(ge=-180, le=180), user: User = Depends(active_user)):
    """Current place from OpenStreetMap Nominatim (free, no key): street, locality, village/town, district, state, PIN + language.
    If it cannot be reached: an approximate offline match, marked approximate, with the reason."""
    try:
        return {**nominatim_reverse(lat, lng), "live": True}
    except GeoError as e:
        out = offline_reverse(lat, lng)
        out["warning"] = str(e)
        return {**out, "live": False}


@router.get("/geo/status")
def geo_status(user: User = Depends(active_user)):
    """Map services in use. All are free OpenStreetMap services; no API key is needed."""
    return {"provider": "openstreetmap", "api_key_needed": False, "geocoding": "OpenStreetMap Nominatim", "nearby": "OpenStreetMap Overpass",
            "routing": "OSRM", "tiles": "Wikimedia raster basemap (OpenStreetMap data) via same-origin proxy, cached", "offline_fallback": "built-in list of Indian towns and states (approximate)"}


@router.get("/geo/nearby-areas")
def nearby_areas(lat: float = Query(ge=-90, le=90), lng: float = Query(ge=-180, le=180), user: User = Depends(active_user), db: Session = Depends(get_db)):
    """Named streets (~400 m) and villages/localities (~4 km) from OpenStreetMap + the worker's assigned villages with distance (DB).
    Current position, assigned service area and beneficiary locations stay separate: nothing here changes any of them."""
    from ..models import Assignment, Village

    if rate_limited(f"nearby:{user.id}", 20):
        raise HTTPException(429, "Too many requests in a minute")
    streets, places, warning, live = [], [], None, False
    try:
        r = overpass_nearby(lat, lng)
        streets, places, live = r["streets"], r["places"], True
    except GeoError as e:
        warning = str(e)
    vs = db.scalars(select(Village).join(Assignment, Assignment.village_id == Village.id).where(Assignment.user_id == user.id)).all()
    service = []
    for v in vs:
        d = round(haversine_km(lat, lng, v.lat, v.lng), 2) if v.lat is not None and v.lng is not None else None
        service.append({"id": str(v.id), "name": v.name, "district": v.district, "distance_km": d, "has_location": d is not None})
    service.sort(key=lambda x: (x["distance_km"] is None, x["distance_km"] or 0))
    return {"streets": streets, "areas": [p["name"] for p in places], "places": places, "service_area": service, "live": live,
            "warning": warning, "provider": "openstreetmap"}


def _rank_for_worker(db: Session, user: User, places: list[dict]) -> list[dict]:
    """Several Indian villages share a name. Put the ones in the worker's assigned district first,
    then the assigned state, then nearest to the assigned villages — so the top hit is the right one."""
    vs = db.scalars(select(Village).join(Assignment, Assignment.village_id == Village.id).where(Assignment.user_id == user.id)).all()
    if not vs or len(places) < 2:
        return places
    dists = {(v.district or "").strip().lower() for v in vs if v.district}
    states = {(v.state or "").strip().lower() for v in vs if v.state}
    refs = [(v.lat, v.lng) for v in vs if v.lat is not None and v.lng is not None]

    def dist(p: dict) -> float:
        if not refs:
            return 0.0
        return min(haversine_km(la, lo, p["lat"], p["lng"]) for la, lo in refs)

    def key(p: dict):
        d = (p.get("district") or "").strip().lower()
        s = (p.get("state") or "").strip().lower()
        band = 0 if d and d in dists else 1 if s and s in states else 2
        return (band, dist(p))

    return sorted(places, key=key)


@router.get("/geo/search")
def search(q: str = Query(min_length=2, max_length=120), request: Request = None, user: User = Depends(active_user), db: Session = Depends(get_db)):
    """Villages, towns, cities, districts, states (Nominatim, India only) + saved health facilities by name."""
    if rate_limited(f"geosearch:{user.id}", 30):
        raise HTTPException(429, "Too many searches in a minute")
    warning = None
    try:
        places = nominatim_search(q)
    except GeoError as e:
        places, warning = offline_search(q), f"{e}. Showing matches from the built-in list of towns and states."
    places = _rank_for_worker(db, user, places)
    like = f"%{q.strip()}%"
    facs = db.scalars(select(Facility).where(Facility.name.ilike(like)).limit(8)).all()
    return {"places": places, "facilities": [{"id": str(f.id), "name": f.name, "kind": f.kind, "lat": f.lat, "lng": f.lng, "verified": f.verified, "source": f.source} for f in facs],
            "warning": warning}


@router.get("/languages/catalogue")
def language_catalogue():
    c = languages.catalogue()
    return {"languages": c["languages"], "popular": c["popular"],
            "regions": [{"name": r["name"], "type": r["type"], "languages": r["languages"]} for r in c["regions"]]}


@router.get("/languages/recommend")
def language_recommend(state: str | None = None, iso: str | None = None, district: str | None = None, explicit: str | None = None,
                       browser: str | None = Query(default=None, description="comma-separated navigator.languages")):
    return languages.recommend(explicit=explicit, state=state, iso=iso, district=district, browser=[b.strip() for b in (browser or "").split(",") if b.strip()])


_TILE_RE = None


@router.get("/tiles/{z}/{x}/{y}.png")
def tile(z: int, x: int, y: int, request: Request):
    """Same-origin tile proxy with a disk cache, so browser CORS/referrer rules and flaky networks do not break the map."""
    from pathlib import Path

    import httpx
    from fastapi.responses import Response

    from ..config import ROOT, settings

    if not (0 <= z <= 19 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise HTTPException(404, "No such tile")
    cache = Path(settings().tile_cache_dir or ROOT / "backend" / ".tile_cache") / str(z) / str(x)
    f = cache / f"{y}.png"
    headers = {"Cache-Control": "public, max-age=604800", "X-Tile-Source": "cache"}
    if f.exists():
        return Response(f.read_bytes(), media_type="image/png", headers=headers)
    if rate_limited(f"tiles:{client_ip(request)}", 600):
        raise HTTPException(429, "Too many map tiles requested")
    _polite_tile_slot()
    try:
        r = _tile_client().get(settings().tile_url.format(z=z, x=x, y=y))
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Map tile server unreachable ({e.__class__.__name__})")
    if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image/"):
        raise HTTPException(502, f"Map tile server error {r.status_code}")
    cache.mkdir(parents=True, exist_ok=True)
    f.write_bytes(r.content)
    return Response(r.content, media_type="image/png", headers={**headers, "X-Tile-Source": "upstream"})


_tile_http = None
# Wikimedia/OSM tile policy: keep upstream requests to about two per second, sequential.
_tile_gate = threading.Lock()
_last_tile_fetch = 0.0


def _tile_client():
    global _tile_http
    import httpx

    from ..config import settings

    if _tile_http is None:
        _tile_http = httpx.Client(timeout=10, headers={"User-Agent": settings().osm_user_agent})
    return _tile_http


def _polite_tile_slot():
    """Space out upstream tile fetches so the public tile server is never hammered (cache hits skip this)."""
    global _last_tile_fetch
    with _tile_gate:
        wait = 0.55 - (time.monotonic() - _last_tile_fetch)
        if wait > 0:
            time.sleep(wait)
        _last_tile_fetch = time.monotonic()
