import 'leaflet/dist/leaflet.css';
import L from 'leaflet';
import { Hand, Home, LocateFixed, MapPin, Route as RouteIcon, Search, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { cx } from '../../components/ui';
import { API_BASE, ApiError, get, post, type Facility } from '../api';
import { GAZETTEER, REGIONS } from '../languages';
import { getPosition, lastKnownPosition, LocationError } from '../device';
import { L as tr } from '../i18n';
import { errText, go, refreshAll, setPlace, setVoiceRoute, toast, useStore, type Position } from '../store';
import type { Place } from '../languages';
import { ago, Card, Empty, Notice, Page } from '../ui/kit';
import { placeFor } from '../ui/LocationLanguage';

const KIND: Record<string, string> = { sub_centre: 'Sub-centre', phc: 'PHC', chc: 'CHC', district_hospital: 'District hospital', hospital: 'Hospital', clinic: 'Clinic', anganwadi: 'Anganwadi', other: 'Health facility' };

/* Household status colours + labels (the v4 area-map model): a house is red/amber when a recent visit flagged risk,
   "due" when a visit is scheduled today or overdue, "gap" when nobody visited in 30 days. */
const STATUS_COLOR: Record<string, string> = { red: '#c1121f', amber: '#b45a00', due: '#14a89a', ok: '#0b7a3e', gap: '#6b7a7d', none: '#d3d9d9' };
const STATUS_L: Record<string, Record<string, string>> = {
  red: { en: 'Red flag', hi: 'लाल संकेत', kn: 'ಕೆಂಪು ಸೂಚನೆ', mr: 'लाल संकेत', te: 'ఎరుపు సూచన' },
  amber: { en: 'Amber flag', hi: 'पीला संकेत', kn: 'ಹಳದಿ ಸೂಚನೆ', mr: 'पिवळा संकेत', te: 'పసుపు సూచన' },
  due: { en: 'Visit planned', hi: 'भेंट तय है', kn: 'ಭೇಟಿ ಯೋಜಿತೆ', mr: 'भेट नियोजित', te: 'సందర్శన ప్రణాళిక' },
  ok: { en: 'Visited recently', hi: 'हाल में भेंट हुई', kn: 'ಇತ್ತೀಚೆಗೆ ಭೇಟಿ', mr: 'अलीकडे भेट', te: 'ఇటీవల సందర్శించారు' },
  gap: { en: 'No visit in 30 days', hi: '30 दिन से भेंट नहीं', kn: '30 ದಿನ ಭೇಟಿ ಇಲ್ಲ', mr: '30 दिवसांत भेट नाही', te: '30 రోజులుగా సందర్శన లేదు' },
  none: { en: 'Other household', hi: 'अन्य घर', kn: 'ಇತರ ಮನೆ', mr: 'इतर घर', te: 'ఇతర ఇల్లు' },
};

export default function MapScreen() {
  const { lang, households, villages, online, place, appointments, patients, user } = useStore();
  const voiceRoute = useStore((s) => s.voiceRoute);
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const layers = useRef<{ me?: L.LayerGroup; fac?: L.LayerGroup; hh?: L.LayerGroup; route?: L.GeoJSON }>({});
  const [origin, setOrigin] = useState<Position | null>(null);
  const [facilities, setFacilities] = useState<Facility[]>([]);
  const [facWarn, setFacWarn] = useState<string | null>(null);
  const [radius, setRadius] = useState(15);
  const [busy, setBusy] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  const [pin, setPin] = useState<Place | null>(null);
  const [sel, setSel] = useState<Set<string>>(new Set());
  const [route, setRoute] = useState<{ distance_km: number; duration_min: number; skipped: any[]; stops: any[]; engine: string; order_basis?: string; warning: string | null; legs: any[] } | null>(null);
  const [q, setQ] = useState('');
  const [hits, setHits] = useState<{ name: string; display: string; lat: number; lng: number; kind: string; verified?: boolean; facility?: boolean; state?: string | null; district?: string | null; village?: string | null; source?: string }[]>([]);
  const [searchWarn, setSearchWarn] = useState<string | null>(null);
  const [tileErr, setTileErr] = useState(0);
  const [saveFor, setSaveFor] = useState('');
  const unlocated = households.filter((h) => !h.location);
  const located = households.filter((h) => h.location);
  // Houses with a visit due today or overdue (from the synced appointment list) — the "plan today's visits" shortcut.
  const dueHouseholds = (() => {
    const todayStr = new Date().toLocaleDateString('en-CA');
    const hhByPatient = new Map(patients.map((p) => [p.id, p.household_id]));
    const ids = new Set<string>();
    appointments.filter((a) => a.status === 'scheduled' && a.due_date <= todayStr).forEach((a) => { const hid = hhByPatient.get(a.patient_id); if (hid) ids.add(hid); });
    return located.filter((h) => ids.has(h.id)).map((h) => h.id);
  })();

  // A route planned by voice ("plan my visits for today"): start there, select its stops and draw it.
  useEffect(() => {
    if (!voiceRoute || !map.current) return;
    const o: Position = { lat: voiceRoute.origin.lat, lng: voiceRoute.origin.lng, accuracy_m: null, at: new Date().toISOString(), source: 'gps' };
    setOrigin(o);
    setSel(new Set(voiceRoute.household_ids));
    setVoiceRoute(null);
    void planWith(voiceRoute.household_ids, o);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [voiceRoute]);

  useEffect(() => {
    if (!el.current || map.current) return;
    const m = L.map(el.current, { zoomControl: true, attributionControl: true, preferCanvas: true });
    // Same-origin tile proxy (backend caches tiles; the service worker keeps tiles you have viewed for offline use).
    const tiles = L.tileLayer(`${API_BASE}/api/tiles/{z}/{x}/{y}.png`, { maxZoom: 19, attribution: 'Map data © OpenStreetMap contributors · Wikimedia maps' })
      .on('tileerror', () => setTileErr((n) => n + 1))
      .on('tileload', () => setTileErr(0))
      .addTo(m);
    void tiles;
    L.control.scale({ imperial: false }).addTo(m);
    const v = villages.find((x) => x.lat != null);
    if (located.length) m.fitBounds(L.latLngBounds(located.map((h) => [h.location!.lat, h.location!.lng])).pad(0.3));
    else if (v) m.setView([v.lat!, v.lng!], 13);
    else if (place?.lat != null) m.setView([place.lat, place.lng!], 12);
    else m.setView([22.5, 79], 5); // whole-India view until a real location is known
    map.current = m;
    void lastKnownPosition().then((p) => p && setOrigin(p));
    return () => {
      m.remove();
      map.current = null;
    };
  }, []);

  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const onClick = (e: L.LeafletMouseEvent) => {
      if (!picking) return;
      const at = new Date().toISOString();
      setOrigin({ lat: e.latlng.lat, lng: e.latlng.lng, accuracy_m: null, at, source: 'manual' });
      setPicking(false);
      void describe(e.latlng.lat, e.latlng.lng, 'map', null, at);
    };
    m.on('click', onClick);
    el.current!.style.cursor = picking ? 'crosshair' : '';
    return () => void m.off('click', onClick);
  }, [picking]);

  // my position
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    layers.current.me?.remove();
    if (!origin) return;
    const g = L.layerGroup().addTo(m);
    // familiar "blue dot": accuracy circle + dot (a picked point is shown as a teal pin-dot instead)
    if (origin.accuracy_m) L.circle([origin.lat, origin.lng], { radius: origin.accuracy_m, color: '#1a73e8', weight: 1, fillColor: '#1a73e8', fillOpacity: 0.12 }).addTo(g);
    L.circleMarker([origin.lat, origin.lng], { radius: 9, color: '#fff', weight: 3, fillColor: origin.source === 'manual' ? '#095e59' : '#1a73e8', fillOpacity: 1 })
      .bindTooltip(origin.source === 'manual' ? 'Chosen on map' : `You (${origin.source}, ±${origin.accuracy_m} m)`).addTo(g);
    layers.current.me = g;
    m.setView([origin.lat, origin.lng], Math.max(m.getZoom(), 13));
  }, [origin]);

  // households: status-coloured dots, numbered when part of the planned route; admins see an aggregated,
  // name-hidden view per village (the same privacy model as the v4 supervisor map)
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    layers.current.hh?.remove();
    const g = L.layerGroup().addTo(m);
    if (user?.role === 'admin') {
      const clusters = new Map<string, { lat: number; lng: number; n: number; flagged: number; gap: number; name: string }>();
      located.forEach((h) => {
        const key = h.village ?? '?';
        const c = clusters.get(key) ?? { lat: 0, lng: 0, n: 0, flagged: 0, gap: 0, name: h.village ?? 'Village' };
        if (h.location) { c.lat += h.location.lat; c.lng += h.location.lng; c.n++; if (h.status === 'red' || h.status === 'amber') c.flagged++; if (h.status === 'gap') c.gap++; }
        clusters.set(key, c);
      });
      for (const c of clusters.values()) if (c.n) {
        L.circle([c.lat / c.n, c.lng / c.n], { radius: 500 + c.n * 150, color: c.flagged ? STATUS_COLOR.amber : STATUS_COLOR.ok, fillOpacity: 0.25, weight: 2 })
          .bindPopup(`<b>${escapeHtml(c.name)}</b><br>${c.n} tracked households · ${c.flagged} flagged · ${c.gap} coverage gap(s)<br><i>Aggregated view — names hidden for supervisors</i>`)
          .addTo(g);
      }
    } else {
      const orderOf = new Map<string, number>((route?.stops ?? []).filter((s: any) => s.household_id).map((s: any) => [s.household_id, s.order]));
      located.forEach((h) => {
        const st = h.status ?? 'none';
        const order = orderOf.get(h.id);
        const color = STATUS_COLOR[st] ?? STATUS_COLOR.none;
        const icon = L.divIcon({
          className: '',
          html: order
            ? `<div style="background:${color};color:#fff;border:2px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.35);display:flex;align-items:center;justify-content:center;width:28px;height:28px;border-radius:50%;font:700 12px/1 system-ui">${order}</div>`
            : `<div style="background:${st === 'gap' ? 'transparent' : color};border:2.5px solid ${color};box-shadow:0 0 0 2px #fff;width:14px;height:14px;border-radius:50%"></div>`,
          iconSize: order ? [28, 28] : [14, 14],
          iconAnchor: order ? [14, 14] : [7, 7],
        });
        const rows = (h.members ?? []).map((p) => `<div style="margin:2px 0"><a href="#" data-pid="${p.id}" style="color:#095e59;font-weight:700;text-decoration:underline">${escapeHtml(p.name)}</a>${p.relation ? ` <span style="color:#6b7a7d">(${escapeHtml(p.relation)})</span>` : ''}</div>`).join('');
        L.marker([h.location!.lat, h.location!.lng], { icon, zIndexOffset: order ? 500 : 0, title: h.head_name, keyboard: true })
          .bindPopup(`<b>${escapeHtml(h.head_name)}${h.house_no ? ' · ' + escapeHtml(h.house_no) : ''}</b><br>${STATUS_L[st]?.[lang] ?? ''}${rows ? `<div style="margin-top:6px;border-top:1px solid #e4e4e4;padding-top:4px">${rows}</div>` : ''}`, { maxWidth: 240 })
          .on('popupopen', (e) => {
            e.popup.getElement()?.querySelectorAll('a[data-pid]').forEach((a) =>
              a.addEventListener('click', (ev) => { ev.preventDefault(); go('person', (a as HTMLElement).dataset.pid!); }));
          })
          .addTo(g);
      });
    }
    layers.current.hh = g;
  }, [households, route, patients, lang, user]);

  // facilities
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    layers.current.fac?.remove();
    const g = L.layerGroup().addTo(m);
    facilities.forEach((f) =>
      L.circleMarker([f.lat, f.lng], { radius: 7, color: f.verified ? '#0b7a3e' : '#b45a00', weight: 3, fillColor: '#fff', fillOpacity: 1 })
        .bindPopup(`<b>${escapeHtml(f.name)}</b><br>${KIND[f.kind] ?? f.kind} · ${f.distance_km} km<br>${f.verified ? '<b style="color:#0b7a3e">✓ Verified by administrator</b>' : 'OpenStreetMap — <b>not verified</b>'}`)
        .addTo(g),
    );
    layers.current.fac = g;
  }, [facilities]);

  async function describe(lat: number, lng: number, source: 'gps' | 'map', acc: number | null, at: string) {
    setPin({ village: null, district: null, state: null, lat, lng, source, at, accuracy_m: acc, note: 'Finding the address…' });
    try { setPin(await placeFor(lat, lng, source, acc, at)); } catch (e) { setPin((p) => p && { ...p, note: errText(e) }); }
  }

  async function locate() {
    setBusy('gps');
    try {
      const p = await getPosition({ highAccuracy: true, timeoutMs: 20000 });
      setOrigin(p);
      void describe(p.lat, p.lng, 'gps', p.accuracy_m, p.at);
    } catch (e) {
      toast(e instanceof LocationError ? e.message : String(e), 'warn', 6000);
    } finally {
      setBusy(null);
    }
  }

  async function findFacilities() {
    if (!origin) return;
    setBusy('fac');
    try {
      const r = await get<{ facilities: Facility[]; warning: string | null }>('/api/facilities/nearby', { lat: origin.lat, lng: origin.lng, radius_km: radius });
      setFacilities(r.facilities);
      setFacWarn(r.warning);
      if (!r.facilities.length) toast(`No facilities found within ${radius} km.`, 'info');
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  async function planWith(ids: string[], from?: Position | null) {
    const o = from ?? origin;
    if (!o || !ids.length) return;
    setBusy('route');
    try {
      const r = await post<any>('/api/routes/plan', { origin: { lat: o.lat, lng: o.lng }, household_ids: ids, optimise: true, prioritise: true });
      layers.current.route?.remove();
      // the road line only; the numbered stops are drawn by the household layer itself (status-coloured, ordered)
      layers.current.route = L.geoJSON(r.geometry, { style: { color: '#095e59', weight: 5, opacity: 0.8 } }).addTo(map.current!);
      map.current!.fitBounds(layers.current.route.getBounds().pad(0.2));
      setRoute(r);
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error', 6000);
    } finally {
      setBusy(null);
    }
  }

  function plan() {
    void planWith([...sel]);
  }

  async function planToday() {
    if (!origin || !dueHouseholds.length) return;
    setSel(new Set(dueHouseholds));
    await planWith(dueHouseholds, origin);
  }

  async function searchPlaces(e?: React.FormEvent) {
    e?.preventDefault();
    const term = q.trim();
    if (term.length < 2) return;
    setSearchWarn(null);
    try {
      if (!online) throw new ApiError(0, 'offline');
      const r = await get<{ places: any[]; facilities: any[]; warning: string | null }>('/api/geo/search', { q: term });
      setHits([...r.facilities.map((f) => ({ ...f, display: `${f.verified ? 'Verified facility' : 'Facility (not verified)'}`, facility: true })), ...r.places]);
      setSearchWarn(r.warning ?? (r.places.length + r.facilities.length === 0 ? 'Nothing found in India with that name.' : null));
    } catch {
      const n = term.toLowerCase();
      setHits([
        ...GAZETTEER.filter((p) => p.name.toLowerCase().includes(n)).map((p) => ({ name: p.name, display: `${p.district ? p.district + ', ' : ''}${p.state}`, lat: p.lat, lng: p.lng, kind: p.kind, state: p.state, district: p.district, village: p.name, source: 'offline gazetteer' })),
        ...REGIONS.filter((r) => r.name.toLowerCase().includes(n)).map((r) => ({ name: r.name, display: 'State / UT', lat: r.lat, lng: r.lng, kind: 'state', state: r.name, source: 'offline gazetteer' })),
      ].slice(0, 8));
      setSearchWarn('Offline: matches from the built-in list of towns and states.');
    }
  }

  function goTo(h: (typeof hits)[number], asStart: boolean) {
    const zoom = h.kind === 'state' ? 7 : h.facility ? 16 : h.kind === 'district' || h.kind === 'state_district' ? 10 : 13;
    map.current?.setView([h.lat, h.lng], zoom);
    if (asStart) {
      setOrigin({ lat: h.lat, lng: h.lng, accuracy_m: null, at: new Date().toISOString(), source: 'manual' });
      if (!h.facility) setPlace({ village: h.village ?? (h.kind === 'state' ? null : h.name), district: h.district ?? null, state: h.state ?? null, lat: h.lat, lng: h.lng, source: 'search', approximate: h.source !== 'nominatim', at: new Date().toISOString() });
    }
    setHits([]);
  }

  async function saveHouse() {
    if (!origin || !saveFor) return;
    setBusy('save');
    try {
      await post(`/api/households/${saveFor}/location`, { lat: origin.lat, lng: origin.lng, accuracy_m: origin.accuracy_m, captured_at: origin.at, source: origin.source === 'gps' ? 'gps' : 'manual' });
      toast('House location saved.', 'ok');
      setSaveFor('');
      await refreshAll();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  return (
    <Page title={tr(lang, 'map')} sub="Your location is read only when you tap the button, and is not sent anywhere except to find facilities and routes.">
      {!online && <Notice tone="warn" className="mb-3">Offline: map tiles you have already viewed may still show. Facility search and routing need internet.</Notice>}
      {tileErr > 3 && <Notice tone="warn" className="mb-3">Map pictures could not load{online ? ' (tile server unreachable)' : ' (offline)'}. Markers, search results, facilities and routes still work; tiles you viewed before are kept on this phone.</Notice>}
      <div className="grid gap-4 lg:grid-cols-[1fr_360px]">
        <div className="card overflow-hidden">
          <div className="relative">
            <div ref={el} className="h-[calc(100dvh-230px)] min-h-[340px] w-full bg-wash lg:h-[70vh]" aria-label="Map" />
            {/* search bar floating on the map, like a familiar maps app */}
            <div className="absolute inset-x-2 top-2 z-[500] sm:left-14 sm:right-auto sm:w-[420px]">
              <form onSubmit={searchPlaces} className="flex items-center gap-1 rounded-full border border-rule bg-paper py-1 pl-4 pr-1 shadow-lift">
                <Search size={18} className="shrink-0 text-ink-mute" aria-hidden />
                <input className="min-w-0 flex-1 bg-transparent py-2 text-[1rem] outline-none" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search village, street, PIN or facility" aria-label="Search the map" data-testid="map-search" />
                {q && <button type="button" className="p-2 text-ink-mute" aria-label="Clear" onClick={() => (setQ(''), setHits([]), setSearchWarn(null))}><X size={18} /></button>}
                <button className="btn-primary !min-h-[40px] !rounded-full !px-3" type="submit" disabled={q.trim().length < 2} aria-label="Search"><Search size={18} /><span className="sr-only">Search</span></button>
              </form>
              {searchWarn && <p className="mt-1 rounded-lg bg-paper/95 px-3 py-1 text-cap text-ink-mute shadow">{searchWarn}</p>}
              {hits.length > 0 && (
                <ul className="mt-1 max-h-[45vh] divide-y divide-rule overflow-y-auto rounded-2xl border border-rule bg-paper p-1 shadow-lift scroll-thin" aria-label="Search results">
                  {hits.map((h, i) => (
                    <li key={i} className="flex items-center gap-2 p-2">
                      <button className="min-w-0 flex-1 text-left" onClick={() => goTo(h, false)}><b className="block truncate">{h.name}</b><span className="block truncate text-[0.8125rem] text-ink-mute">{h.display}</span></button>
                      <button className="btn-ghost !min-h-[40px] shrink-0" onClick={() => goTo(h, true)}>Start here</button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            {/* floating "my location" button */}
            <button className="absolute bottom-4 right-3 z-[500] flex h-14 w-14 items-center justify-center rounded-full border border-rule bg-paper text-[#1a73e8] shadow-lift"
              onClick={locate} disabled={busy === 'gps'} aria-label="Show my location" title="Show my location" data-testid="map-locate">
              {busy === 'gps' ? <span className="h-5 w-5 animate-spin rounded-full border-2 border-[#1a73e8] border-t-transparent" /> : <LocateFixed size={24} />}
            </button>
            {/* place card (bottom sheet) for the GPS fix or the picked point */}
            {pin && (
              <div className="absolute inset-x-2 bottom-2 z-[500] mr-16 rounded-2xl border border-rule bg-paper p-3 shadow-lift sm:right-auto sm:w-[380px]" data-testid="map-place-card">
                <div className="flex items-start gap-2">
                  <MapPin size={20} className="mt-0.5 shrink-0 text-[#1a73e8]" aria-hidden />
                  <div className="min-w-0 flex-1">
                    <p className="font-bold leading-tight">{[pin.street, pin.locality && pin.locality !== pin.village ? pin.locality : null].filter(Boolean).join(', ') || pin.village || (pin.note === 'Finding the address…' ? 'Finding the address…' : pin.live === false ? 'Place name unknown (offline)' : 'Unnamed place')}</p>
                    <p className="text-cap text-ink-soft">{[pin.village, pin.district, pin.state, pin.postcode].filter((x, i, a) => x && a.indexOf(x) === i).join(', ')}</p>
                    <p className="text-[0.75rem] text-ink-mute">{pin.source === 'gps' ? 'GPS' : 'Picked on map'}{pin.accuracy_m != null ? ` · ±${pin.accuracy_m} m` : ''} · {pin.lat!.toFixed(5)}, {pin.lng!.toFixed(5)}{pin.live === false ? ' · approximate (offline)' : pin.provider ? ' · OpenStreetMap' : ''}</p>
                    {pin.note && pin.note !== 'Finding the address…' && <p className="mt-1 text-[0.75rem] text-ink-soft">{pin.note}</p>}
                  </div>
                  <button className="p-1 text-ink-mute" aria-label="Close" onClick={() => setPin(null)}><X size={18} /></button>
                </div>
                <div className="mt-2 flex flex-wrap gap-2">
                  <button className="btn-primary !min-h-[40px]" data-testid="map-set-place" onClick={() => { setPlace(pin); toast('Saved as your current location.', 'ok'); }}>Use as my location</button>
                  <button className="btn-ghost !min-h-[40px]" onClick={() => void findFacilities()} disabled={busy === 'fac'}>Nearby health centres</button>
                </div>
              </div>
            )}
          </div>
          <p className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-[0.8125rem] text-ink-mute">
            {(() => {
              const counts = located.reduce<Record<string, number>>((m, h) => { const st = h.status ?? 'none'; m[st] = (m[st] ?? 0) + 1; return m; }, {});
              return Object.entries(STATUS_L).filter(([k]) => located.some((h) => (h.status ?? 'none') === k)).map(([k, l]) => (
                <span key={k} data-testid={`map-legend-${k}`}>
                  <span className="mr-1 inline-block h-3 w-3 rounded-full align-middle" style={{ background: k === 'gap' ? 'transparent' : STATUS_COLOR[k], border: `2.5px solid ${STATUS_COLOR[k]}` }} />
                  {l[lang] ?? l.en}{counts[k] ? ` (${counts[k]})` : ''}
                </span>
              ));
            })()}
            <span><span className="mr-1 inline-block h-3 w-3 rounded-full border-[3px] border-[#0b7a3e] align-middle" />Verified facility</span>
            <span><span className="mr-1 inline-block h-3 w-3 rounded-full border-[3px] border-[#b45a00] align-middle" />OpenStreetMap, not verified</span>
          </p>
        </div>
        <div className="space-y-4">
          <Card title="Start point">
            <p className="mb-2 text-cap">{origin ? `${origin.source === 'gps' ? 'GPS' : origin.source === 'cached' ? 'Last GPS fix' : 'Picked on map'} · ${origin.lat.toFixed(5)}, ${origin.lng.toFixed(5)}${origin.accuracy_m ? ` · ±${origin.accuracy_m} m` : ''} · ${ago(origin.at)}` : 'Not set.'}</p>
            <div className="flex flex-wrap gap-2">
              <button className="btn-primary" onClick={locate} disabled={busy === 'gps'}><LocateFixed size={18} /> {busy === 'gps' ? 'Finding…' : 'Use GPS'}</button>
              <button className={cx(picking ? 'btn-accent' : 'btn-ghost')} onClick={() => setPicking(!picking)}><Hand size={18} /> {picking ? 'Tap the map…' : 'Pick on map'}</button>
            </div>
          </Card>
          <Card title="Save a house location">
            {unlocated.length === 0 ? <Empty>All houses have a saved location.</Empty> : (
              <>
                <p className="mb-2 text-cap text-ink-mute">Stand at the house and use GPS, or pick the house on the map, then save it here.</p>
                <select className="input" value={saveFor} onChange={(e) => setSaveFor(e.target.value)} aria-label="House to save">
                  <option value="">Choose a house…</option>
                  {unlocated.map((h) => <option key={h.id} value={h.id}>{h.head_name}{h.house_no ? ` · ${h.house_no}` : ''}</option>)}
                </select>
                <button className="btn-primary mt-2 w-full" disabled={!origin || !saveFor || busy === 'save'} onClick={saveHouse}><Home size={18} /> Save start point as this house</button>
              </>
            )}
          </Card>
          <Card title="Nearby health facilities">
            <div className="flex items-center gap-2">
              <select className="input !w-auto" value={radius} onChange={(e) => setRadius(+e.target.value)} aria-label="Radius">{[5, 10, 15, 25, 50].map((r) => <option key={r} value={r}>{r} km</option>)}</select>
              <button className="btn-primary" disabled={!origin || busy === 'fac'} onClick={findFacilities}>{busy === 'fac' ? 'Searching…' : 'Find'}</button>
            </div>
            {facWarn && <Notice tone="warn" className="mt-2">{facWarn}</Notice>}
            <ul className="mt-3 max-h-[260px] space-y-1 overflow-y-auto scroll-thin">
              {facilities.slice(0, 30).map((f) => (
                <li key={f.id}>
                  <button className="w-full rounded-lg p-2 text-left hover:bg-wash" onClick={() => map.current?.setView([f.lat, f.lng], 16)}>
                    <span className="block font-bold">{f.name}</span>
                    <span className="block text-cap text-ink-mute">{KIND[f.kind] ?? f.kind} · {f.distance_km} km (straight line) · {f.verified ? <b className="text-ok">verified</b> : 'not verified'}{f.phone ? ` · ${f.phone}` : ''}</span>
                  </button>
                </li>
              ))}
            </ul>
            {facilities.some((f) => !f.verified) && <p className="mt-2 text-[0.8125rem] text-ink-mute">Unverified entries come from OpenStreetMap. Opening hours, beds and services are not known — call ahead.</p>}
          </Card>
          <Card title="Visit route">
            {households.length === 0 ? <Empty>No houses registered yet.</Empty> : (
              <>
                <p className="mb-2 text-cap text-ink-mute">Tap houses on the map or below, then plan the shortest order.</p>
                <ul className="max-h-[180px] space-y-1 overflow-y-auto scroll-thin">
                  {households.map((h) => (
                    <li key={h.id}><label className="flex items-center gap-2"><input type="checkbox" className="h-5 w-5" checked={sel.has(h.id)} onChange={() => setSel((s) => toggle(s, h.id))} />{h.head_name}{h.house_no ? ` · ${h.house_no}` : ''}{!h.location && <span className="text-[0.8125rem] text-ink-mute"> (no location)</span>}</label></li>
                  ))}
                </ul>
                <button className="btn-primary mt-3 w-full" disabled={!origin || !sel.size || busy === 'route'} onClick={plan} data-testid="plan-route-button"><RouteIcon size={18} /> {busy === 'route' ? 'Planning…' : `Plan route (${sel.size})`}</button>
                <button className="btn-ghost mt-2 w-full" disabled={!origin || !dueHouseholds.length || busy === 'route'} onClick={planToday} data-testid="plan-today-button">
                  <RouteIcon size={18} /> {busy === 'route' ? 'Planning…' : `Plan today's visits (${dueHouseholds.length} due)`}
                </button>
                {route && (
                  <div className="mt-3 text-cap">
                    {route.warning && <Notice tone="warn" className="mb-2">{route.warning}</Notice>}
                    <p className="font-bold" data-testid="route-summary">{route.distance_km} km · about {route.duration_min} min · {route.stops.length} stop(s)</p>
                    <p className="text-[0.8125rem] text-ink-mute" data-testid="route-basis">
                      {route.engine === 'osrm' ? 'Road route by OSRM (driving profile)' : route.engine.includes('fallback') ? 'Road route where available, straight-line estimate where the router did not answer' : 'Straight-line estimate: the road router was unreachable'}
                      {route.order_basis ? ` · order: ${route.order_basis}` : ''}
                    </p>
                    <ol className="mt-1 space-y-1">{route.stops.map((s: any, i: number) => (
                      <li key={i} className="flex items-start gap-2">
                        <span aria-hidden className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[0.6875rem] font-bold text-white ${s.priority === 'high' ? 'bg-[#c1121f]' : 'bg-[#095e59]'}`}>{s.order ?? i + 1}</span>
                        <span className="min-w-0 flex-1">{s.head_name ?? 'Stop'}{s.reason ? <span className="block text-[0.8125rem] text-ink-mute">{s.reason}</span> : null}</span>
                        {(s.leg ?? route.legs?.[i]) ? <span className="shrink-0 text-[0.8125rem] text-ink-mute">{(s.leg ?? route.legs[i]).distance_km} km · {(s.leg ?? route.legs[i]).duration_min} min</span> : null}
                      </li>
                    ))}</ol>
                    {route.skipped.length > 0 && <p className="text-amber">{route.skipped.length} house(s) skipped: {route.skipped.map((x: any) => `${x.head_name ?? 'house'} (${x.reason ?? 'no saved location'})`).join(', ')}.</p>}
                  </div>
                )}
              </>
            )}
          </Card>
        </div>
      </div>
    </Page>
  );
}

function toggle(s: Set<string>, id: string) {
  const n = new Set(s);
  n.has(id) ? n.delete(id) : n.add(id);
  return n;
}

function escapeHtml(s: string) {
  return s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!);
}
