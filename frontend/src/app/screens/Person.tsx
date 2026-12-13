import { History, LocateFixed, Mic, Pencil, Send } from 'lucide-react';
import { useEffect, useState } from 'react';
import raw from '../../config/deployment.json';
import type { DeploymentConfig } from '../../types';
import { ApiError, get, post, type Appointment, type Household, type Patient, type Visit } from '../api';
import { getPosition, LocationError } from '../device';
import { L } from '../i18n';
import { local } from '../local';
import { go, refreshAll, toast, useStore, villageName } from '../store';
import { ago, Card, Empty, Field, fmtDate, Modal, Notice, Page, RiskPill, RuleExplain, Spinner } from '../ui/kit';
import { SchemesCard } from '../ui/Schemes';

const cfg = raw as unknown as DeploymentConfig;
type Detail = Patient & { household: Household; visits: Visit[]; measurements: { kind: string; value: number; at: string }[]; appointments: Appointment[]; consents: { purpose: string; granted: boolean; at: string }[] };

export default function Person({ id }: { id: string | null }) {
  const { lang, user } = useStore();
  const [d, setD] = useState<Detail | null>(null);
  const [cachedAt, setCachedAt] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [locBusy, setLocBusy] = useState(false);
  const [tl, setTl] = useState<Timeline | null>(null);
  const [fix, setFix] = useState<Visit | null>(null);

  async function load() {
    if (!id) return;
    try {
      const r = await get<Detail>(`/api/patients/${id}`);
      setD(r);
      get<Timeline>(`/api/patients/${id}/timeline`).then(setTl, () => undefined);
      setCachedAt(null);
      void local.setCache(`person:${id}`, r);
    } catch (e) {
      const c = await local.getCache<Detail>(`person:${id}`);
      if (c) (setD(c.data), setCachedAt(c.at));
      else setErr(e instanceof ApiError ? e.message : String(e));
    }
  }
  useEffect(() => {
    void load();
  }, [id]);

  async function saveLocation() {
    if (!d) return;
    setLocBusy(true);
    try {
      const p = await getPosition();
      if (p.accuracy_m && p.accuracy_m > 100 && !confirm(`GPS accuracy is ±${p.accuracy_m} m. Save anyway?`)) return;
      await post(`/api/households/${d.household.id}/location`, { lat: p.lat, lng: p.lng, accuracy_m: p.accuracy_m, captured_at: p.at, source: 'gps' });
      toast(`House location saved (±${p.accuracy_m} m).`, 'ok');
      void load();
      void refreshAll();
    } catch (e) {
      toast(e instanceof LocationError || e instanceof ApiError ? e.message : String(e), 'warn', 6000);
    } finally {
      setLocBusy(false);
    }
  }

  if (err) return <Page title="Person"><Notice tone="error">{err}</Notice></Page>;
  if (!d) return <Page title="Person"><Spinner label="Loading…" /></Page>;
  const label = (id: string) => cfg.lexicon.find((e) => e.id === id)?.label[lang] ?? id;
  const sys = d.measurements.filter((m) => m.kind === 'bp_systolic');
  const dia = d.measurements.filter((m) => m.kind === 'bp_diastolic');

  return (
    <Page title={d.name} sub={[villageName(d.village_id), d.birth_year && `born ${d.birth_year}`, d.relation, d.programmes.join(', ')].filter(Boolean).join(' · ')}
      actions={user?.role === 'asha' && (<>
        <button className="btn-primary" onClick={() => go('visit', d.id)}><Mic size={18} /> {L(lang, 'record')}</button>
      </>)}>
      {cachedAt && <Notice tone="warn" className="mb-3">{L(lang, 'offline_note')} ({ago(cachedAt)})</Notice>}
      {d.is_synthetic && <Notice className="mb-3">Synthetic demonstration record — not a real person.</Notice>}
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Details" className="lg:col-span-1">
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-cap">
            <dt className="text-ink-mute">Household</dt><dd>{d.household.head_name}{d.household.house_no ? ` · ${d.household.house_no}` : ''}</dd>
            {d.edd_date && (<><dt className="text-ink-mute">Expected delivery</dt><dd>{fmtDate(d.edd_date)}</dd></>)}
            <dt className="text-ink-mute">Mobile</dt><dd>{d.phone ?? '—'}</dd>
            <dt className="text-ink-mute">Consent</dt><dd>{d.consents.filter((c) => c.granted).map((c) => c.purpose.replace('_', ' ')).join(', ') || 'none recorded'}</dd>
            <dt className="text-ink-mute">House location</dt>
            <dd>{d.household.location ? `±${d.household.location.accuracy_m ?? '?'} m · ${d.household.location.source} · ${ago(d.household.location.at)}` : 'not saved'}</dd>
          </dl>
          {user?.role !== 'admin' && <button className="btn-ghost mt-3 w-full" onClick={saveLocation} disabled={locBusy}><LocateFixed size={18} /> {locBusy ? 'Getting GPS…' : L(lang, 'save_location')}</button>}
        </Card>
        <SchemesCard patientId={d.id} className="lg:col-span-1" />
        <Card title="BP over time" className="lg:col-span-2">
          {sys.length < 2 ? <Empty>At least two BP readings are needed for a trend.</Empty> : <BpChart sys={sys} dia={dia} />}
        </Card>
        <Card title="Upcoming" className="lg:col-span-1">
          {d.appointments.filter((a) => a.status === 'scheduled').length === 0 ? <Empty>Nothing scheduled.</Empty> : (
            <ul className="space-y-1">{d.appointments.filter((a) => a.status === 'scheduled').map((a) => <li key={a.id} className="flex justify-between gap-2 text-cap"><span>{a.title}</span><span className="text-ink-mute">{fmtDate(a.due_date)}</span></li>)}</ul>
          )}
        </Card>
        <Card title={`Visits (${d.visits.length})`} className="lg:col-span-2">
          {d.visits.length === 0 ? <Empty>No visits yet.</Empty> : (
            <ul className="space-y-3">
              {d.visits.map((v) => (
                <li key={v.id} className="rounded-xl border border-rule p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-bold">{fmtDate(v.visited_at)} · {v.programme}</span>
                    <span className="flex items-center gap-2">{v.status === 'incomplete' && <span className="pill bg-amber-pale">incomplete: {(v.missing_fields ?? []).join(', ')}</span>}{(v.version ?? 1) > 1 && <span className="pill bg-wash">corrected v{v.version}</span>}<RiskPill level={v.risk.level} />{v.review.status === 'reviewed' && <span className="pill bg-teal-pale text-brand">ANM: {v.review.action?.replace('_', ' ')}</span>}</span>
                  </div>
                  <p className="mt-1 text-cap">
                    {v.fields.map((f: any) => f.field === 'bp' ? `BP ${f.value.systolic}/${f.value.diastolic}` : f.field === 'gestational_month' ? `${f.value} months` : f.field === 'weight_kg' ? `${f.value} kg` : f.field === 'hb' ? `Hb ${f.value}` : `${f.negated ? 'no ' : ''}${label(f.value)}`).join(' · ')}
                  </p>
                  {v.risk.matched.length > 0 && <details className="mt-2"><summary className="cursor-pointer text-cap font-bold">{L(lang, 'why_alert')}</summary><div className="mt-2"><RuleExplain matches={v.risk.matched} /></div></details>}
                  {v.review.note && <p className="mt-1 text-cap text-ink-soft">ANM note: {v.review.note}</p>}
                  {(() => {
                    const revs = tl?.visits.find((x) => x.id === v.id)?.revisions ?? [];
                    return revs.length > 0 && (
                      <details className="mt-2"><summary className="cursor-pointer text-cap font-bold"><History size={14} className="mr-1 inline" />Change history ({revs.length})</summary>
                        <ul className="mt-1 space-y-1 text-cap">{revs.map((r: any) => <li key={r.revision}>v{r.revision} · {fmtDate(r.at)} · {r.reason}{r.changes ? ` · ${Object.keys(r.changes).join(', ')}` : ''}</li>)}</ul>
                      </details>
                    );
                  })()}
                  {user?.role === 'asha' && user.id === v.asha_id && <button className="btn-ghost mt-2 mr-2 !min-h-[36px]" onClick={() => setFix(v)}><Pencil size={16} /> Correct</button>}
                  {user?.role === 'asha' && v.risk.level !== 'green' && <button className="btn-ghost mt-2 !min-h-[36px]" onClick={() => go('referrals', `new:${d.id}:${v.id}`)}><Send size={16} /> {L(lang, 'refer_now')}</button>}
                </li>
              ))}
            </ul>
          )}
        </Card>
        {tl && tl.vaccinations.length > 0 && (
          <Card title={`Vaccinations (${tl.vaccinations.length})`} className="lg:col-span-1">
            <ul className="space-y-1 text-cap">{tl.vaccinations.map((x: any) => <li key={x.id} className="flex justify-between gap-2"><span>{x.vaccine.toUpperCase()}{x.dose ? ` · dose ${x.dose}` : ''} · {x.status}</span><span className="text-ink-mute">{fmtDate(x.administered_on)}</span></li>)}</ul>
          </Card>
        )}
      </div>
      {fix && <CorrectVisit visit={fix} onClose={() => setFix(null)} onDone={() => (setFix(null), void load())} />}
    </Page>
  );
}

