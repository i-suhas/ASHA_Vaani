"""OpenStreetMap-based services: Overpass (health facilities), OSRM (routing), Nominatim (reverse geocoding).
All return real data or raise GeoError — never invented coordinates or facilities."""
from __future__ import annotations

import math
import re

import httpx

from ..config import settings


class GeoError(Exception):
    pass


def haversine_km(a_lat, a_lng, b_lat, b_lng) -> float:
    r = 6371.0
    dlat, dlng = math.radians(b_lat - a_lat), math.radians(b_lng - a_lng)
    s = math.sin(dlat / 2) ** 2 + math.cos(math.radians(a_lat)) * math.cos(math.radians(b_lat)) * math.sin(dlng / 2) ** 2
    return 2 * r * math.asin(math.sqrt(s))


def _kind(tags: dict) -> str:
    name = (tags.get("name") or "").lower()
    hf = (tags.get("healthcare") or tags.get("amenity") or "").lower()
    if "sub centre" in name or "sub-centre" in name or "subcentre" in name or "health and wellness" in name:
        return "sub_centre"
    if "primary health" in name or " phc" in f" {name}" or "upgraded phc" in name:
        return "phc"
    if "community health" in name or " chc" in f" {name}":
        return "chc"
    if "district hospital" in name or "civil hospital" in name:
        return "district_hospital"
    if "anganwadi" in name:
        return "anganwadi"
    if hf == "hospital":
        return "hospital"
    if hf in ("clinic", "doctors", "doctor", "health_post", "centre"):
        return "clinic"
    return "other"


def overpass_facilities(lat: float, lng: float, radius_m: int, client: httpx.Client | None = None) -> list[dict]:
    q = (f'[out:json][timeout:20];(nwr["amenity"~"^(hospital|clinic|doctors)$"](around:{radius_m},{lat},{lng});'
         f'nwr["healthcare"~"^(hospital|clinic|centre|health_post)$"](around:{radius_m},{lat},{lng});'
         f'nwr["name"~"[Aa]nganwadi"](around:{radius_m},{lat},{lng}););out center 200;')
    c = client or httpx.Client(timeout=25, headers={"User-Agent": settings().osm_user_agent})
    try:
        r = c.post(settings().overpass_url, data={"data": q})
    except httpx.HTTPError as e:
        raise GeoError(f"Facility directory (Overpass) unreachable: {e.__class__.__name__}")
    if r.status_code != 200:
        raise GeoError(f"Facility directory (Overpass) error {r.status_code}")
    try:
        elements = r.json().get("elements", [])
    except (ValueError, StopIteration):
        raise GeoError("Facility directory (Overpass) returned an unusable response")
    out = []
    for e in elements:
        la = e.get("lat") or (e.get("center") or {}).get("lat")
        lo = e.get("lon") or (e.get("center") or {}).get("lon")
        tags = e.get("tags") or {}
        if la is None or lo is None:
            continue
        out.append({"osm_id": f"{e['type'][0]}{e['id']}", "name": tags.get("name") or tags.get("name:en") or "Unnamed health facility",
                    "kind": _kind(tags), "lat": la, "lng": lo, "phone": tags.get("phone") or tags.get("contact:phone")})
    return out


def osrm_route(points: list[tuple[float, float]], optimise: bool, client: httpx.Client | None = None) -> dict:
    """points: [(lat,lng), ...] starting with the origin. Uses OSRM /trip when optimising the order."""
    if len(points) < 2:
        raise GeoError("Need at least two points")
    coords = ";".join(f"{lng:.6f},{lat:.6f}" for lat, lng in points)
    base = settings().osrm_url.rstrip("/")
    url = f"{base}/trip/v1/driving/{coords}?source=first&roundtrip=false&destination=any&overview=full&geometries=geojson" if optimise and len(points) > 2 \
        else f"{base}/route/v1/driving/{coords}?overview=full&geometries=geojson"
    c = client or httpx.Client(timeout=20, headers={"User-Agent": settings().osm_user_agent})
    try:
        r = c.get(url)
    except httpx.HTTPError as e:
        raise GeoError(f"Routing service unreachable: {e.__class__.__name__}")
    j = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200 or j.get("code") != "Ok":
        raise GeoError(f"Routing failed: {j.get('message') or j.get('code') or r.status_code}")
    route = (j.get("trips") or j.get("routes"))[0]
    order = None
    if "waypoints" in j and optimise and len(points) > 2:
        order = [w["waypoint_index"] for w in j["waypoints"]]
    return {"distance_km": round(route["distance"] / 1000, 2), "duration_min": round(route["duration"] / 60), "geometry": route["geometry"],
            "legs": [{"distance_km": round(l["distance"] / 1000, 2), "duration_min": round(l["duration"] / 60)} for l in route.get("legs", [])],
            "waypoint_order": order, "engine": "osrm", "profile": "driving"}


