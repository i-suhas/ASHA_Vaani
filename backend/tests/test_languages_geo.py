"""India-wide language recommendation, place search, reverse geocoding fallback, tile proxy and route fallback.
External OSM services are mocked or forced to fail: these tests prove our handling, not that the live services respond."""
import httpx
import pytest

from app.services import languages as L
from app.services.geo import GeoError, nominatim_reverse, nominatim_search, offline_reverse, offline_search, straight_line_route

from conftest import H


def test_catalogue_covers_all_states_and_uts():
    c = L.catalogue()
    codes = {l["code"] for l in c["languages"]}
    assert {"hi", "kn", "te", "ta", "ml", "mr", "bn", "gu", "pa", "or", "as", "ur", "kok", "ne", "ks", "sd", "sa", "mai", "mni", "brx", "sat", "doi", "en"} == codes
    assert len([r for r in c["regions"] if r["type"] == "state"]) == 28
    assert len([r for r in c["regions"] if r["type"] == "ut"]) == 8
    for r in c["regions"]:
        assert r["languages"], r["name"]
        assert set(r["languages"]) <= codes


@pytest.mark.parametrize("state,first", [("Karnataka", "kn-IN"), ("Tamil Nadu", "ta-IN"), ("Kerala", "ml-IN"), ("West Bengal", "bn-IN"), ("Odisha", "or-IN"),
                                         ("Orissa", "or-IN"), ("Gujarat", "gu-IN"), ("Punjab", "pa-IN"), ("Assam", "as-IN"), ("Goa", "kok-IN"), ("Sikkim", "ne-IN"),
                                         ("Manipur", "mni-IN"), ("Uttar Pradesh", "hi-IN"), ("National Capital Territory of Delhi", "hi-IN"), ("Pondicherry", "ta-IN"),
                                         ("Jammu and Kashmir", "ur-IN"), ("Telangana", "te-IN"), ("Maharashtra", "mr-IN")])
def test_location_recommendation_per_state(state, first):
    r = L.recommend(state=state)
    assert r["recommended"]["locale"] == first
    assert r["recommended"]["source"] == "location" and state.split()[0] in r["recommended"]["reason"] or r["region"]


def test_iso_code_and_district_overrides():
    assert L.recommend(iso="IN-KA")["recommended"]["locale"] == "kn-IN"
    assert L.recommend(iso="IN-TG")["recommended"]["locale"] == "te-IN"
    dj = L.recommend(state="West Bengal", district="Darjeeling")
    assert dj["recommended"]["locale"] == "ne-IN" and "Darjeeling" in dj["recommended"]["reason"]
    bel = [o["code"] for o in L.recommend(state="Karnataka", district="Belagavi")["options"]][:2]
    assert bel == ["kn", "mr"]
    jam = L.recommend(state="Jammu and Kashmir", district="Jammu district")
    assert jam["recommended"]["code"] == "doi"
    # multilingual regions return several regional languages in order
    ka = [o for o in L.recommend(state="Karnataka")["options"] if o["source"] == "location"]
    assert len(ka) >= 5


def test_recommendation_order_explicit_location_browser_popular_english():
    r = L.recommend(explicit="ta-IN", state="Karnataka", browser=["bn-IN", "en-US"])
    srcs = [o["source"] for o in r["options"]]
    assert r["recommended"]["locale"] == "ta-IN" and srcs[0] == "explicit"
    assert srcs.index("location") < srcs.index("browser") < srcs.index("popular")
    assert r["options"][-1]["code"] == "en" or any(o["code"] == "en" for o in r["options"])
    # nothing known → popular, Hindi first, English always present
    r = L.recommend()
    assert r["recommended"]["source"] == "popular" and any(o["code"] == "en" for o in r["options"])
    # browser beats popular when no location
    assert L.recommend(browser=["gu-IN"])["recommended"]["locale"] == "gu-IN"


def test_custom_locale_and_honest_translation_flags():
    assert L.valid_locale("kn-IN") and L.valid_locale("sat-Olck-IN") and not L.valid_locale("not a locale!")
    assert L.canonical_locale("kn_in") == "kn-IN"
    r = L.recommend(explicit="ta-IN")
    assert r["recommended"]["ui_lang"] == "en" and r["recommended"]["ui_translated"] is False  # no Tamil screens yet: say so
    k = L.recommend(explicit="kn-IN")["recommended"]
    assert k["ui_lang"] == "kn" and k["ui_translated"] is True
    x = L.recommend(explicit="fr-CA")["recommended"]
    assert x["locale"] == "fr-CA" and x["ui_lang"] == "en"


def test_language_endpoints(client):
    c = client.get("/api/languages/catalogue").json()
    assert len(c["languages"]) == 23 and len(c["regions"]) == 36
    r = client.get("/api/languages/recommend", params={"state": "Karnataka", "district": "Mysuru", "browser": "en-GB,hi"}).json()
    assert r["recommended"]["locale"] == "kn-IN" and "Mysuru" in r["recommended"]["reason"]


