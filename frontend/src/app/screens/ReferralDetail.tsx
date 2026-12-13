import { MessageSquare, Phone } from 'lucide-react';
import { useEffect, useState } from 'react';
import { ApiError, get, patch, post, type Referral, type RefStatus } from '../api';
import { STATUS_LABEL } from '../i18n';
import { go, refreshReferrals, toast, useStore, villageName } from '../store';
import { ago, Card, Field, Notice, Page, RuleExplain, Spinner, StatusPill } from '../ui/kit';

const FLOW: RefStatus[] = ['created', 'sent', 'acknowledged', 'under_review', 'follow_up_assigned', 'resolved'];
const NEXT: Record<'asha' | 'anm', Partial<Record<RefStatus, RefStatus[]>>> = {
  asha: { created: ['sent', 'cancelled'], follow_up_assigned: ['resolved'] },
  anm: { sent: ['acknowledged'], acknowledged: ['under_review', 'follow_up_assigned', 'resolved'], under_review: ['follow_up_assigned', 'resolved'], follow_up_assigned: ['resolved'] },
};

export default function ReferralDetail({ id }: { id: string | null }) {
  const { user, referrals } = useStore();
  const [r, setR] = useState<Referral | null>(referrals.find((x) => x.id === id) ?? null);
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState('');
  const [due, setDue] = useState('');
  const [msg, setMsg] = useState('');
  const [busy, setBusy] = useState(false);
  const role = (user?.role === 'anm' ? 'anm' : 'asha') as 'asha' | 'anm';

  async function load() {
    try {
      setR(await get<Referral>(`/api/referrals/${id}`));
    } catch (e) {
      if (!r) setErr(e instanceof ApiError ? e.message : String(e));
    }
  }
  useEffect(() => {
    void load();
  }, [id]);
  // live: the store's referral list is refreshed by server-sent events
  const live = referrals.find((x) => x.id === id);
  useEffect(() => {
    if (live && r && (live.version > r.version || live.updated_at > r.updated_at)) void load();
  }, [live?.version, live?.updated_at]);

  async function move(to: RefStatus) {
    if (!r) return;
    if (to === 'follow_up_assigned' && !due) return toast('Choose a follow-up date first.', 'warn');
    setBusy(true);
    try {
      setR(await patch<Referral>(`/api/referrals/${r.id}/status`, { status: to, version: r.version, note: note || null, follow_up_due: due || null }));
      setNote('');
      void refreshReferrals();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && e.detail?.current) {
        setR(e.detail.current);
        toast('Someone else updated this referral. The latest version is shown — check and try again.', 'warn', 6000);
      } else toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally {
      setBusy(false);
    }
  }

  async function send(kind: string, body: string) {
    if (!r || !body.trim()) return;
    setBusy(true);
    try {
      setR(await post<Referral>(`/api/referrals/${r.id}/messages`, { kind, body }));
      setMsg('');
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally {
      setBusy(false);
    }
  }

  if (err) return <Page title="Referral"><Notice tone="error">{err}</Notice></Page>;
  if (!r) return <Page title="Referral"><Spinner /></Page>;
  const next = NEXT[role][r.status] ?? [];
  const stepIdx = FLOW.indexOf(r.status);
  return (
    <Page title={r.patient_name ?? 'Referral'} sub={`${r.urgency.toUpperCase()} · ${villageName(r.village_id)}${r.facility_name ? ` → ${r.facility_name}` : ''}`}
      actions={<button className="btn-ghost" onClick={() => go('person', r.patient_id)}>Open person</button>}>
      <ol className="mb-4 flex flex-wrap gap-1" aria-label="Referral progress">
        {FLOW.map((s, i) => (
          <li key={s} className={`pill border ${r.status === 'cancelled' ? 'border-rule text-ink-mute' : i <= stepIdx ? 'border-brand bg-brand text-paper' : 'border-rule text-ink-mute'}`} aria-current={i === stepIdx ? 'step' : undefined}>{STATUS_LABEL[s]}</li>
        ))}
        {r.status === 'cancelled' && <li className="pill bg-wash">Cancelled</li>}
      </ol>
      <div className="grid gap-4 lg:grid-cols-[1fr_360px]">
        <div className="space-y-4">
          {r.reasons.length > 0 && (
            <Card title="Why referred">
              <RuleExplain matches={r.reasons.map((x) => ({ rule_id: x.rule_id, reason: x.text, observation: x.observation ?? [], source: x.source ?? null, level: r.urgency === 'emergency' ? 'red' : 'amber' }))} />
            </Card>
          )}
          <Card title="Conversation">
            <ul className="space-y-2">
              {r.messages.map((m) => (
                <li key={m.id} className={`rounded-xl p-3 ${m.kind === 'status' ? 'bg-wash text-cap' : m.author_id === user?.id ? 'ml-6 bg-teal-pale' : 'mr-6 border border-rule'}`}>
                  <div className="text-[0.8125rem] text-ink-mute">{m.author || m.role?.toUpperCase()} · {ago(m.created_at)}{m.kind !== 'status' && m.kind !== 'message' ? ` · ${m.kind.replace('_', ' ')}` : ''}</div>
                  {m.kind === 'status' ? <div><b>{STATUS_LABEL[m.status_to ?? ''] ?? m.status_to}</b>{m.body ? ` — ${m.body}` : ''}</div> : <div>{m.body}</div>}
                </li>
              ))}
            </ul>
            {r.status !== 'created' && r.status !== 'cancelled' && r.status !== 'resolved' && (
              <div className="mt-3 space-y-2">
                <textarea className="input py-2" rows={2} value={msg} onChange={(e) => setMsg(e.target.value)} placeholder={role === 'anm' ? 'Ask the ASHA a question…' : 'Reply to the ANM…'} aria-label="Message" />
                <div className="flex flex-wrap gap-2">
                  <button className="btn-primary" disabled={busy || !msg.trim()} onClick={() => send(role === 'anm' ? 'clarification' : 'response', msg)}><MessageSquare size={16} /> Send</button>
                  {role === 'asha' && <button className="btn-danger" disabled={busy} onClick={() => send('call_108', '108 ambulance called')}><Phone size={16} /> I called 108</button>}
                </div>
              </div>
            )}
          </Card>
        </div>
        <Card title="Status" aside={<StatusPill status={r.status} />}>
          {next.length === 0 ? <p className="text-cap text-ink-mute">{r.status === 'resolved' || r.status === 'cancelled' ? 'Closed.' : role === 'asha' ? 'Waiting for the ANM.' : 'Waiting for the ASHA.'}</p> : (
            <div className="space-y-3">
              <Field label="Note (optional)"><textarea className="input py-2" rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
              {next.includes('follow_up_assigned') && <Field label="Follow-up date"><input type="date" className="input" value={due} min={new Date().toISOString().slice(0, 10)} onChange={(e) => setDue(e.target.value)} /></Field>}
              <div className="flex flex-wrap gap-2">
                {next.map((s) => (
                  <button key={s} className={s === 'cancelled' ? 'btn-ghost' : 'btn-primary'} disabled={busy} onClick={() => move(s)}>
                    {s === 'sent' ? 'Send to ANM' : s === 'cancelled' ? 'Cancel referral' : `Mark ${STATUS_LABEL[s].toLowerCase()}`}
                  </button>
                ))}
              </div>
            </div>
          )}
          <p className="mt-3 text-[0.8125rem] text-ink-mute">Version {r.version} · created {ago(r.created_at)}</p>
        </Card>
      </div>
    </Page>
  );
}
