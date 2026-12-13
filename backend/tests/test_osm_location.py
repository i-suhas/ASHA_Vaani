"""v3.3: key-free OpenStreetMap location (mocked HTTP: OSM hosts are blocked on the build machine)."""
import httpx
import pytest

from conftest import H
from app.services import geo
from app.services.geo import GeoError

NOM = {"display_name": "12, MG Road, Ward 4, Hosahalli, Mysuru, Karnataka, 570001, India",
       "address": {"house_number": "12", "road": "MG Road", "neighbourhood": "Ward 4", "village": "Hosahalli", "state_district": "Mysuru",
                   "state": "Karnataka", "ISO3166-2-lvl4": "IN-KA", "postcode": "570001", "country_code": "in"}}
OVP = {"elements": [
    {"type": "way", "id": 1, "tags": {"highway": "residential", "name": "MG Road"}},
    {"type": "way", "id": 2, "tags": {"highway": "residential", "name": "Temple Street"}},
    {"type": "way", "id": 3, "tags": {"highway": "residential", "name": "MG Road"}},
    {"type": "node", "id": 4, "lat": 12.32, "lon": 76.66, "tags": {"place": "village", "name": "Kalludi"}},
    {"type": "node", "id": 5, "lat": 12.301, "lon": 76.651, "tags": {"place": "neighbourhood", "name": "Ward 4"}}]}


def mock(h):
    return httpx.Client(transport=httpx.MockTransport(h))


def test_nominatim_street_level_with_pin():
    seen = {}

    def h(req):
        seen["q"] = str(req.url)
        return httpx.Response(200, json=NOM)

    r = geo.nominatim_reverse(12.3, 76.65, client=mock(h))
    assert "zoom=18" in seen["q"] and "key=" not in seen["q"]
    assert (r["street"], r["locality"], r["village"], r["district"], r["state"], r["postcode"]) == ("12 MG Road", "Ward 4", "Hosahalli", "Mysuru", "Karnataka", "570001")
    assert r["language"]["recommended"]["code"] == "kn"


def test_overpass_nearby_streets_and_places_sorted():
    r = geo.overpass_nearby(12.3, 76.65, client=mock(lambda req: httpx.Response(200, json=OVP)))
    assert r["streets"] == ["MG Road", "Temple Street"]
    assert [p["name"] for p in r["places"]] == ["Ward 4", "Kalludi"]


@pytest.mark.parametrize("resp", [httpx.Response(503), httpx.Response(429)])
def test_osm_failures_raise(resp):
    with pytest.raises(GeoError):
        geo.nominatim_reverse(12.3, 76.65, client=mock(lambda req: resp))
    with pytest.raises(GeoError):
        geo.overpass_nearby(12.3, 76.65, client=mock(lambda req: resp))


def test_endpoints_live_and_offline(client, world, monkeypatch):
    from app.routers import geo as rg

    monkeypatch.setattr(rg, "nominatim_reverse", lambda lat, lng: geo.nominatim_reverse(lat, lng, client=mock(lambda req: httpx.Response(200, json=NOM))))
    monkeypatch.setattr(rg, "overpass_nearby", lambda lat, lng: geo.overpass_nearby(lat, lng, client=mock(lambda req: httpx.Response(200, json=OVP))))
    j = client.get("/api/geo/reverse", headers=H(world.asha), params={"lat": 12.3, "lng": 76.65}).json()
    assert j["live"] and j["postcode"] == "570001" and j["street"] == "12 MG Road"
    n = client.get("/api/geo/nearby-areas", headers=H(world.asha), params={"lat": 12.3, "lng": 76.65}).json()
    assert n["live"] and n["streets"][0] == "MG Road" and n["areas"] == ["Ward 4", "Kalludi"]
    assert [v["name"] for v in n["service_area"]] == [world.va["name"]]

    def boom(*a, **k):
        raise GeoError("Place lookup unreachable: ConnectError")

    monkeypatch.setattr(rg, "nominatim_reverse", boom)
    monkeypatch.setattr(rg, "overpass_nearby", boom)
    j = client.get("/api/geo/reverse", headers=H(world.asha), params={"lat": 12.3, "lng": 76.65}).json()
    assert j["live"] is False and j["approximate"] is True and "unreachable" in j["warning"]
    n = client.get("/api/geo/nearby-areas", headers=H(world.asha), params={"lat": 12.3, "lng": 76.65}).json()
    assert n["live"] is False and n["streets"] == [] and n["service_area"]  # assigned area still shown from the DB
    st = client.get("/api/geo/status", headers=H(world.asha)).json()
    assert st["provider"] == "openstreetmap" and st["api_key_needed"] is False
