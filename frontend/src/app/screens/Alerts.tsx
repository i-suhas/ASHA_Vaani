import { Check, CheckCheck } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { ApiError, get, post } from '../api';
import { errText, go, toast, useStore } from '../store';
import { ago, Card, Empty, Notice, Page, Spinner } from '../ui/kit';

interface Alert {
  id: string; kind: string; level: string; status: 'open' | 'acknowledged' | 'resolved'; patient_id: string | null; patient_name: string | null; visit_id: string | null;
  title: string; detail: string | null; created_at: string; acknowledged_at: string | null; resolved_at: string | null; resolution_note: string | null;
}

/** ANM alert inbox: open → acknowledged → resolved (a note is required to resolve). Updates live via the notification stream. */
export default function Alerts() {
  const { user, notices } = useStore();
  const [status, setStatus] = useState<'active' | 'resolved'>('active');
  const [data, setData] = useState<{ items: Alert[]; counts: Record<string, number> } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);

  const seq = useRef(0);
  const statusRef = useRef(status);
  statusRef.current = status; // load() may be called from an older render (after an action): always use the current filter
  async function load() {
    const n = ++seq.current; // ignore answers to older requests (filter changed meanwhile)
    try {
      const d = await get('/api/alerts', { status: statusRef.current });
      if (n !== seq.current) return;
      setData(d);
      setErr(null);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : errText(e));
    }
  }
  useEffect(() => {
    void load();
  }, [status, notices.length]);

  async function act(a: Alert, what: 'acknowledge' | 'resolve') {
    setBusy(a.id);
    try {
      await post(`/api/alerts/${a.id}/${what}`, { note: notes[a.id] || null });
      toast(what === 'resolve' ? 'Resolved.' : 'Acknowledged.', 'ok');
      await load();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : errText(e), 'warn', 6000);
    } finally {
      setBusy(null);
    }
  }

  const anm = user?.role === 'anm';
  return (
    <Page title="Alerts" sub={data ? `${data.counts.open ?? 0} open · ${data.counts.acknowledged ?? 0} acknowledged · ${data.counts.resolved ?? 0} resolved` : undefined}
      actions={<select className="input !w-auto" value={status} onChange={(e) => setStatus(e.target.value as 'active' | 'resolved')} aria-label="Show"><option value="active">Open and acknowledged</option><option value="resolved">Resolved</option></select>}>
      {err && <Notice tone="error">{err}</Notice>}
      {!data ? <Spinner /> : data.items.length === 0 ? <Empty>No alerts.</Empty> : (
        <div className="space-y-3" data-testid="alerts">
          {data.items.map((a) => (
            <Card key={a.id} className={a.level === 'red' ? 'border-danger/50' : a.level === 'amber' ? 'border-amber/50' : ''}>
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="font-bold">{a.title}</p>
                  {a.detail && <p className="text-cap text-ink-soft">{a.detail}</p>}
                  <p className="text-[0.8125rem] text-ink-mute">{a.kind.replace(/_/g, ' ')} · {ago(a.created_at)} · {a.status}{a.resolution_note ? ` · “${a.resolution_note}”` : ''}</p>
                </div>
                {a.patient_id && <button className="btn-ghost !min-h-[36px]" onClick={() => go('person', a.patient_id)}>Open record</button>}
              </div>
              {anm && a.status !== 'resolved' && (
                <div className="mt-2 flex flex-wrap gap-2">
                  <input className="input min-w-0 flex-1 basis-[220px]" placeholder="What was done (needed to resolve)" value={notes[a.id] ?? ''} onChange={(e) => setNotes({ ...notes, [a.id]: e.target.value })} maxLength={500} />
                  {a.status === 'open' && <button className="btn-ghost" disabled={busy === a.id} onClick={() => act(a, 'acknowledge')}><Check size={18} /> Acknowledge</button>}
                  <button className="btn-primary" disabled={busy === a.id || !(notes[a.id] ?? '').trim()} onClick={() => act(a, 'resolve')}><CheckCheck size={18} /> Resolve</button>
                  {a.visit_id && <button className="btn-ghost" onClick={() => go('review')}>Review visit</button>}
                </div>
              )}
            </Card>
          ))}
        </div>
      )}
    </Page>
  );
}
