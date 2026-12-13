import { Send } from 'lucide-react';
import { useEffect, useState } from 'react';
import { cx } from '../../components/ui';
import type { RefStatus } from '../api';
import { L } from '../i18n';
import { uuid } from '../local';
import { enqueue, flush, go, refreshReferrals, useStore, villageName } from '../store';
import { ago, Empty, Field, Modal, Notice, Page, StatusPill } from '../ui/kit';

const OPEN: RefStatus[] = ['created', 'sent', 'acknowledged', 'under_review', 'follow_up_assigned'];

export default function Referrals() {
  const { referrals, lang, user, param, patients } = useStore();
  const [tab, setTab] = useState<'open' | 'closed'>('open');
  const [newFor, setNewFor] = useState<{ pid: string; vid: string | null } | null>(null);
  useEffect(() => {
    void refreshReferrals();
    if (param?.startsWith('new:')) {
      const [, pid, vid] = param.split(':');
      setNewFor({ pid, vid: vid || null });
    }
  }, [param]);
  const list = referrals.filter((r) => (tab === 'open' ? OPEN.includes(r.status) : !OPEN.includes(r.status))).sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  const urg = { emergency: 'bg-danger text-white', urgent: 'bg-amber-pale text-amber', routine: 'bg-wash text-ink-soft' };
  return (
    <Page title={L(lang, 'referrals')} sub={user?.role === 'anm' ? 'Referrals sent to you by ASHA workers in your villages' : 'Referrals you sent and their status'}>
      <div className="mb-3 flex gap-2">
        <button className={tab === 'open' ? 'btn-primary' : 'btn-ghost'} onClick={() => setTab('open')}>Open ({referrals.filter((r) => OPEN.includes(r.status)).length})</button>
        <button className={tab === 'closed' ? 'btn-primary' : 'btn-ghost'} onClick={() => setTab('closed')}>Closed</button>
      </div>
      {list.length === 0 ? <Empty>No referrals here.</Empty> : (
        <ul className="grid grid-cols-1 gap-2 md:grid-cols-2">
          {list.map((r) => (
            <li key={r.id} className="min-w-0">
              <button className="card w-full min-w-0 p-3 text-left hover:border-teal" onClick={() => go('referral', r.id)}>
                <div className="flex items-center justify-between gap-2">
                  <span className="min-w-0 truncate font-bold">{r.patient_name}</span>
                  <span className={cx('pill', urg[r.urgency])}>{r.urgency}</span>
                </div>
                <div className="mt-1 flex items-center justify-between gap-2 text-cap text-ink-mute">
                  <span className="min-w-0 truncate">{villageName(r.village_id)}{r.facility_name ? ` → ${r.facility_name}` : ''}</span>
                  <StatusPill status={r.status} />
                </div>
                <div className="mt-1 break-words text-[0.8125rem] text-ink-mute">{r.reasons.map((x) => x.text).join('; ') || r.note || '—'} · updated {ago(r.updated_at)}</div>
              </button>
            </li>
          ))}
        </ul>
      )}
      {newFor && <NewReferral pid={newFor.pid} vid={newFor.vid} name={patients.find((p) => p.id === newFor.pid)?.name ?? ''} onClose={() => (setNewFor(null), go('referrals'))} />}
    </Page>
  );
}

function NewReferral({ pid, vid, name, onClose }: { pid: string; vid: string | null; name: string; onClose: () => void }) {
  const [urgency, setUrgency] = useState<'emergency' | 'urgent' | 'routine'>('urgent');
  const [facility, setFacility] = useState('');
  const [note, setNote] = useState('');
  const [ok, setOk] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function send() {
    const op = await enqueue('referral.create', { client_uuid: uuid(), patient_id: pid, visit_id: vid, urgency, facility_name: facility || null, note: note || null, send_now: true }, `Referral · ${name}`);
    const r = navigator.onLine ? (await flush()).find((x) => x.op_id === op.op_id) : undefined;
    if (r && r.status !== 'applied' && r.status !== 'duplicate') return setErr(typeof r.error === 'string' ? r.error : r.error?.message ?? 'Rejected');
    if (r) go('referral', r.result.referral.id);
    else onClose();
  }
  return (
    <Modal open onClose={onClose} title={`Refer ${name}`}>
      <div className="space-y-3">
        <Field label="Urgency"><select className="input" value={urgency} onChange={(e) => setUrgency(e.target.value as any)}><option value="emergency">Emergency</option><option value="urgent">Urgent</option><option value="routine">Routine</option></select></Field>
        <Field label="Facility (optional)"><input className="input" value={facility} onChange={(e) => setFacility(e.target.value)} /></Field>
        <Field label="Note for the ANM"><textarea className="input py-2" rows={3} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
        <label className="flex items-start gap-3"><input type="checkbox" className="mt-1 h-5 w-5" checked={ok} onChange={(e) => setOk(e.target.checked)} /><span>Share this person's details and visit findings with the ANM.</span></label>
        {err && <Notice tone="error">{err}</Notice>}
        <button className="btn-danger w-full" disabled={!ok} onClick={send}><Send size={18} /> Send referral</button>
      </div>
    </Modal>
  );
}
