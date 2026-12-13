import { ChevronLeft, ChevronRight, Search } from 'lucide-react';
import { useEffect, useState } from 'react';
import { ApiError, get } from '../api';
import { errText, go, useStore } from '../store';
import { Card, Empty, fmtDate, Notice, Page, RiskPill, Spinner } from '../ui/kit';

export type ProgId = 'ANC' | 'PNC_IMM' | 'NCD' | 'FAMILY';
export const PROG_NAMES: Record<ProgId, string> = { ANC: 'Pregnancy (ANC)', PNC_IMM: 'Immunisation (PNC)', NCD: 'BP screening (NCD)', FAMILY: 'Family survey' };

export interface RecordRow {
  id: string; kind: 'patient' | 'household'; name?: string; head_name?: string; village: string; house_no: string | null; programmes?: string[];
  latest_visit?: { id: string; programme: string; visited_at: string; risk: 'green' | 'amber' | 'red'; status: string; review: string } | null;
  next_followup?: { title: string; due_date: string; overdue: boolean } | null; members?: number; last_survey?: any; is_synthetic?: boolean; version?: number;
}
interface Page_ { total: number; page: number; page_size: number; items: RecordRow[] }

const STATUSES = [
  { id: '', label: 'Any status' }, { id: 'due', label: 'Due today' }, { id: 'overdue', label: 'Overdue' },
  { id: 'pending_review', label: 'Waiting for ANM review' }, { id: 'incomplete', label: 'Incomplete visit' }, { id: 'reviewed', label: 'Reviewed' },
];

/** Server-side filtered, paginated record list. All filtering happens on the server and is scope-checked there. */
export function RecordList({ programme, onPick, actionLabel, allowProgramme = false, externalQ, initialStatus = '' }: {
  programme?: ProgId; onPick: (r: RecordRow) => void; actionLabel?: (r: RecordRow) => string; allowProgramme?: boolean;
  /** set by voice search ("find Kavya Hegde") */
  externalQ?: string; initialStatus?: string;
}) {
  const user = useStore((s) => s.user);
  const villages = user?.role === 'admin' ? useStore.getState().villages : user?.villages ?? [];
  const [prog, setProg] = useState<ProgId | ''>(programme ?? '');
  const [q, setQ] = useState('');
  const [qd, setQd] = useState('');
  const [village, setVillage] = useState('');
  const [status, setStatus] = useState(initialStatus);
  useEffect(() => {
    if (externalQ !== undefined) setQ(externalQ);
  }, [externalQ]);
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [page, setPage] = useState(1);
  const [data, setData] = useState<Page_ | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    const t = setTimeout(() => setQd(q.trim()), 300);
    return () => clearTimeout(t);
  }, [q]);
  useEffect(() => setPage(1), [prog, qd, village, status, from, to]);
  useEffect(() => {
    let live = true;
    setErr(null);
    get<Page_>('/api/records', { programme: (programme ?? prog) || undefined, q: qd || undefined, village_id: village || undefined, status: status || undefined, date_from: from || undefined, date_to: to || undefined, page, page_size: 20 })
      .then((d) => live && setData(d))
      .catch((e) => live && setErr(e instanceof ApiError ? e.message : errText(e)));
    return () => {
      live = false;
    };
  }, [programme, prog, qd, village, status, from, to, page]);

  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;
  const fam = (programme ?? prog) === 'FAMILY';
  return (
    <div data-testid="records">
      <div className="mb-3 flex flex-wrap gap-2">
        <div className="relative min-w-0 flex-1 basis-[200px]">
          <Search className="absolute left-3 top-3 text-ink-mute" size={18} aria-hidden />
          <input className="input pl-10" placeholder="Name, nickname, house no. or village" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search records" data-testid="records-q" />
        </div>
        {allowProgramme && (
          <select className="input !w-auto" value={prog} onChange={(e) => setProg(e.target.value as ProgId | '')} aria-label="Programme">
            <option value="">All programmes</option>
            {(Object.keys(PROG_NAMES) as ProgId[]).map((p) => <option key={p} value={p}>{PROG_NAMES[p]}</option>)}
          </select>
        )}
        <select className="input !w-auto" value={village} onChange={(e) => setVillage(e.target.value)} aria-label="Village">
          <option value="">All villages</option>
          {villages.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
        </select>
        {!fam && (
          <select className="input !w-auto" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status" data-testid="records-status">
            {STATUSES.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
          </select>
        )}
        <label className="flex items-center gap-1 text-cap">From <input type="date" className="input !w-auto" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
        <label className="flex items-center gap-1 text-cap">To <input type="date" className="input !w-auto" value={to} onChange={(e) => setTo(e.target.value)} /></label>
      </div>
      {err && <Notice tone="error">{err}</Notice>}
      {!data ? <Spinner label="Loading…" /> : data.items.length === 0 ? <Empty>No records match.</Empty> : (
        <ul className="divide-y divide-rule rounded-xl border border-rule bg-paper">
          {data.items.map((r) => (
            <li key={r.id}>
              <button className="flex w-full items-center gap-3 px-3 py-2.5 text-left hover:bg-wash" onClick={() => onPick(r)} data-testid="record-row">
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-bold">{r.kind === 'household' ? `House ${r.house_no ?? '—'} · ${r.head_name}` : r.name}</span>
                  <span className="block text-cap text-ink-mute">
                    {[r.village, r.kind === 'patient' && r.house_no && `house ${r.house_no}`, r.programmes?.join(', '), r.kind === 'household' && `${r.members ?? 0} members`,
                      r.kind === 'household' && (r.last_survey ? `surveyed ${fmtDate(r.last_survey.surveyed_on)}` : 'not surveyed'),
                      r.next_followup && `${r.next_followup.overdue ? 'OVERDUE ' : 'next '}${r.next_followup.title} ${fmtDate(r.next_followup.due_date)}`,
                      r.latest_visit?.status === 'incomplete' && 'last visit incomplete',
                      r.latest_visit?.review === 'pending' && 'waiting for review'].filter(Boolean).join(' · ')}
                  </span>
                </span>
                {r.latest_visit && r.latest_visit.risk !== 'green' && <RiskPill level={r.latest_visit.risk} />}
                {actionLabel && <span className="pill bg-wash">{actionLabel(r)}</span>}
              </button>
            </li>
          ))}
        </ul>
      )}
      {data && data.total > data.page_size && (
        <div className="mt-3 flex items-center justify-between">
          <button className="btn-ghost" disabled={page <= 1} onClick={() => setPage(page - 1)}><ChevronLeft size={18} /> Previous</button>
          <span className="text-cap">Page {page} of {pages} · {data.total} records</span>
          <button className="btn-ghost" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next <ChevronRight size={18} /></button>
        </div>
      )}
      {data && data.total <= data.page_size && <p className="mt-2 text-cap text-ink-mute">{data.total} records</p>}
    </div>
  );
}

export default function Records() {
  return (
    <Page title="Records" sub="All programmes. Search and filters run on the server.">
      <Card>
        <RecordList allowProgramme onPick={(r) => (r.kind === 'household' ? go('programme', `FAMILY~${r.id}`) : go('person', r.id))} />
      </Card>
    </Page>
  );
}