type Timeline = { visits: (Visit & { revisions: any[] })[]; vaccinations: any[]; alerts: any[] };

/** Correct a saved visit: the original stays as a revision, a reason is required, and the server re-checks the rules. */
function CorrectVisit({ visit, onClose, onDone }: { visit: Visit; onClose: () => void; onDone: () => void }) {
  const cur = (f: string) => visit.fields.find((x: any) => x.field === f && !x.negated)?.value;
  const bp0 = cur('bp');
  const [sys, setSys] = useState(bp0 ? String(bp0.systolic) : '');
  const [dia, setDia] = useState(bp0 ? String(bp0.diastolic) : '');
  const [month, setMonth] = useState(cur('gestational_month') != null ? String(cur('gestational_month')) : '');
  const [weight, setWeight] = useState(cur('weight_kg') != null ? String(cur('weight_kg')) : '');
  const [hb, setHb] = useState(cur('hb') != null ? String(cur('hb')) : '');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const fields: { field: string; value: unknown }[] = [];
  if (sys && dia && (String(bp0?.systolic) !== sys || String(bp0?.diastolic) !== dia)) fields.push({ field: 'bp', value: { systolic: +sys, diastolic: +dia } });
  if (month && month !== String(cur('gestational_month') ?? '')) fields.push({ field: 'gestational_month', value: +month });
  if (weight && weight !== String(cur('weight_kg') ?? '')) fields.push({ field: 'weight_kg', value: +weight });
  if (hb && hb !== String(cur('hb') ?? '')) fields.push({ field: 'hb', value: +hb });
  async function save() {
    setBusy(true);
    setErr(null);
    try {
      const r = await post<any>(`/api/visits/${visit.id}/correct`, { version: visit.version ?? 1, reason, fields: fields.map((f) => ({ ...f, source: 'manual' })) });
      toast(`Corrected. Rule check: ${r.visit?.risk?.level ?? 'done'}.`, 'ok');
      onDone();
    } catch (e) {
      setErr(e instanceof ApiError && e.status === 409 ? 'This visit changed on another device. Close and open again.' : e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal open onClose={onClose} title={`Correct visit of ${fmtDate(visit.visited_at)}`}>
      {err && <Notice tone="error" className="mb-2">{err}</Notice>}
      <div className="grid gap-2 sm:grid-cols-2">
        <Field label="BP (mmHg)"><div className="flex items-center gap-2"><input className="input" inputMode="numeric" value={sys} onChange={(e) => setSys(e.target.value.replace(/\D/g, ''))} aria-label="Systolic" /><b>/</b><input className="input" inputMode="numeric" value={dia} onChange={(e) => setDia(e.target.value.replace(/\D/g, ''))} aria-label="Diastolic" /></div></Field>
        {visit.programme === 'ANC' && <Field label="Months pregnant"><input className="input" inputMode="numeric" value={month} onChange={(e) => setMonth(e.target.value.replace(/\D/g, ''))} /></Field>}
        <Field label="Weight (kg)"><input className="input" inputMode="decimal" value={weight} onChange={(e) => setWeight(e.target.value.replace(/[^\d.]/g, ''))} /></Field>
        <Field label="Hb (g/dL)"><input className="input" inputMode="decimal" value={hb} onChange={(e) => setHb(e.target.value.replace(/[^\d.]/g, ''))} /></Field>
        <Field label="Reason (required)"><input className="input" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={300} placeholder="e.g. misheard reading" /></Field>
      </div>
      <p className="mt-2 text-cap text-ink-mute">The original values are kept in the change history. If the corrected values need review, your ANM is alerted again.</p>
      <button className="btn-primary mt-3" disabled={busy || fields.length === 0 || reason.trim().length < 3} onClick={save}>{busy ? '…' : `Save correction (${fields.length})`}</button>
    </Modal>
  );
}

/** Systolic and diastolic readings with the 140/90 review line. Two series, direct labels, one axis. */
function BpChart({ sys, dia }: { sys: { value: number; at: string }[]; dia: { value: number; at: string }[] }) {
  const W = 560, H = 200, P = { l: 36, r: 100, t: 12, b: 26 };
  const ts = sys.map((s) => new Date(s.at).getTime());
  const t0 = Math.min(...ts), t1 = Math.max(...ts) || t0 + 1;
  const lo = 50, hi = Math.max(180, ...sys.map((s) => s.value + 10));
  const x = (t: number) => P.l + ((t - t0) / (t1 - t0 || 1)) * (W - P.l - P.r);
  const y = (v: number) => P.t + (1 - (v - lo) / (hi - lo)) * (H - P.t - P.b);
  const path = (pts: { value: number; at: string }[]) => pts.map((p, i) => `${i ? 'L' : 'M'}${x(new Date(p.at).getTime()).toFixed(1)},${y(p.value).toFixed(1)}`).join('');
  const last = (pts: { value: number; at: string }[]) => pts[pts.length - 1];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={`Blood pressure readings: ${sys.map((s, i) => `${s.value}/${dia[i]?.value ?? '?'}`).join(', ')}`}>
      {[60, 90, 120, 140, 160].filter((v) => v < hi).map((v) => (
        <g key={v}>
          <line x1={P.l} x2={W - P.r} y1={y(v)} y2={y(v)} stroke="rgb(var(--rule))" strokeDasharray={v === 140 || v === 90 ? '4 4' : undefined} strokeWidth={1} />
          <text x={P.l - 6} y={y(v) + 4} textAnchor="end" fontSize="11" fill="rgb(var(--ink-mute))">{v}</text>
        </g>
      ))}
      <path d={path(sys)} fill="none" stroke="rgb(var(--brand))" strokeWidth={2} />
      <path d={path(dia)} fill="none" stroke="rgb(var(--accent))" strokeWidth={2} />
      {sys.map((p) => <circle key={'s' + p.at} cx={x(new Date(p.at).getTime())} cy={y(p.value)} r={4} fill="rgb(var(--brand))" stroke="rgb(var(--paper))" strokeWidth={2}><title>{`Systolic ${p.value} · ${fmtDate(p.at)}`}</title></circle>)}
      {dia.map((p) => <circle key={'d' + p.at} cx={x(new Date(p.at).getTime())} cy={y(p.value)} r={4} fill="rgb(var(--accent))" stroke="rgb(var(--paper))" strokeWidth={2}><title>{`Diastolic ${p.value} · ${fmtDate(p.at)}`}</title></circle>)}
      <text x={W - P.r + 6} y={y(last(sys).value) + 4} fontSize="12" fill="rgb(var(--ink))">Systolic {last(sys).value}</text>
      {dia.length > 0 && <text x={W - P.r + 6} y={y(last(dia).value) + 4} fontSize="12" fill="rgb(var(--ink))">Diastolic {last(dia).value}</text>}
      <text x={P.l} y={H - 6} fontSize="11" fill="rgb(var(--ink-mute))">{fmtDate(sys[0].at)}</text>
      <text x={W - P.r} y={H - 6} fontSize="11" textAnchor="end" fill="rgb(var(--ink-mute))">{fmtDate(last(sys).at)}</text>
    </svg>
  );
}
