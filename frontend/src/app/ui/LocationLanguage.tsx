/**
 * "Where am I and which language?" — the top-bar location chip and the language chooser.
 * GPS → reverse geocoding (state, district, village/town) → priority-ordered regional languages with reasons.
 * Works without GPS (search by place name) and without internet (built-in list of towns and states, marked approximate).
 */
import { Check, Globe2, Languages, LocateFixed, MapPin, Search } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { cx } from '../../components/ui';
import { ApiError, get } from '../api';
import { getPosition, LocationError } from '../device';
import { GAZETTEER, LANGUAGES, REGIONS, describeLocale, findRegion, langByCode, validLocale, canonicalLocale, type Place, type Suggestion } from '../languages';
import { languageAdvice, setLocale, setPlace, toast, useLocale, useStore } from '../store';
import { Modal, Notice } from './kit';

export function placeLabel(p: Place | null): string {
  if (!p) return 'Set location';
  const parts = [p.village, p.district && p.district !== p.village ? p.district : null, p.state ? shortState(p.state) : null].filter(Boolean);
  return parts.slice(0, 2).join(', ') || 'Location set';
}
const shortState = (s: string) => findRegion(s)?.iso[0]?.replace('IN-', '') ?? s;

interface Reverse {
  village: string | null; district: string | null; state: string | null; state_iso?: string | null; approximate?: boolean; note?: string | null; warning?: string | null;
  street?: string | null; locality?: string | null; postcode?: string | null; formatted?: string | null; live?: boolean; source?: string; nearby?: { streets: string[]; areas: string[] } | null;
}
export interface NearbyAreas { streets: string[]; areas: string[]; service_area: { id: string; name: string; district: string; distance_km: number | null; has_location: boolean }[]; live: boolean; warning: string | null; provider: string; at?: string }

const WEAK_GPS_M = 150;

/** Name a point: OpenStreetMap Nominatim via the server (free, no key). Offline: coordinates only + an approximate state. */
export async function placeFor(lat: number, lng: number, source: Place['source'], accuracy_m: number | null, at: string): Promise<Place> {
  let place: Place;
  try {
    const r = await get<Reverse>('/api/geo/reverse', { lat, lng });
    place = { village: r.village, district: r.district, state: r.state, state_iso: r.state_iso ?? null, street: r.street ?? null, locality: r.locality ?? null,
      postcode: r.postcode ?? null, formatted: r.formatted ?? null, nearby: r.nearby ?? null, lat, lng, source, approximate: !!r.approximate || r.live === false,
      live: r.live !== false, provider: r.source ?? null, note: r.note ?? r.warning ?? null, at, accuracy_m };
  } catch (e) {
    if (e instanceof ApiError && e.status !== 0 && e.status !== 502) throw e;
    place = { ...offlineNearest(lat, lng), source, accuracy_m, at, live: false };
  }
  if (accuracy_m != null && accuracy_m > WEAK_GPS_M && source === 'gps') {
    place.note = `Weak GPS signal (±${accuracy_m} m). The street and village may be wrong: move to open sky and tap again, or correct it on the map.` + (place.note ? ` ${place.note}` : '');
  }
  return place;
}

/** Streets, localities and the assigned villages around a point. Cached on this device for offline use (marked as cached). */
export async function loadNearby(lat: number, lng: number): Promise<NearbyAreas & { cached?: boolean }> {
  try {
    const r = await get<NearbyAreas>('/api/geo/nearby-areas', { lat, lng });
    const out = { ...r, at: new Date().toISOString() };
    localStorage.setItem('asha-vaani.nearby', JSON.stringify(out));
    return out;
  } catch {
    const c = localStorage.getItem('asha-vaani.nearby');
    if (c) return { ...(JSON.parse(c) as NearbyAreas), cached: true };
    throw new Error('Nearby areas need a connection, and none were saved on this device yet.');
  }
}
interface SearchHit { name: string; display: string; lat: number; lng: number; kind: string; village: string | null; district: string | null; state: string | null; state_iso?: string | null; source: string }

function offlineNearest(lat: number, lng: number): Place {
  const d = (a: { lat: number; lng: number }) => Math.hypot(a.lat - lat, (a.lng - lng) * Math.cos((lat * Math.PI) / 180)) * 111;
  const best = [...GAZETTEER].sort((a, b) => d(a) - d(b))[0];
  if (d(best) <= 60) return { village: null, district: best.district, state: best.state, lat, lng, source: 'gps', approximate: true, note: `Offline: place name unknown. Coordinates are real; about ${Math.round(d(best))} km from ${best.name} (built-in list).`, at: new Date().toISOString() };
  const reg = [...REGIONS].sort((a, b) => d(a) - d(b))[0];
  return { village: null, district: null, state: reg.name, lat, lng, source: 'gps', approximate: true, note: 'No connection to the place service: state guessed from the nearest capital. Search by name for an exact place.', at: new Date().toISOString() };
}

