import { useEffect, useState } from 'react';
import { ApiError, get, type User } from '../api';
import { ago, Card, Empty, Notice, Page, Spinner } from '../ui/kit';

type W = User & { visits_30d: number; flagged_30d: number; last_visit_at: string | null };
export default function Workers() {
  const [list, setList] = useState<W[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    get<W[]>('/api/anm/workers').then(setList, (e) => setErr(e instanceof ApiError ? e.message : String(e)));
  }, []);
  return (
    <Page title="ASHA workers" sub="Activity in the last 30 days">
      {err && <Notice tone="error">{err}</Notice>}
      {!list ? <Spinner /> : list.length === 0 ? <Empty>No ASHA workers in your villages yet.</Empty> : (
        <Card className="overflow-x-auto">
          <table className="w-full min-w-[560px] text-left text-cap">
            <thead><tr className="text-ink-mute"><th className="py-1">Name</th><th>Villages</th><th>Visits</th><th>Flagged</th><th>Last visit</th><th>Status</th></tr></thead>
            <tbody>{list.map((w) => (
              <tr key={w.id} className="border-t border-rule">
                <td className="py-2 font-bold">{w.name ?? w.phone_masked}</td><td>{w.villages.map((v) => v.name).join(', ')}</td><td>{w.visits_30d}</td><td>{w.flagged_30d}</td>
                <td>{w.last_visit_at ? ago(w.last_visit_at) : 'never'}</td><td>{w.status}</td>
              </tr>
            ))}</tbody>
          </table>
        </Card>
      )}
    </Page>
  );
}
