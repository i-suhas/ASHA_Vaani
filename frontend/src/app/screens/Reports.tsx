import { Download } from 'lucide-react';
import { useEffect, useState } from 'react';
import { ApiError, get, request } from '../api';
import { L } from '../i18n';
import { toast, useStore } from '../store';
import { Card, Empty, Notice, Page, RiskPill, Spinner } from '../ui/kit';

export default function Reports() {
  const { lang, user } = useStore();
  const today = new Date().toISOString().slice(0, 10);
  const [start, setStart] = useState(new Date(Date.now() - 30 * 864e5).toISOString().slice(0, 10));
  const [end, setEnd] = useState(today);
  const [d, setD] = useState<{ summary: any; rows: any[] } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    setD(null);
    get('/api/reports', { start, end }).then(setD, (e) => setErr(e instanceof ApiError ? e.message : String(e)));
  }, [start, end]);
  async function csv() {
    try {
      const r = await request<Response>('GET', `/api/reports?format=csv&start=${start}&end=${end}`, undefined, { raw: true });
      const url = URL.createObjectURL(await r.blob());
      const a = Object.assign(document.createElement('a'), { href: url, download: `asha-vaani-${start}-${end}.csv` });
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    }
  }
  return (
    <Page title={L(lang, 'reports')} sub={user?.role === 'asha' ? 'Your own visits' : user?.role === 'admin' ? 'All villages — names removed' : 'Your villages'}
      actions={<button className="btn-primary" onClick={csv}><Download size={18} /> CSV</button>}>
      <div className="mb-3 flex flex-wrap gap-2">
        <label className="field-label flex items-center gap-2">From <input type="date" className="input !w-auto" value={start} max={end} onChange={(e) => setStart(e.target.value)} /></label>
        <label className="field-label flex items-center gap-2">To <input type="date" className="input !w-auto" value={end} max={today} onChange={(e) => setEnd(e.target.value)} /></label>
      </div>
      {err && <Notice tone="error">{err}</Notice>}
      {!d ? <Spinner /> : (
        <>
          <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-4">
            {[['Visits', d.summary.visits], ['Urgent', d.summary.by_risk.red], ['Review', d.summary.by_risk.amber], ['Routine', d.summary.by_risk.green]].map(([l, n]) => (
              <div key={l} className="card p-4"><span className="block text-hero font-bold">{n}</span><span className="text-cap text-ink-mute">{l}</span></div>
            ))}
          </div>
          <Card className="overflow-x-auto">
            {d.rows.length === 0 ? <Empty>No visits in this period.</Empty> : (
              <table className="w-full min-w-[700px] text-left text-cap">
                <thead><tr className="text-ink-mute"><th className="py-1">Date (IST)</th><th>Village</th>{user?.role !== 'admin' && <th>Person</th>}<th>Programme</th><th>BP</th><th>Symptoms</th><th>Level</th><th>Rules</th></tr></thead>
                <tbody>{d.rows.slice(0, 300).map((r, i) => (
                  <tr key={i} className="border-t border-rule"><td className="py-1.5">{r.visit_date_ist}</td><td>{r.village}</td>{user?.role !== 'admin' && <td>{r.patient}</td>}<td>{r.programme}</td><td>{r.bp}</td><td>{r.symptoms.replace(/;/g, ', ')}</td><td><RiskPill level={r.risk} /></td><td><code>{r.rules}</code></td></tr>
                ))}</tbody>
              </table>
            )}
          </Card>
        </>
      )}
    </Page>
  );
}
