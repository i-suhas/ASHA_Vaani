import { useEffect, useState } from 'react';
import { cx } from '../../components/ui';
import { ApiError, get } from '../api';
import { go, useStore } from '../store';
import { ago, Card, Notice, Page, Spinner } from '../ui/kit';

interface Dash {
  period_days: number; visits: number; by_risk: { red: number; amber: number; green: number }; pending_review: number; median_review_hours: number | null;
  referrals_by_status: Record<string, number>; overdue_referrals: number; vaccines_due_7d: number;
  coverage: { village_id: string; village: string; patients: number; visited_30d: number; pct: number | null }[]; computed_at: string;
}

export default function AnmDashboard() {
  const notices = useStore((s) => s.notices);
  const [d, setD] = useState<Dash | null>(null);
  const [days, setDays] = useState(30);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    get<Dash>('/api/anm/dashboard', { days }).then(setD, (e) => setErr(e instanceof ApiError ? e.message : String(e)));
  }, [days, notices.length]);
  if (err) return <Page title="Dashboard"><Notice tone="error">{err}</Notice></Page>;
  if (!d) return <Page title="Dashboard"><Spinner /></Page>;
  const Stat = ({ n, label, tone, onClick }: { n: number | string; label: string; tone?: string; onClick?: () => void }) => (
    <button onClick={onClick} disabled={!onClick} className="card p-4 text-left enabled:hover:border-teal">
      <span className={cx('block text-hero font-bold', tone)}>{n}</span>
      <span className="block text-cap text-ink-mute">{label}</span>
    </button>
  );
  return (
    <Page title="Dashboard" sub={`Computed from live records ${ago(d.computed_at)}.`}
      actions={<select className="input !w-auto" value={days} onChange={(e) => setDays(+e.target.value)} aria-label="Period">{[7, 30, 90].map((x) => <option key={x} value={x}>Last {x} days</option>)}</select>}>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat n={d.pending_review} label="Visits waiting for your review" tone={d.pending_review ? 'text-danger' : ''} onClick={() => go('review')} />
        <Stat n={d.overdue_referrals} label="Referrals not acknowledged in time (2 h urgent / 24 h routine)" tone={d.overdue_referrals ? 'text-danger' : ''} onClick={() => go('referrals')} />
        <Stat n={d.vaccines_due_7d} label="Vaccinations due in 7 days" />
        <Stat n={d.median_review_hours != null ? `${d.median_review_hours} h` : '—'} label="Median time to review a flagged visit" />
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card title={`Visits (${d.visits})`}>
          <Bars rows={[['Urgent', d.by_risk.red, 'bg-danger'], ['Review', d.by_risk.amber, 'bg-amber'], ['Routine', d.by_risk.green, 'bg-ok']]} />
        </Card>
        <Card title="Referrals">
          <Bars rows={Object.entries(d.referrals_by_status).map(([k, v]) => [k.replace(/_/g, ' '), v, 'bg-brand'])} />
        </Card>
        <Card title="Coverage — people visited in the last 30 days" className="lg:col-span-2">
          {d.coverage.length === 0 ? <p className="text-ink-mute">No villages assigned.</p> : (
            <table className="w-full text-left text-cap">
              <thead><tr className="text-ink-mute"><th className="py-1">Village</th><th>Registered</th><th>Visited</th><th className="w-1/3">Coverage</th></tr></thead>
              <tbody>{d.coverage.map((c) => (
                <tr key={c.village_id} className="border-t border-rule"><td className="py-2 font-bold">{c.village}</td><td>{c.patients}</td><td>{c.visited_30d}</td>
                  <td><div className="flex items-center gap-2"><div className="h-2 flex-1 rounded-full bg-wash"><div className="h-2 rounded-full bg-teal" style={{ width: `${c.pct ?? 0}%` }} /></div><span className="w-10 text-right">{c.pct ?? '—'}%</span></div></td></tr>
              ))}</tbody>
            </table>
          )}
        </Card>
      </div>
    </Page>
  );
}

function Bars({ rows }: { rows: [string, number, string][] }) {
  const max = Math.max(1, ...rows.map((r) => r[1]));
  return (
    <ul className="space-y-2">
      {rows.map(([l, n, c]) => (
        <li key={l} className="grid grid-cols-[120px_1fr_40px] items-center gap-2 text-cap">
          <span className="capitalize">{l}</span>
          <span className="h-3 rounded-full bg-wash"><span className={cx('block h-3 rounded-full', c)} style={{ width: `${(n / max) * 100}%` }} /></span>
          <span className="text-right font-bold">{n}</span>
        </li>
      ))}
    </ul>
  );
}
