import { useEffect, useState } from 'react';
import raw from '../../config/deployment.json';
import type { DeploymentConfig } from '../../types';
import { ApiError, get, post, type Visit } from '../api';
import { go, refreshAll, toast, useStore, villageName } from '../store';
import { ago, Card, Empty, Notice, Page, RiskPill, RuleExplain, Spinner } from '../ui/kit';

const cfg = raw as unknown as DeploymentConfig;
type V = Visit & { patient_name: string | null };
const ACTIONS = [['acknowledged', 'Seen — no change'], ['visit_today', 'I will visit today'], ['refer_phc', 'Refer to PHC'], ['refer_chc', 'Refer to CHC / FRU'], ['call_108', 'Call 108 now'], ['no_action', 'No action needed']] as const;

export default function Review() {
  const notices = useStore((s) => s.notices);
  const [list, setList] = useState<V[] | null>(null);
  const [tab, setTab] = useState<'pending' | 'reviewed'>('pending');
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const load = () => get<V[]>('/api/visits', { flagged: true, review_status: tab }).then(setList, (e) => setErr(e instanceof ApiError ? e.message : String(e)));
  useEffect(() => {
    void load();
  }, [tab, notices.length]);

  async function review(v: V, action: string) {
    try {
      await post(`/api/visits/${v.id}/review`, { action, note: notes[v.id] || null });
      toast('Review saved. The ASHA has been notified.', 'ok');
      void load();
      void refreshAll();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    }
  }
  const label = (id: string) => cfg.lexicon.find((e) => e.id === id)?.label.en ?? id;
  return (
    <Page title="Flagged visits" sub="Visits where a rule matched. Urgent first.">
      <div className="mb-3 flex gap-2">
        <button className={tab === 'pending' ? 'btn-primary' : 'btn-ghost'} onClick={() => setTab('pending')}>Waiting</button>
        <button className={tab === 'reviewed' ? 'btn-primary' : 'btn-ghost'} onClick={() => setTab('reviewed')}>Reviewed</button>
      </div>
      {err && <Notice tone="error">{err}</Notice>}
      {!list ? <Spinner /> : list.length === 0 ? <Empty>Nothing here.</Empty> : (
        <div className="grid gap-3 xl:grid-cols-2">
          {[...list].sort((a, b) => (a.risk.level === 'red' ? 0 : 1) - (b.risk.level === 'red' ? 0 : 1) || b.visited_at.localeCompare(a.visited_at)).map((v) => (
            <Card key={v.id}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <button className="text-lead font-bold underline-offset-2 hover:underline" onClick={() => go('person', v.patient_id)}>{v.patient_name}</button>
                <RiskPill level={v.risk.level} />
              </div>
              <p className="text-cap text-ink-mute">{villageName(v.village_id)} · {v.programme} · {ago(v.visited_at)}</p>
              <p className="mt-1 text-cap">{v.fields.map((f: any) => f.field === 'bp' ? `BP ${f.value.systolic}/${f.value.diastolic}` : f.field === 'gestational_month' ? `${f.value} months` : f.field === 'weight_kg' ? `${f.value} kg` : f.field === 'hb' ? `Hb ${f.value}` : `${f.negated ? 'no ' : ''}${label(f.value)}`).join(' · ')}</p>
              <div className="mt-2"><RuleExplain matches={v.risk.matched} /></div>
              {tab === 'pending' ? (
                <div className="mt-3 space-y-2">
                  <textarea className="input py-2" rows={2} placeholder="Note to the ASHA (optional)" value={notes[v.id] ?? ''} onChange={(e) => setNotes({ ...notes, [v.id]: e.target.value })} aria-label="Note" />
                  <div className="flex flex-wrap gap-2">{ACTIONS.map(([a, l]) => <button key={a} className={a === 'call_108' ? 'btn-danger' : 'btn-ghost'} onClick={() => review(v, a)}>{l}</button>)}</div>
                </div>
              ) : <p className="mt-2 text-cap"><b>Reviewed:</b> {v.review.action?.replace(/_/g, ' ')} {v.review.note ? `— ${v.review.note}` : ''} · {ago(v.review.at)}</p>}
            </Card>
          ))}
        </div>
      )}
    </Page>
  );
}