/** One tap: fresh high-accuracy GPS fix → named place. Never invents a position: GPS errors go to the caller. */
export async function detectPlace(): Promise<Place> {
  const pos = await getPosition({ highAccuracy: true, timeoutMs: 20000 });
  const place = await placeFor(pos.lat, pos.lng, 'gps', pos.accuracy_m, pos.at);
  setPlace(place);
  return place;
}

export function LocationChip() {
  const place = useStore((s) => s.place);
  const locale = useLocale();
  const [open, setOpen] = useState(false);
  const l = langByCode(locale.split('-')[0]);
  return (
    <>
      <button className="pill min-h-[36px] max-w-[30vw] border border-rule bg-paper text-ink-soft sm:max-w-[260px]" onClick={() => setOpen(true)} aria-label="Location and language" title={place ? `${placeLabel(place)} · tap to refresh GPS` : 'Detect my location'} data-testid="loc-chip">
        <MapPin size={15} aria-hidden className={place ? 'text-brand' : ''} />
        <span className="truncate">{placeLabel(place)}</span>
        <span className="hidden shrink-0 text-ink-mute sm:inline md:hidden">· {l?.native ?? locale}</span>
      </button>
      <Modal open={open} onClose={() => setOpen(false)} title="Your location and language" wide>
        <LocationPanel autoDetect />
        <hr className="my-4 border-rule" />
        <LanguagePanel onDone={() => setOpen(false)} />
      </Modal>
    </>
  );
}

const FRESH_MS = 10 * 60 * 1000;
const isFresh = (p: Place | null) => !!p && p.source === 'gps' && !!p.at && Date.now() - new Date(p.at).getTime() < FRESH_MS;