def test_user_locale_preference_persists(client, world):
    tok = world.asha
    r = client.patch("/api/auth/me", headers=H(tok), json={"preferred_locale": "kn_IN"})
    assert r.status_code == 200 and r.json()["preferred_locale"] == "kn-IN"
    assert client.get("/api/auth/me", headers=H(tok)).json()["preferred_locale"] == "kn-IN"
    assert client.patch("/api/auth/me", headers=H(tok), json={"preferred_locale": "bad tag!!"}).status_code == 422
    assert client.patch("/api/auth/me", headers=H(tok), json={"preferred_locale": "auto"}).json()["preferred_locale"] is None


def test_reverse_geocode_mysuru_mock():
    body = {"address": {"village": "Hosahalli", "county": "Mysuru", "state": "Karnataka", "ISO3166-2-lvl4": "IN-KA", "country_code": "in"}}
    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body)))
    out = nominatim_reverse(12.3, 76.6, c)
    assert out["state"] == "Karnataka" and out["district"] == "Mysuru" and out["village"] == "Hosahalli"
    assert out["language"]["recommended"]["locale"] == "kn-IN" and out["approximate"] is False


def test_reverse_outside_india():
    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"address": {"city": "Colombo", "country_code": "lk"}})))
    out = nominatim_reverse(6.9, 79.8, c)
    assert out["state"] is None and "outside India" in out["note"]


def test_offline_reverse_and_search_are_labelled_approximate():
    o = offline_reverse(12.30, 76.64)
    assert o["state"] == "Karnataka" and o["approximate"] is True and o["language"]["recommended"]["code"] == "kn"
    # v3.3: offline, the village is unknown and is never filled with the nearest town's name; the town is only a hint in the note
    assert o["village"] is None and o["district"] == "Mysuru" and "Mysuru" in o["note"] and "unknown" in o["note"]
    hits = offline_search("Mysu")
    assert hits and hits[0]["name"] == "Mysuru" and hits[0]["source"] == "offline gazetteer"
    assert any(h["kind"] == "state" for h in offline_search("Kerala"))


def test_place_search_parses_nominatim_and_restricts_to_india():
    seen = {}

    def handler(req):
        seen["q"] = dict(req.url.params)
        return httpx.Response(200, json=[{"name": "Mysuru", "display_name": "Mysuru, Mysuru district, Karnataka, India", "lat": "12.30", "lon": "76.64",
                                          "addresstype": "city", "address": {"city": "Mysuru", "state_district": "Mysuru district", "state": "Karnataka"}}])
    out = nominatim_search("Mysuru", httpx.Client(transport=httpx.MockTransport(handler)))
    assert seen["q"]["countrycodes"] == "in" and out[0]["state"] == "Karnataka" and out[0]["lat"] == 12.30


def test_search_endpoint_falls_back_offline(client, world, monkeypatch):
    from app.routers import geo

    monkeypatch.setattr(geo, "nominatim_search", lambda q: (_ for _ in ()).throw(GeoError("Place search unreachable: ConnectError")))
    tok = world.asha
    r = client.get("/api/geo/search", headers=H(tok), params={"q": "Mysuru"})
    assert r.status_code == 200 and r.json()["places"][0]["name"] == "Mysuru" and "built-in list" in r.json()["warning"]
    assert client.get("/api/geo/search", params={"q": "Mysuru"}).status_code == 401


def test_reverse_endpoint_falls_back_offline(client, world, monkeypatch):
    from app.routers import geo

    monkeypatch.setattr(geo, "nominatim_reverse", lambda *a: (_ for _ in ()).throw(GeoError("Place lookup unreachable: ConnectError")))
    tok = world.asha
    r = client.get("/api/geo/reverse", headers=H(tok), params={"lat": 12.31, "lng": 76.62}).json()
    assert r["approximate"] and r["state"] == "Karnataka" and r["warning"]


def test_straight_line_route_orders_nearest_first():
    r = straight_line_route([(12.30, 76.60), (12.40, 76.60), (12.31, 76.60), (12.35, 76.60)], True)
    assert r["waypoint_order"] == [0, 3, 1, 2]
    assert r["engine"] == "straight-line estimate" and len(r["legs"]) == 3


def test_tile_proxy_caches(client, monkeypatch, tmp_path):
    from app.config import settings
    from app.routers import geo

    png = b"\x89PNG\r\n\x1a\n" + b"0" * 50
    calls = []

    class Fake:
        def get(self, url):
            calls.append(url)
            return httpx.Response(200, content=png, headers={"content-type": "image/png"})
    monkeypatch.setattr(geo, "_tile_client", lambda: Fake())
    monkeypatch.setattr(settings(), "tile_cache_dir", str(tmp_path))
    r1 = client.get("/api/tiles/5/22/14.png")
    r2 = client.get("/api/tiles/5/22/14.png")
    assert r1.status_code == r2.status_code == 200 and r1.content == png
    assert r1.headers["x-tile-source"] == "upstream" and r2.headers["x-tile-source"] == "cache" and len(calls) == 1
    assert "max-age" in r2.headers["cache-control"]
    assert client.get("/api/tiles/5/99/14.png").status_code == 404


def test_tile_proxy_failure_is_502(client, monkeypatch, tmp_path):
    from app.config import settings
    from app.routers import geo

    class Down:
        def get(self, url):
            raise httpx.ConnectError("down")
    monkeypatch.setattr(geo, "_tile_client", lambda: Down())
    monkeypatch.setattr(settings(), "tile_cache_dir", str(tmp_path))
    assert client.get("/api/tiles/6/45/28.png").status_code == 502
