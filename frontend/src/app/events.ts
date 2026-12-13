/** Live updates: Server-Sent Events with a signed one-minute ticket, plus a 30 s polling fallback so nothing is missed. */
import { tts } from '../services/tts';
import { API_BASE, post } from './api';
import { flush, refreshAll, refreshNotices, refreshReferrals, useStore } from './store';

let es: EventSource | null = null;
let poll: ReturnType<typeof setInterval> | null = null;
let retry: ReturnType<typeof setTimeout> | null = null;
let live = false;

export function liveConnected() {
  return live;
}

export function startLive() {
  stopLive();
  poll = setInterval(() => {
    if (!navigator.onLine) return;
    void refreshNotices();
    if (useStore.getState().outbox.some((o) => o.status === 'queued')) void flush();
  }, 30000);
  void connect();
}

export function stopLive() {
  es?.close();
  es = null;
  live = false;
  if (poll) clearInterval(poll);
  if (retry) clearTimeout(retry);
  poll = retry = null;
}

async function connect() {
  if (!navigator.onLine || !useStore.getState().user) return schedule();
  try {
    const { ticket } = await post<{ ticket: string }>('/api/events/ticket');
    es = new EventSource(`${API_BASE}/api/events?ticket=${encodeURIComponent(ticket)}`);
    es.addEventListener('ready', () => (live = true));
    es.addEventListener('notification', (e) => onEvent(JSON.parse((e as MessageEvent).data)));
    es.onerror = () => {
      live = false;
      es?.close();
      es = null;
      schedule();
    };
  } catch {
    schedule();
  }
}

function schedule() {
  if (retry) clearTimeout(retry);
  retry = setTimeout(connect, 15000);
}

async function onEvent(ev: { kind: string; ref_type: string | null }) {
  const before = new Set(useStore.getState().notices.map((n) => n.id));
  await refreshNotices();
  if (ev.ref_type === 'referral') await refreshReferrals();
  if (ev.kind === 'visit_flagged' || ev.kind === 'referral_update') void refreshAll();
  const s = useStore.getState();
  const fresh = s.notices.filter((n) => !before.has(n.id) && !n.read);
  if (fresh.length && s.speakNotices) void tts.speak(fresh[0].title, s.lang);
}