export function LocationPanel({ compact = false, autoDetect = false }: { compact?: boolean; autoDetect?: boolean }) {
  const place = useStore((s) => s.place);
  const online = useStore((s) => s.online);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [near, setNear] = useState<(NearbyAreas & { cached?: boolean }) | null>(null);
  const [nearErr, setNearErr] = useState<string | null>(null);
  // one click on the header chip = a fresh GPS reading (unless one was taken in the last 10 minutes)
  useEffect(() => {
    if (autoDetect && !isFresh(place)) void gps();
    else if (place?.lat != null) void nearby(place.lat, place.lng!);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function nearby(lat: number, lng: number) {
    setNearErr(null);
    try { setNear(await loadNearby(lat, lng)); } catch (e) { setNearErr((e as Error).message); }
  }
  const [q, setQ] = useState('');
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [searchWarn, setSearchWarn] = useState<string | null>(null);

  async function gps() {
    setBusy(true);
    setErr(null);
    try {
      const p = await detectPlace();
      toast(`Location: ${placeLabel(p)}${p.accuracy_m ? ` (±${p.accuracy_m} m)` : ''}`, 'ok');
      if (p.lat != null) void nearby(p.lat, p.lng!);
    } catch (e) {
      setErr(e instanceof LocationError ? e.message : e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function search(e?: React.FormEvent) {
    e?.preventDefault();
    if (q.trim().length < 2) return;
    setSearchWarn(null);
    try {
      if (!online) throw new ApiError(0, 'offline');
      const r = await get<{ places: SearchHit[]; warning: string | null }>('/api/geo/search', { q: q.trim() });
      setHits(r.places);
      setSearchWarn(r.warning);
      if (!r.places.length) setSearchWarn('No place found with that name in India. Try the district or a nearby town.');
    } catch {
      const n = q.trim().toLowerCase();
      const local: SearchHit[] = [
        ...GAZETTEER.filter((p) => p.name.toLowerCase().includes(n)).map((p) => ({ name: p.name, display: `${p.name}, ${p.district ? p.district + ', ' : ''}${p.state}`, lat: p.lat, lng: p.lng, kind: p.kind, village: p.name, district: p.district, state: p.state, source: 'offline gazetteer' })),
        ...REGIONS.filter((r) => r.name.toLowerCase().includes(n)).map((r) => ({ name: r.name, display: r.name, lat: r.lat, lng: r.lng, kind: 'state', village: null, district: null, state: r.name, source: 'offline gazetteer' })),
      ];
      setHits(local.slice(0, 8));
      setSearchWarn('Offline: showing matches from the built-in list of towns and states.');
    }
  }

  function choose(h: SearchHit) {
    setPlace({ village: h.village ?? (h.kind === 'state' ? null : h.name), district: h.district, state: h.state, state_iso: h.state_iso ?? null, lat: h.lat, lng: h.lng, source: 'search', approximate: h.source !== 'nominatim', note: null, at: new Date().toISOString() });
    setHits([]);
    setQ('');
  }

  return (
    <section aria-label="Location">
      {!compact && <h3 className="mb-2 flex items-center gap-2 font-bold"><MapPin size={18} /> Where you are</h3>}
      {place ? (
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-cap" data-testid="place-details">
          {place.street && <><dt className="text-ink-mute">Street</dt><dd className="font-bold" data-testid="place-street">{place.street}</dd></>}
          {place.locality && place.locality !== place.village && <><dt className="text-ink-mute">Locality</dt><dd className="font-bold">{place.locality}</dd></>}
          <dt className="text-ink-mute">Village / town</dt><dd className="font-bold" data-testid="place-village">{place.village ?? '—'}</dd>
          <dt className="text-ink-mute">District</dt><dd className="font-bold" data-testid="place-district">{place.district ?? '—'}</dd>
          <dt className="text-ink-mute">State / UT</dt><dd className="font-bold" data-testid="place-state">{place.state ?? 'Unknown'}</dd>
          {place.postcode && <><dt className="text-ink-mute">PIN code</dt><dd className="font-bold" data-testid="place-pin">{place.postcode}</dd></>}
          <dt className="text-ink-mute">From</dt>
          <dd data-testid="place-source">
            {place.source === 'gps' ? 'GPS' : place.source === 'search' ? 'Place search' : place.source === 'map' ? 'Chosen on map' : place.source}
            {place.accuracy_m != null && <span className={place.accuracy_m > WEAK_GPS_M ? 'font-bold text-danger' : ''}> · ±{place.accuracy_m} m</span>}
            {place.live === false || place.approximate ? ' · approximate (no live map service)' : place.provider ? ' · named by OpenStreetMap' : ''}
            {place.at && ` · ${isFresh(place) ? 'just now' : `saved ${new Date(place.at).toLocaleString()}`}`}
            {place.lat != null ? ` · ${place.lat.toFixed(5)}, ${place.lng!.toFixed(5)}` : ''}
          </dd>
        </dl>
      ) : (
        <p className="text-cap text-ink-mute">Not set. Tap “Use my current location”, search, or pick the place on the Map.</p>
      )}
      {place?.note && <Notice tone="warn" className="mt-2">{place.note}</Notice>}
      <div className="mt-3 flex flex-wrap gap-2">
        <button className="btn-primary" onClick={gps} disabled={busy} data-testid="gps-btn"><LocateFixed size={18} /> {busy ? 'Reading GPS (up to 20 s)…' : 'Use my current location'}</button>
      </div>
      {err && <p className="mt-2 rounded-xl bg-danger-pale p-2 text-cap font-bold text-danger" role="alert" data-testid="gps-error">{err}</p>}
      {(near || nearErr) && (
        <div className="mt-3 rounded-xl bg-wash p-3 text-cap" data-testid="nearby-areas">
          <p className="font-bold">Around you{near?.cached ? ' · saved earlier on this device (not live)' : near && !near.live ? ' · map service not reachable' : ''}</p>
          {nearErr && <p className="text-ink-mute">{nearErr}</p>}
          {near && near.streets.length > 0 && <p><span className="text-ink-mute">Streets: </span>{near.streets.join(' · ')}</p>}
          {near && near.areas.length > 0 && <p><span className="text-ink-mute">Areas / villages: </span>{near.areas.join(' · ')}</p>}
          {near && !near.streets.length && !near.areas.length && <p className="text-ink-mute">{near.warning ?? 'No street names available here.'}</p>}
          {near && near.service_area.length > 0 && (
            <p className="mt-1"><span className="text-ink-mute">Your service area: </span>
              {near.service_area.map((v) => `${v.name.split(' (')[0]}${v.distance_km != null ? ` (${v.distance_km} km)` : ''}`).join(' · ')}</p>
          )}
        </div>
      )}
      <form onSubmit={search} className="mt-3 flex gap-2">
        <input className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search village, town, district or state" aria-label="Search place" />
        <button className="btn-ghost shrink-0" type="submit" disabled={q.trim().length < 2}><Search size={18} /> Search</button>
      </form>
      {searchWarn && <p className="mt-2 text-cap text-ink-mute">{searchWarn}</p>}
      {hits.length > 0 && (
        <ul className="mt-2 max-h-[220px] space-y-1 overflow-y-auto scroll-thin" aria-label="Place results">
          {hits.map((h, i) => (
            <li key={i}><button className="w-full rounded-lg p-2 text-left hover:bg-wash" onClick={() => choose(h)}>
              <span className="block font-bold">{h.name}</span><span className="block text-[0.8125rem] text-ink-mute">{h.display}</span>
            </button></li>
          ))}
        </ul>
      )}
    </section>
  );
}

const SOURCE_TITLE: Record<string, string> = { explicit: 'Your choice', location: 'For your location', village: 'Your assigned village', browser: 'From your phone settings', popular: 'Popular in India', fallback: 'Fallback' };

export function LanguagePanel({ onDone }: { onDone?: () => void }) {
  const explicit = useStore((s) => s.locale);
  const place = useStore((s) => s.place);
  const user = useStore((s) => s.user);
  const active = useLocale();
  const [custom, setCustom] = useState('');
  const [customErr, setCustomErr] = useState<string | null>(null);
  const auto = useMemo(() => languageAdvice(true), [place, user]);
  useEffect(() => setCustomErr(null), [custom]);
  const groups = (['location', 'village', 'browser', 'popular'] as const).map((src) => ({ src, items: auto.options.filter((o) => o.source === src) })).filter((g) => g.items.length);
  const activeInfo = langByCode(active.split('-')[0]);

  const pick = (loc: string | null) => {
    setLocale(loc);
    onDone?.();
  };

  return (
    <section aria-label="Language">
      <h3 className="mb-1 flex items-center gap-2 font-bold"><Languages size={18} /> Language</h3>
      <p className="mb-3 text-cap text-ink-mute">Used for screens where translated, and always for voice dictation, read-back and dates.</p>
      <Option
        selected={!explicit}
        title={<>Automatic · <b>{auto.recommended.native}</b> ({auto.recommended.locale})</>}
        sub={auto.recommended.reason}
        onClick={() => pick(null)}
        testId="lang-auto"
      />
      {!activeInfo?.ui && (
        <Notice className="mt-2">{describeLocale(active)} screens are not translated yet, so screens stay in English. Dictation, read-back and dates use {active}.</Notice>
      )}
      {groups.map((g) => (
        <div key={g.src} className="mt-3">
          <h4 className="field-label">{SOURCE_TITLE[g.src]}</h4>
          <div className="mt-1 grid gap-1.5 sm:grid-cols-2">
            {g.items.slice(0, g.src === 'popular' ? 6 : 9).map((o) => <SugBtn key={o.locale} o={o} selected={explicit === o.locale} onPick={() => pick(o.locale)} />)}
          </div>
        </div>
      ))}
      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        <label className="block">
          <span className="field-label">All Indian languages</span>
          <select className="input mt-1" value={explicit && LANGUAGES.some((l) => l.locale === explicit) ? explicit : ''} onChange={(e) => e.target.value && pick(e.target.value)} aria-label="All Indian languages">
            <option value="">Choose…</option>
            {LANGUAGES.map((l) => <option key={l.code} value={l.locale}>{l.native} — {l.name} ({l.locale}){l.ui ? ' · screens translated' : ''}</option>)}
          </select>
        </label>
        <form className="block" onSubmit={(e) => { e.preventDefault(); if (!validLocale(custom.trim())) return setCustomErr('Not a valid language tag. Example: kn-IN, ta-IN, hi-IN.'); pick(canonicalLocale(custom.trim())); }}>
          <span className="field-label">Custom locale (BCP-47)</span>
          <div className="mt-1 flex gap-2">
            <input className="input" value={custom} onChange={(e) => setCustom(e.target.value)} placeholder="e.g. kn-IN" aria-label="Custom locale" />
            <button className="btn-ghost shrink-0" type="submit" disabled={!custom.trim()}>Use</button>
          </div>
          {customErr && <span className="mt-1 block text-cap text-danger" role="alert">{customErr}</span>}
        </form>
      </div>
      <p className="mt-3 text-[0.8125rem] text-ink-mute"><Globe2 size={13} className="mr-1 inline" />Order used: your choice → GPS state and district (or assigned village) → phone language → popular Indian languages → English. Screens are translated for English, Hindi, Kannada, Telugu and Marathi; other languages use English screens until translations are reviewed.</p>
    </section>
  );
}

function SugBtn({ o, selected, onPick }: { o: Suggestion; selected: boolean; onPick: () => void }) {
  return <Option selected={selected} onClick={onPick} title={<><b>{o.native}</b> · {o.name} <span className="text-ink-mute">({o.locale})</span></>} sub={`${o.reason}${o.ui_translated ? '' : ' English screens.'}`} testId={`lang-${o.locale}`} />;
}

function Option({ selected, title, sub, onClick, testId }: { selected: boolean; title: React.ReactNode; sub: string; onClick: () => void; testId?: string }) {
  return (
    <button onClick={onClick} data-testid={testId} aria-pressed={selected}
      className={cx('flex w-full items-start gap-2 rounded-xl border p-2.5 text-left', selected ? 'border-brand bg-teal-pale' : 'border-rule hover:bg-wash')}>
      <span className={cx('mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border', selected ? 'border-brand bg-brand text-white' : 'border-rule')}>{selected && <Check size={13} />}</span>
      <span className="min-w-0"><span className="block">{title}</span><span className="block text-[0.8125rem] text-ink-mute">{sub}</span></span>
    </button>
  );
}