def _place(a: dict) -> str | None:
    return a.get("village") or a.get("hamlet") or a.get("suburb") or a.get("neighbourhood") or a.get("town") or a.get("city") or a.get("municipality")


def _clean_district(d: str | None) -> str | None:
    """Nominatim returns 'Mysuru District' / 'Belagavi district'; the app stores just 'Mysuru' / 'Belagavi'."""
    if not d:
        return None
    return re.sub(r"\s+district\s*$", "", d.strip(), flags=re.IGNORECASE).strip() or None


def _with_language(out: dict) -> dict:
    from . import languages

    rec = languages.recommend(state=out.get("state"), iso=out.get("state_iso"), district=out.get("district"))
    out["language"] = rec
    # kept for older clients
    out["suggested_lang"] = rec["recommended"]["ui_lang"]
    out["regional_lang"] = rec["recommended"]["code"]
    out["lang_supported"] = rec["recommended"]["ui_translated"]
    return out


def nominatim_reverse(lat: float, lng: float, client: httpx.Client | None = None) -> dict:
    """OpenStreetMap Nominatim (free, no key). zoom=18 = building/street level, so Indian addresses come back with
    road, neighbourhood/locality, village/town, district, state and PIN code when OSM has them."""
    c = client or httpx.Client(timeout=12, headers={"User-Agent": settings().osm_user_agent})
    try:
        r = c.get(f"{settings().nominatim_url.rstrip('/')}/reverse", params={"lat": lat, "lon": lng, "format": "jsonv2", "zoom": 18, "addressdetails": 1, "accept-language": "en"})
    except httpx.HTTPError as e:
        raise GeoError(f"Place lookup unreachable: {e.__class__.__name__}")
    if r.status_code != 200:
        raise GeoError(f"Place lookup error {r.status_code}")
    j = r.json()
    a = j.get("address", {})
    road = a.get("road") or a.get("pedestrian") or a.get("footway") or a.get("residential")
    street = " ".join(x for x in [a.get("house_number"), road] if x) or None
    locality = a.get("neighbourhood") or a.get("suburb") or a.get("quarter") or a.get("borough") or a.get("hamlet")
    base = {"street": street, "locality": locality, "postcode": a.get("postcode"), "formatted": j.get("display_name"), "source": "nominatim", "approximate": False}
    if a.get("country_code") and a.get("country_code") != "in":
        return _with_language({**base, "village": _place(a), "district": None, "state": None, "state_iso": None, "country": a.get("country_code"),
                               "note": "This location is outside India."})
    return _with_language({**base, "village": _place(a), "district": _clean_district(a.get("state_district") or a.get("county") or a.get("district") or a.get("city_district") or a.get("borough")),
                           "state": a.get("state") or a.get("territory"), "state_iso": a.get("ISO3166-2-lvl4"), "country": a.get("country_code")})


