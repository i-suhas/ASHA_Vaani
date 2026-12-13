/**
 * Typed client for the ASHA Vaani API. All requests carry the short-lived access token; a 401 triggers one
 * refresh-token rotation and a retry. No third-party API keys ever live in the browser.
 */
const RAW = (import.meta.env.VITE_API_BASE as string | undefined) ?? '';
export const API_BASE = RAW === 'same-origin' || RAW === '' ? '' : RAW.replace(/\/$/, '');

export class ApiError extends Error {
  constructor(public status: number, public detail: any) {
    super(typeof detail === 'string' ? detail : detail?.message ?? `Request failed (${status})`);
  }
  get offline() {
    return this.status === 0;
  }
}

type Tokens = { access_token: string; refresh_token: string };
let tokens: Tokens | null = null;
let onSessionLost: () => void = () => undefined;
let refreshing: Promise<boolean> | null = null;
const RT_KEY = 'asha-vaani.rt';

export const auth = {
  set(t: Tokens | null) {
    tokens = t;
    try {
      if (t) localStorage.setItem(RT_KEY, t.refresh_token);
      else localStorage.removeItem(RT_KEY);
    } catch {
      /* storage unavailable: session lasts for this tab only */
    }
  },
  storedRefresh(): string | null {
    try {
      return localStorage.getItem(RT_KEY);
    } catch {
      return null;
    }
  },
  onLost(fn: () => void) {
    onSessionLost = fn;
  },
  get access() {
    return tokens?.access_token ?? null;
  },
};

async function refresh(): Promise<boolean> {
  const rt = tokens?.refresh_token ?? auth.storedRefresh();
  if (!rt) return false;
  refreshing ??= (async () => {
    try {
      const r = await fetch(`${API_BASE}/api/auth/refresh`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ refresh_token: rt }) });
      if (!r.ok) return false;
      auth.set(await r.json());
      return true;
    } catch {
      return false;
    } finally {
      setTimeout(() => (refreshing = null), 0);
    }
  })();
  return refreshing;
}

export async function restoreSession(): Promise<boolean> {
  return refresh();
}

export async function request<T = any>(method: string, path: string, body?: unknown, opts: { form?: FormData; retry?: boolean; raw?: boolean; timeoutMs?: number } = {}): Promise<T> {
  const headers: Record<string, string> = {};
  if (tokens) headers.Authorization = `Bearer ${tokens.access_token}`;
  if (body !== undefined && !opts.form) headers['Content-Type'] = 'application/json';
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), opts.timeoutMs ?? 30000);
  let r: Response;
  try {
    r = await fetch(`${API_BASE}${path}`, { method, headers, body: opts.form ?? (body !== undefined ? JSON.stringify(body) : undefined), signal: ctrl.signal });
  } catch (e: any) {
    throw new ApiError(0, e?.name === 'AbortError' ? 'The server took too long to answer' : 'No connection to the server');
  } finally {
    clearTimeout(timer);
  }
  if (r.status === 401 && opts.retry !== false && path !== '/api/auth/refresh') {
    if (await refresh()) return request<T>(method, path, body, { ...opts, retry: false });
    auth.set(null);
    onSessionLost();
  }
  if (opts.raw && r.ok) return r as unknown as T;
  const ct = r.headers.get('content-type') ?? '';
  const data = ct.includes('json') ? await r.json().catch(() => null) : await r.text();
  if (!r.ok) throw new ApiError(r.status, (data as any)?.detail ?? data ?? r.statusText);
  return data as T;
}

export const get = <T = any>(p: string, q?: Record<string, string | number | boolean | undefined | null>) => {
  const qs = q ? '?' + new URLSearchParams(Object.entries(q).filter(([, v]) => v !== undefined && v !== null && v !== '').map(([k, v]) => [k, String(v)])).toString() : '';
  return request<T>('GET', p + (qs === '?' ? '' : qs));
};
export const post = <T = any>(p: string, b?: unknown) => request<T>('POST', p, b ?? {});
export const patch = <T = any>(p: string, b: unknown) => request<T>('PATCH', p, b);
export const del = <T = any>(p: string) => request<T>('DELETE', p);

// ───────── shared types (mirror the API) ─────────
export type Role = 'asha' | 'anm' | 'admin';
export interface Village { id: string; name: string; block: string | null; district: string; state: string; lat: number | null; lng: number | null }
export interface User { id: string; name: string | null; role: Role | null; status: 'pending' | 'active' | 'disabled'; preferred_lang: string; preferred_locale?: string | null; phone_masked: string; villages: Village[]; supervisor_id: string | null }
export interface Loc { lat: number; lng: number; accuracy_m: number | null; at: string | null; source: 'gps' | 'manual' | null }
export interface Household { id: string; village_id: string; village: string | null; house_no: string | null; address: string | null; head_name: string; location: Loc | null; members?: Patient[]; status?: 'red' | 'amber' | 'due' | 'ok' | 'gap' | 'none' }
export interface Patient {
  id: string; household_id: string; village_id: string; name: string; aliases: string[]; sex: string | null; birth_year: number | null; relation: string | null;
  programmes: ('ANC' | 'PNC_IMM' | 'NCD')[]; lmp_date: string | null; edd_date: string | null; is_synthetic: boolean; version: number; phone_masked: string | null; phone?: string | null; rch_id?: string | null;
}
export interface RuleMatch { rule_id: string; level: 'amber' | 'red'; reason: string; observation: string[]; source: { title: string; publisher: string; section?: string } | null; why?: string | null; next_step?: string | null; recommend?: 'referral' | 'anm_review' | null }
export interface Visit {
  id: string; client_uuid: string; patient_id: string; village_id: string; asha_id: string; programme: string; visited_at: string; fields: any[];
  risk: { level: 'green' | 'amber' | 'red'; matched: RuleMatch[]; rules_version: string; client_level: string | null };
  review: { status: string; action: string | null; note: string | null; at: string | null }; created_at: string;
  status?: 'complete' | 'incomplete'; missing_fields?: string[]; version?: number; provenance?: string; updated_at?: string;
}
export type RefStatus = 'created' | 'sent' | 'acknowledged' | 'under_review' | 'follow_up_assigned' | 'resolved' | 'cancelled';
export interface RefMessage { id: string; author_id: string; kind: string; status_to: string | null; body: string | null; author: string | null; role: string | null; created_at: string }
export interface Referral {
  id: string; patient_id: string; patient_name: string | null; visit_id: string | null; village_id: string; urgency: 'emergency' | 'urgent' | 'routine'; status: RefStatus;
  facility_name: string | null; reasons: { rule_id: string; text: string; observation?: string[]; source?: any }[]; note: string | null; version: number;
  created_by: string; anm_id: string | null; created_at: string; updated_at: string; messages: RefMessage[];
}
export interface Appointment { id: string; patient_id: string; patient_name?: string; village_id: string; kind: string; title: string; due_date: string; status: string; notes: string | null; referral_id: string | null }
export interface Notice { id: string; kind: string; title: string; body: string | null; ref_type: string | null; ref_id: string | null; read: boolean; created_at: string }
export interface Facility { id: string; name: string; kind: string; lat: number; lng: number; source: string; verified: boolean; phone: string | null; distance_km: number; disclaimer: string | null }
