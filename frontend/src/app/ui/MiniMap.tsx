/**
 * Compact "today's route" map for the home screen (the v4 area-map model): houses with a visit due today or
 * overdue, numbered in a nearest-next order, status-coloured. Tap to open the full map for planning.
 */
import 'leaflet/dist/leaflet.css';
import L from 'leaflet';
import { useEffect, useRef } from 'react';
import { MapPinned } from 'lucide-react';
import { API_BASE } from '../api';
import { go, useStore } from '../store';
import { Empty } from './kit';

const COLOR: Record<string, string> = { red: '#c1121f', amber: '#b45a00', due: '#14a89a', ok: '#0b7a3e', gap: '#6b7a7d' };

export function TodayRouteMap() {
  const { households, appointments, patients } = useStore();
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const layer = useRef<L.LayerGroup | null>(null);

  useEffect(() => {
    if (!el.current || map.current) return;
    const m = L.map(el.current, { zoomControl: false, attributionControl: true, preferCanvas: true });
    L.tileLayer(`${API_BASE}/api/tiles/{z}/{x}/{y}.png`, { maxZoom: 18, attribution: 'Map data © OpenStreetMap contributors · Wikimedia maps' }).addTo(m);
    layer.current = L.layerGroup().addTo(m);
    map.current = m;
    return () => { m.remove(); map.current = null; layer.current = null; };
  }, []);

  const todayStr = new Date().toLocaleDateString('en-CA');
  const hhByPatient = new Map(patients.map((p) => [p.id, p.household_id]));
  const dueIds = new Set(appointments.filter((a) => a.status === 'scheduled' && a.due_date <= todayStr).map((a) => hhByPatient.get(a.patient_id)));
  const stops = households.filter((h) => h.location && dueIds.has(h.id));
  // nearest-next order from the first stop — a glanceable plan; the Map screen does the full priority-optimised one
  const ordered: typeof stops = [];
  const left = [...stops];
  let cur = stops[0]?.location ?? null;
  while (left.length && cur) {
    left.sort((a, b) => (a.location!.lat - cur!.lat) ** 2 + (a.location!.lng - cur!.lng) ** 2 - ((b.location!.lat - cur!.lat) ** 2 + (b.location!.lng - cur!.lng) ** 2));
    const nxt = left.shift()!;
    ordered.push(nxt);
    cur = nxt.location!;
  }

  useEffect(() => {
    const m = map.current;
    const g = layer.current;
    if (!m || !g) return;
    g.clearLayers();
    const pts = ordered.map((h) => [h.location!.lat, h.location!.lng] as [number, number]);
    if (pts.length > 1) L.polyline(pts, { color: '#14a89a', weight: 4, dashArray: '8 8', opacity: 0.8 }).addTo(g);
    ordered.forEach((h, i) => {
      const color = COLOR[h.status ?? 'due'] ?? COLOR.due;
      L.marker([h.location!.lat, h.location!.lng], {
        icon: L.divIcon({ className: '', html: `<div style="background:${color};color:#fff;border:2px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.35);display:flex;align-items:center;justify-content:center;width:24px;height:24px;border-radius:50%;font:700 11px/1 system-ui">${i + 1}</div>`, iconSize: [24, 24], iconAnchor: [12, 12] }),
        title: h.head_name, zIndexOffset: 500,
      }).addTo(g);
    });
    const all = pts.length ? pts : households.filter((h) => h.location).map((h) => [h.location!.lat, h.location!.lng] as [number, number]);
    if (all.length) m.fitBounds(L.latLngBounds(all).pad(0.35), { maxZoom: 15 });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [households, appointments, patients]);

  return (
    <div data-testid="today-mini-map">
      <div className="relative">
        <div ref={el} className="h-44 w-full rounded-xl bg-wash" role="application" aria-label="Map of today's households" />
        {stops.length === 0 && (
          <div className="absolute inset-0 flex items-center justify-center rounded-xl bg-paper/80 text-center text-cap text-ink-mute">
            <Empty>No located visits due today. Capture house locations on the map.</Empty>
          </div>
        )}
      </div>
      <button className="btn-ghost mt-2 w-full" onClick={() => go('map')} data-testid="open-full-map">
        <MapPinned size={16} /> Open full map
      </button>
    </div>
  );
}