def overpass_nearby(lat: float, lng: float, street_m: int = 400, place_m: int = 4000, client: httpx.Client | None = None) -> dict:
    """Named streets within ~400 m and villages / localities within ~4 km, from OpenStreetMap (Overpass, free, no key)."""
    q = (f'[out:json][timeout:15];(way["highway"]["name"](around:{street_m},{lat},{lng}););out tags 40;'
         f'(node["place"~"^(village|hamlet|town|suburb|neighbourhood|locality)$"]["name"](around:{place_m},{lat},{lng}););out 40;')
    c = client or httpx.Client(timeout=18, headers={"User-Agent": settings().osm_user_agent})
    try:
        r = c.post(settings().overpass_url, data={"data": q})
    except httpx.HTTPError as e:
        raise GeoError(f"Nearby places (Overpass) unreachable: {e.__class__.__name__}")
    if r.status_code != 200:
        raise GeoError(f"Nearby places (Overpass) error {r.status_code}")
    try:
        elements = r.json().get("elements", [])
    except (ValueError, StopIteration):
        raise GeoError("Nearby places (Overpass) returned an unusable response")
    streets: list[str] = []
    places: list[dict] = []
    for e in elements:
        t = e.get("tags") or {}
        n = t.get("name:en") or t.get("name")
        if not n:
            continue
        if e.get("type") == "way" and n not in streets:
            streets.append(n)
        elif e.get("type") == "node" and "lat" in e and n not in [p["name"] for p in places]:
            places.append({"name": n, "kind": t.get("place"), "distance_km": round(haversine_km(lat, lng, e["lat"], e["lon"]), 2), "lat": e["lat"], "lng": e["lon"]})
    places.sort(key=lambda p: p["distance_km"])
    return {"streets": streets[:12], "places": places[:12]}


def offline_reverse(lat: float, lng: float) -> dict:
    """Used only when the place service is unreachable. Nearest known town (within 60 km) else nearest state capital — approximate."""
    from . import languages

    cat = languages.catalogue()
    best = min(cat["gazetteer"], key=lambda p: haversine_km(lat, lng, p["lat"], p["lng"]))
    d = haversine_km(lat, lng, best["lat"], best["lng"])
    if d <= 60:
        # the village/street is NOT known offline: only the district/state of the nearest listed town (never shown as the place)
        out = {"village": None, "district": best["district"], "state": best["state"], "state_iso": None}
    else:
        reg = languages.nearest_region(lat, lng)
        out = {"village": None, "district": None, "state": reg["name"], "state_iso": None}
    return _with_language({**out, "country": "in", "source": "offline gazetteer", "approximate": True,
                           "note": f"Place service unreachable: street and village unknown. Coordinates are real; about {round(d)} km from {best['name']} (built-in list). Search by name or pick on the map."})


def nominatim_search(q: str, client: httpx.Client | None = None, limit: int = 8) -> list[dict]:
    c = client or httpx.Client(timeout=12, headers={"User-Agent": settings().osm_user_agent})
    try:
        r = c.get(f"{settings().nominatim_url.rstrip('/')}/search", params={"q": q, "format": "jsonv2", "countrycodes": "in", "addressdetails": 1, "limit": limit, "accept-language": "en"})
    except httpx.HTTPError as e:
        raise GeoError(f"Place search unreachable: {e.__class__.__name__}")
    if r.status_code != 200:
        raise GeoError(f"Place search error {r.status_code}")
    out = []
    for it in r.json():
        a = it.get("address", {})
        out.append({"name": it.get("name") or (it.get("display_name") or "").split(",")[0], "display": it.get("display_name"), "lat": float(it["lat"]), "lng": float(it["lon"]),
                    "kind": it.get("addresstype") or it.get("type"), "village": _place(a), "district": _clean_district(a.get("state_district") or a.get("county") or a.get("district")),
                    "state": a.get("state") or a.get("territory"), "state_iso": a.get("ISO3166-2-lvl4"), "source": "nominatim"})
    return out


