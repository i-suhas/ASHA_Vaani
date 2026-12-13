/**
 * On-device storage (IndexedDB "asha-vaani-v2"), scoped to the signed-in user and wiped at sign-out.
 *  - cache: last server copy of lists the ASHA needs offline (patients, households, villages, appointments, referrals)
 *  - outbox: operations made offline, replayed in order through POST /api/sync (idempotent by op_id + client_uuid)
 * The server is the source of truth; nothing in the cache is shown as "saved" until the server confirms it.
 */
import { openDB, type IDBPDatabase } from 'idb';

export type OpType = 'household.create' | 'patient.create' | 'visit.create' | 'referral.create';
export interface OutboxOp {
  op_id: string;
  type: OpType;
  payload: any;
  label: string; // human description, e.g. "Visit · Sita Kumari"
  created_at: string;
  status: 'queued' | 'sending' | 'rejected' | 'conflict';
  error?: string;
  depends_on?: string; // op_id whose server id must be filled in first
}

let dbp: Promise<IDBPDatabase> | null = null;
function db() {
  dbp ??= openDB('asha-vaani-v2', 1, {
    upgrade(d) {
      d.createObjectStore('cache');
      d.createObjectStore('outbox', { keyPath: 'op_id' });
      d.createObjectStore('meta');
    },
  });
  return dbp;
}

export const local = {
  async getCache<T>(key: string): Promise<{ at: string; data: T } | undefined> {
    try {
      return (await db()).get('cache', key);
    } catch {
      return undefined;
    }
  },
  async setCache(key: string, data: unknown) {
    try {
      await (await db()).put('cache', { at: new Date().toISOString(), data }, key);
    } catch {
      /* quota or private mode: app still works online */
    }
  },
  async meta<T>(key: string): Promise<T | undefined> {
    try {
      return (await db()).get('meta', key);
    } catch {
      return undefined;
    }
  },
  async setMeta(key: string, v: unknown) {
    try {
      await (await db()).put('meta', v, key);
    } catch {
      /* ignore */
    }
  },
  async outbox(): Promise<OutboxOp[]> {
    try {
      const all: OutboxOp[] = await (await db()).getAll('outbox');
      return all.sort((a, b) => a.created_at.localeCompare(b.created_at));
    } catch {
      return [];
    }
  },
  async putOp(op: OutboxOp) {
    await (await db()).put('outbox', op);
  },
  async deleteOp(id: string) {
    await (await db()).delete('outbox', id);
  },
  async wipe() {
    try {
      const d = await db();
      await Promise.all(['cache', 'outbox', 'meta'].map((s) => d.clear(s)));
    } catch {
      /* ignore */
    }
  },
};

export function uuid(): string {
  return crypto.randomUUID ? crypto.randomUUID() : 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
  });
}
