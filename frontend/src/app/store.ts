import { create } from 'zustand';
import type { Lang } from '../types';
import { ApiError, auth, get, patch, post, restoreSession, type Appointment, type Household, type Notice, type Patient, type Referral, type User, type Village } from './api';
import { local, uuid, type OpType, type OutboxOp } from './local';
import { canonicalLocale, recommend, uiLangFor, validLocale, type Place } from './languages';

export type Route =
  | 'today' | 'visit' | 'people' | 'person' | 'referrals' | 'referral' | 'map' | 'guide' | 'vaani'
  | 'anm' | 'review' | 'workers' | 'admin' | 'reports' | 'settings' | 'command' | 'programme' | 'records' | 'alerts';

export interface Toast { id: number; text: string; tone: 'info' | 'ok' | 'warn' | 'error' }
export interface Position { lat: number; lng: number; accuracy_m: number | null; at: string; source: 'gps' | 'cached' | 'manual' }

interface State {
  phase: 'boot' | 'signed_out' | 'pending' | 'ready';
  user: User | null;
  lang: Lang;
  theme: 'light' | 'dark';
  route: Route;
  param: string | null;
  online: boolean;
  serverReachable: boolean;
  outbox: OutboxOp[];
  syncing: boolean;
  syncError: string | null;
  lastSync: string | null;
  villages: Village[];
  patients: Patient[];
  households: Household[];
  appointments: Appointment[];
  referrals: Referral[];
  notices: Notice[];
  dataAt: string | null; // when lists were last fetched from the server
  fromCache: boolean;
  position: Position | null;
  toasts: Toast[];
  vaaniOpen: boolean;
  speakNotices: boolean;
  /** Explicit BCP-47 choice (e.g. kn-IN). null = Automatic (location → browser → popular → English). */
  locale: string | null;
  /** Last detected or chosen place: drives the automatic language and the map start. */
  place: Place | null;
  /** Route planned by a voice command ("plan my visits"), waiting to be opened on the Map screen. */
  voiceRoute: { origin: { lat: number; lng: number }; household_ids: string[]; at: number } | null;
}

const prefs = (() => {
  try {
    return JSON.parse(localStorage.getItem('asha-vaani.prefs') ?? '{}');
  } catch {
    return {};
  }
})();