def nominatim_facilities(lat: float, lng: float, radius_m: int, limit: int = 50, client: httpx.Client | None = None) -> list[dict]:
    """Fallback when the Overpass facility directory is unreachable: Nominatim bounded search for hospitals and
    clinics (the same OpenStreetMap data, coarser tagging). Same output shape as overpass_facilities."""
    d = radius_m / 111000
    box = f"{lng - d * 1.3},{lat + d},{lng + d * 1.3},{lat - d}"  # left, top, right, bottom
    c = client or httpx.Client(timeout=15, headers={"User-Agent": settings().osm_user_agent})
    out: dict[str, dict] = {}
    for q in ("hospital", "clinic"):
        try:
            r = c.get(f"{settings().nominatim_url.rstrip('/')}/search",
                      params={"q": q, "format": "jsonv2", "viewbox": box, "bounded": "1", "limit": limit, "extratags": "1", "accept-language": "en"})
        except httpx.HTTPError as e:
            raise GeoError(f"Facility fallback (Nominatim) unreachable: {e.__class__.__name__}")
        if r.status_code != 200:
            raise GeoError(f"Facility fallback (Nominatim) error {r.status_code}")
        try:
            items = r.json()
        except (ValueError, StopIteration):
            raise GeoError("Facility fallback (Nominatim) returned an unusable response")
        for it in items:
            if (it.get("category") or it.get("class")) != "amenity" or it.get("type") not in ("hospital", "clinic", "doctors", "health_post"):
                continue
            oid = f"{'N' if it.get('osm_type') == 'node' else 'W'}{it['osm_id']}"
            if oid in out:
                continue
            extra = it.get("extratags") or {}
            name = it.get("name") or (it.get("display_name") or "").split(",")[0]
            out[oid] = {"osm_id": oid, "name": name, "kind": _kind({"name": name, "amenity": it["type"], "healthcare": extra.get("healthcare")}),
                        "lat": float(it["lat"]), "lng": float(it["lon"]), "phone": extra.get("phone") or extra.get("contact:phone")}
    return list(out.values())


def offline_search(q: str, limit: int = 8) -> list[dict]:
    from . import languages

    n = languages._norm(q)
    if not n:
        return []
    cat = languages.catalogue()
    hits = []
    for p in cat["gazetteer"]:
        if languages._norm(p["name"]).startswith(n) or n in languages._norm(p["name"]):
            hits.append({"name": p["name"], "display": f"{p['name']}, {p['district'] + ', ' if p['district'] else ''}{p['state']}", "lat": p["lat"], "lng": p["lng"],
                         "kind": p["kind"], "village": p["name"], "district": p["district"], "state": p["state"], "state_iso": None, "source": "offline gazetteer"})
    for r in cat["regions"]:
        if n in languages._norm(r["name"]) or any(n in languages._norm(a) for a in r["aliases"]):
            hits.append({"name": r["name"], "display": f"{r['name']} ({'state' if r['type'] == 'state' else 'union territory'})", "lat": r["lat"], "lng": r["lng"],
                         "kind": "state", "village": None, "district": None, "state": r["name"], "state_iso": r["iso"][0], "source": "offline gazetteer"})
    return hits[:limit]


def straight_line_route(points: list[tuple[float, float]], optimise: bool, kmh: float = 25.0) -> dict:
    """Fallback when the road router is unreachable: nearest-neighbour order, straight-line distance x1.3 road factor. Clearly labelled."""
    origin, rest = points[0], list(enumerate(points[1:]))
    order, cur, legs = [], origin, []
    while rest:
        i = min(range(len(rest)), key=lambda k: haversine_km(cur[0], cur[1], rest[k][1][0], rest[k][1][1])) if optimise else 0
        idx, pt = rest.pop(i)
        d = haversine_km(cur[0], cur[1], pt[0], pt[1]) * 1.3
        legs.append({"distance_km": round(d, 2), "duration_min": round(d / kmh * 60)})
        order.append(idx)
        cur = pt
    pos = [0] * len(order)
    for rank, idx in enumerate(order):
        pos[idx] = rank + 1
    coords = [[origin[1], origin[0]]] + [[points[1 + i][1], points[1 + i][0]] for i in order]
    total = sum(l["distance_km"] for l in legs)
    return {"distance_km": round(total, 2), "duration_min": round(total / kmh * 60), "geometry": {"type": "LineString", "coordinates": coords}, "legs": legs,
            "waypoint_order": [0] + pos, "engine": "straight-line estimate", "profile": f"estimate at {kmh:.0f} km/h, straight line x1.3"}
