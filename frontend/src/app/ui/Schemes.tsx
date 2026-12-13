/**
 * Government scheme helper. Shows schemes the person is likely eligible for (deterministic first check on the server),
 * why, what to do, the documents to collect, and the official source. "Read aloud" speaks it in the chosen language
 * voice so the ASHA can explain it to the family without reading a pamphlet.
 */
import { CalendarClock, ExternalLink, Landmark, Volume2 } from 'lucide-react';
import { useEffect, useState } from 'react';
import { ApiError, get } from '../api';
import { say } from '../device';
import { useStore } from '../store';
import { Card, Empty, Notice, Spinner } from './kit';

export interface SchemeItem { id: string; name: string; why: string; benefit: string; status?: 'confirmed' | 'potential'; check?: string | null; steps: string[]; documents: string[]; ask?: string | null; next_date?: string; next_date_label?: string; source: { title: string; publisher: string; url: string } }

export function SchemeList({ items }: { items: SchemeItem[] }) {
  const lang = useStore((s) => s.lang);
  const [open, setOpen] = useState<string | null>(items[0]?.id ?? null);
  if (!items.length) return <Empty>No scheme matches this record yet. Update age, pregnancy or programme to check again.</Empty>;
  return (
    <ul className="space-y-2" data-testid="scheme-list">
      {items.map((s) => (
        <li key={s.id} className="rounded-xl border border-rule p-3">
          <button className="flex w-full items-start justify-between gap-2 text-left" onClick={() => setOpen(open === s.id ? null : s.id)} aria-expanded={open === s.id}>
            <span className="min-w-0"><b className="block">{s.name}</b><span className="block text-[0.8125rem] text-ink-mute">{s.why}</span></span>
            <span className="flex shrink-0 flex-col items-end gap-1">
              {s.status && (
                <span className={`pill ${s.status === 'confirmed' ? 'bg-ok/10 text-ok' : 'bg-amber/10 text-amber'}`} data-testid={`scheme-status-${s.id}`}>
                  {s.status === 'confirmed' ? 'Confirmed from record' : 'Potential — verify documents'}
                </span>
              )}
              <span className="pill bg-teal-pale text-brand">{open === s.id ? 'Hide' : 'Details'}</span>
            </span>
          </button>
          {open === s.id && (
            <div className="mt-2 space-y-2 text-cap">
              <p>{s.benefit}</p>
              {s.next_date && <p className="flex items-center gap-1 font-bold text-brand"><CalendarClock size={15} /> {s.next_date_label ? `${s.next_date_label.charAt(0).toUpperCase() + s.next_date_label.slice(1)}: ${s.next_date}` : `Next date: ${s.next_date}`}</p>}
              {s.check && <p className="rounded-lg bg-wash p-2"><b>Verify:</b> {s.check}</p>}
              {s.ask && <Notice>Ask: {s.ask}</Notice>}
              <div><b>What to do</b><ol className="list-decimal pl-5">{s.steps.map((x) => <li key={x}>{x}</li>)}</ol></div>
              <div><b>Documents to collect</b><ul className="list-disc pl-5">{s.documents.map((x) => <li key={x}>{x}</li>)}</ul></div>
              <p className="text-[0.8125rem] text-ink-mute">Source: <a className="font-bold text-brand underline" href={s.source.url} target="_blank" rel="noreferrer">{s.source.title} ({s.source.publisher}) <ExternalLink size={11} className="inline" /></a></p>
              <button className="btn-ghost !min-h-[38px]" onClick={() => void say(`${s.name}. ${s.status === 'potential' ? 'Potential eligibility — verify documents. ' : 'Confirmed from her record. '}${s.benefit} ${s.ask ? 'Ask: ' + s.ask : ''} Documents: ${s.documents.join(', ')}.`, lang)}>
                <Volume2 size={16} /> Read aloud
              </button>
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}

export function SchemesCard({ patientId, className }: { patientId: string; className?: string }) {
  const online = useStore((s) => s.online);
  const [data, setData] = useState<{ items: SchemeItem[]; note: string; reviewed: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    setData(null);
    setErr(null);
    get<{ items: SchemeItem[]; note: string; reviewed: string }>(`/api/patients/${patientId}/schemes`)
      .then(setData)
      .catch((e) => setErr(e instanceof ApiError && e.offline ? 'Offline: scheme check needs the server.' : String((e as Error).message)));
  }, [patientId, online]);
  return (
    <Card title="Government schemes" className={className} aside={<Landmark size={18} className="text-brand" aria-hidden />}>
      {err ? <Notice tone="warn">{err}</Notice> : !data ? <Spinner /> : (
        <>
          <SchemeList items={data.items} />
          <p className="mt-2 text-[0.8125rem] text-ink-mute">{data.note} Reviewed {data.reviewed}.</p>
        </>
      )}
    </Card>
  );
}