export const useStore = create<State>(() => ({
  phase: 'boot',
  user: null,
  lang: (prefs.lang as Lang) ?? 'hi',
  theme: prefs.theme ?? (window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'),
  route: 'today',
  param: null,
  online: navigator.onLine,
  serverReachable: true,
  outbox: [],
  syncing: false,
  syncError: null,
  lastSync: null,
  villages: [],
  patients: [],
  households: [],
  appointments: [],
  referrals: [],
  notices: [],
  dataAt: null,
  fromCache: false,
  position: null,
  toasts: [],
  vaaniOpen: false,
  speakNotices: prefs.speakNotices ?? true,
  locale: prefs.locale ?? null,
  place: prefs.place ?? null,
  voiceRoute: null,
}));

const set = useStore.setState;
const st = useStore.getState;

function savePrefs() {
  const s = st();
  try {
    localStorage.setItem('asha-vaani.prefs', JSON.stringify({ lang: s.lang, theme: s.theme, speakNotices: s.speakNotices, locale: s.locale, place: s.place }));
  } catch {
    /* ignore */
  }
}

let toastId = 0;
export function toast(text: string, tone: Toast['tone'] = 'info', ms = 4000) {
  const id = ++toastId;
  set({ toasts: [...st().toasts, { id, text, tone }] });
  setTimeout(() => set({ toasts: st().toasts.filter((t) => t.id !== id) }), ms);
}

export function errText(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  return (e as Error)?.message ?? String(e);
}

export function go(route: Route, param: string | null = null) {
  set({ route, param });
  window.scrollTo?.({ top: 0 });
  try {
    const h = `#${route}${param ? '/' + param : ''}`;
    if (location.hash !== h) history.pushState(null, '', h);
  } catch {
    /* ignore */
  }
}

/** Locale for dates and <html lang>: the explicit choice, else the screen language (so screens never mix scripts). */
export function displayLocale(): string {
  const s = st();
  return s.locale ?? (s.lang === 'en' ? 'en-IN' : `${s.lang}-IN`);
}

export function setLang(lang: Lang, persist = true) {
  set({ lang });
  document.documentElement.lang = displayLocale();
  savePrefs();
  if (persist && st().user) patch('/api/auth/me', { preferred_lang: lang }).catch(() => undefined);
}

/** The language recommendation for the current user, place and browser. */
export function languageAdvice(ignoreExplicit = false) {
  const s = st();
  if (ignoreExplicit) return recommend({ explicit: null, place: s.place, villageState: s.user?.villages?.[0]?.state ?? null, browser: typeof navigator !== 'undefined' ? navigator.languages ?? [navigator.language] : [] });
  const villageState = s.user?.villages?.[0]?.state ?? null;
  return recommend({ explicit: s.locale, place: s.place, villageState, browser: typeof navigator !== 'undefined' ? navigator.languages ?? [navigator.language] : [] });
}

/** Locale used for speech, dictation and dates. */
export function activeLocale(): string {
  return languageAdvice().recommended.locale;
}

export function useLocale(): string {
  useStore((s) => [s.locale, s.place, s.user]);
  return activeLocale();
}

/** Choose a language (BCP-47) or null for Automatic. Screens switch to the matching translation or English. */
export function setLocale(locale: string | null, persist = true) {
  const loc = locale && validLocale(locale) ? canonicalLocale(locale) : null;
  set({ locale: loc });
  setLang(uiLangFor(activeLocale()), false);
  document.documentElement.lang = displayLocale();
  savePrefs();
  if (persist && st().user) patch('/api/auth/me', { preferred_locale: loc ?? 'auto', preferred_lang: st().lang }).catch(() => undefined);
}

/** A new place changes the automatic recommendation (and the dictation locale in Automatic mode).
 *  Screens never switch language on their own: the user accepts the recommendation with one tap. */
export function setPlace(place: Place | null) {
  set({ place });
  savePrefs();
}

/** Hand a voice-planned route to the Map screen (consumed once, then cleared). */
export function setVoiceRoute(r: { origin: { lat: number; lng: number }; household_ids: string[] } | null) {
  set({ voiceRoute: r ? { ...r, at: Date.now() } : null });
}

export function setTheme(theme: 'light' | 'dark') {
  set({ theme });
  document.documentElement.dataset.theme = theme;
  savePrefs();
}

export function setSpeakNotices(v: boolean) {
  set({ speakNotices: v });
  savePrefs();
}

export function homeFor(u: User | null): Route {
  return u?.role === 'anm' ? 'anm' : u?.role === 'admin' ? 'admin' : 'today';
}

// ───────── session ─────────

export async function boot() {
  document.documentElement.dataset.theme = st().theme;
  auth.onLost(() => {
    toast('Your session ended. Please sign in again.', 'warn');
    void signOut(false);
  });
  window.addEventListener('online', () => {
    set({ online: true });
    void flush();
  });
  window.addEventListener('offline', () => set({ online: false }));
  const fromHash = () => {
    const h = location.hash.replace(/^#/, '').split('/');
    if (!h[0]) return;
    const u = st().user;
    if (u && st().phase === 'ready' && !allowed(h[0] as Route, u)) return go(homeFor(u));
    if (h[0] !== st().route || (h[1] ?? null) !== st().param) set({ route: h[0] as Route, param: h[1] ?? null });
  };
  fromHash();
  window.addEventListener('hashchange', fromHash); // browser back/forward
  set({ outbox: await local.outbox() });

  if (!auth.storedRefresh()) return set({ phase: 'signed_out' });
  const ok = await restoreSession();
  if (ok) {
    try {
      return await afterSignIn(await get<User>('/api/auth/me'));
    } catch (e) {
      const cached = await local.meta<User>('user');
      if (!cached) throw e;
      toast(`Server busy (${errText(e)}). Showing saved data.`, 'warn', 6000);
      set({ user: cached, phase: cached.role ? 'ready' : 'pending' });
      await loadCache();
      return;
    }
  }
  // offline with a stored session: open with cached data so field work can continue
  const cachedUser = await local.meta<User>('user');
  if (cachedUser && !navigator.onLine) {
    set({ user: cachedUser, phase: cachedUser.role ? 'ready' : 'pending', serverReachable: false });
    await loadCache();
    return;
  }
  auth.set(null);
  set({ phase: 'signed_out' });
}

export async function afterSignIn(u: User) {
  const prev = await local.meta<User>('user');
  if (prev && prev.id !== u.id) await local.wipe(); // never show one user's cached records to another
  await local.setMeta('user', u);
  if (u.preferred_locale !== undefined && u.preferred_locale !== null) setLocale(u.preferred_locale, false);
  else if (u.preferred_lang && !prefs.lang) setLang(u.preferred_lang as Lang, false);
  const r = st().route;
  const phase = u.status === 'active' && u.role ? 'ready' : 'pending';
  set({ user: u, phase, serverReachable: true });
  if (phase !== 'ready') return;
  if (!allowed(r, u)) go(homeFor(u));
  await loadCache();
  void refreshAll();
  void flush();
}

export async function signOut(callServer = true) {
  if (callServer) await post('/api/auth/logout').catch(() => undefined);
  auth.set(null);
  await local.wipe();
  set({ phase: 'signed_out', user: null, patients: [], households: [], appointments: [], referrals: [], notices: [], outbox: [], villages: [], route: 'today', param: null, voiceRoute: null });
}

export function allowed(r: Route, u: User | null): boolean {
  const role = u?.role;
  const common: Route[] = ['settings', 'guide', 'referrals', 'referral', 'people', 'person', 'map', 'vaani', 'reports', 'programme', 'records'];
  if (common.includes(r)) return true;
  if (role === 'asha') return ['today', 'visit', 'command'].includes(r);
  if (role === 'anm') return ['anm', 'review', 'workers', 'command', 'alerts'].includes(r);
  if (role === 'admin') return ['admin', 'anm', 'workers', 'alerts'].includes(r);
  return false;
}

// ───────── data ─────────

const LISTS = ['villages', 'patients', 'households', 'appointments', 'referrals'] as const;

async function loadCache() {
  const out: Partial<State> = {};
  const ats: string[] = [];
  for (const k of LISTS) {
    const c = await local.getCache<any>(k);
    if (c) {
      (out as any)[k] = c.data;
      ats.push(c.at);
    }
  }
  const at = ats.length ? ats.sort()[0] : null;
  set({ ...out, dataAt: at, fromCache: true });
}

export async function refreshAll() {
  try {
    const [villages, patients, households, appointments, referrals] = await Promise.all([
      get<Village[]>('/api/villages'),
      get<Patient[]>('/api/patients'),
      get<Household[]>('/api/households'),
      get<Appointment[]>('/api/appointments', { status: 'scheduled' }),
      get<Referral[]>('/api/referrals'),
    ]);
    set({ villages, patients, households, appointments, referrals, dataAt: new Date().toISOString(), fromCache: false, serverReachable: true });
    await Promise.all([
      local.setCache('villages', villages),
      local.setCache('patients', patients),
      local.setCache('households', households),
      local.setCache('appointments', appointments),
      local.setCache('referrals', referrals),
    ]);
    await refreshNotices();
  } catch (e) {
    if (e instanceof ApiError && e.offline) set({ serverReachable: false });
    else toast(errText(e), 'error');
  }
}

export async function refreshNotices() {
  try {
    const notices = await get<Notice[]>('/api/notifications');
    set({ notices });
  } catch {
    /* polling will retry */
  }
}

export async function refreshReferrals() {
  try {
    const referrals = await get<Referral[]>('/api/referrals');
    set({ referrals });
    await local.setCache('referrals', referrals);
  } catch {
    /* ignore */
  }
}

// ───────── offline outbox ─────────

export async function enqueue(type: OpType, payload: any, label: string): Promise<OutboxOp> {
  const op: OutboxOp = { op_id: uuid(), type, payload, label, created_at: new Date().toISOString(), status: 'queued' };
  await local.putOp(op);
  set({ outbox: await local.outbox() });
  return op;
}

export interface SyncResult { op_id: string; status: 'applied' | 'duplicate' | 'conflict' | 'rejected'; result?: any; error?: any; http_status?: number }

let chain: Promise<SyncResult[]> = Promise.resolve([]);
/** Sends every queued operation in order. Calls are serialised: a call made while a pass is running gets its own pass
 *  afterwards, so an operation queued a moment ago is never skipped. Applied/duplicate ops leave the outbox;
 *  rejected/conflict ops stay with the server's reason. */
export function flush(): Promise<SyncResult[]> {
  chain = chain.then(flushOnce, flushOnce);
  return chain;
}

async function flushOnce(): Promise<SyncResult[]> {
  const ops = (await local.outbox()).filter((o) => o.status === 'queued' || o.status === 'sending');
  if (!ops.length || !st().user) return [];
  set({ syncing: true });
  try {
    const { results } = await post<{ results: SyncResult[] }>('/api/sync', { operations: ops.map((o) => ({ op_id: o.op_id, type: o.type, payload: o.payload })) });
    for (const r of results) {
      const op = ops.find((o) => o.op_id === r.op_id)!;
      if (r.status === 'applied' || r.status === 'duplicate') await local.deleteOp(r.op_id);
      else await local.putOp({ ...op, status: r.status, error: typeof r.error === 'string' ? r.error : r.error?.message ?? JSON.stringify(r.error) });
    }
    set({ lastSync: new Date().toISOString(), serverReachable: true, syncError: null });
    void refreshAll();
    return results;
  } catch (e) {
    if (e instanceof ApiError && e.offline) set({ serverReachable: false });
    else set({ syncError: errText(e) }); // kept in the queue; retried automatically
    return [];
  } finally {
    set({ syncing: false, outbox: await local.outbox() });
  }
}

export async function discardOp(op_id: string) {
  await local.deleteOp(op_id);
  set({ outbox: await local.outbox() });
}

export async function retryOp(op: OutboxOp) {
  await local.putOp({ ...op, status: 'queued', error: undefined });
  set({ outbox: await local.outbox() });
  return flush();
}

export const villageName = (id: string) => {
  const v = st().villages.find((x) => x.id === id);
  return v ? v.name : '';
};
