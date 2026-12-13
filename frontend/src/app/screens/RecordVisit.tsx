/**
 * Record a visit: pick the person → speak or type → the on-device extractor fills a form → the ASHA checks every value
 * → explicit confirmation → saved through the sync queue (works offline). The server re-validates the values and
 * computes the risk level itself; the on-screen level before saving is a preview from the same rule file.
 */
import { AlertTriangle, ArrowLeft, Check, Search, Send } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import raw from '../../config/deployment.json';
import { cx } from '../../components/ui';
import { extract, type ExtractionResult } from '../../services/extractionEngine';
import { evaluateRisk, riskInputFromFields } from '../../services/riskEngine';
import type { Beneficiary, DeploymentConfig, ExtractedField, ProgramId } from '../../types';
import type { Patient, Referral, Visit } from '../api';
import { say } from '../device';
import { L } from '../i18n';
import { uuid } from '../local';
import { enqueue, flush, go, useStore, villageName } from '../store';
import { Card, Empty, Field, Notice, Page, RiskPill, RuleExplain } from '../ui/kit';
import { VoiceInput } from '../ui/VoiceInput';

const cfg = raw as unknown as DeploymentConfig;
const PROG_LABEL: Record<ProgramId, string> = { ANC: 'Pregnancy (ANC)', PNC_IMM: 'Newborn & immunisation', NCD: 'BP / sugar screening (NCD)' };

export function asBeneficiary(p: Patient): Beneficiary {
  return {
    ben_id: p.id, district_id: '', name: p.name, aliases: p.aliases ?? [], age: p.birth_year ? new Date().getFullYear() - p.birth_year : 0,
    program: (p.programmes[0] ?? 'ANC') as ProgramId, village: villageName(p.village_id), rch_id: '',
  };
}

interface Form {
  sys: string; dia: string; month: string; weight: string; hb: string;
  symptoms: Set<string>; negated: Set<string>; medicines: Set<string>; vaccines: Set<string>;
}
const emptyForm = (): Form => ({ sys: '', dia: '', month: '', weight: '', hb: '', symptoms: new Set(), negated: new Set(), medicines: new Set(), vaccines: new Set() });

function formFromFields(fields: ExtractedField[]): Form {
  const f = emptyForm();
  for (const x of fields) {
    if (x.field === 'bp') (f.sys = String(x.value.systolic)), (f.dia = String(x.value.diastolic));
    if (x.field === 'gestational_month') f.month = String(x.value);
    if (x.field === 'weight_kg') f.weight = String(x.value);
    if (x.field === 'hb') f.hb = String(x.value);
    if (x.field === 'symptom') (x.negated ? f.negated : f.symptoms).add(x.value);
    if (x.field === 'medicine' && !x.negated) f.medicines.add(x.value);
    if (x.field === 'vaccine' && !x.negated) f.vaccines.add(x.value);
  }
  return f;
}

function fieldsFromForm(f: Form, evidence: Map<string, string>): ExtractedField[] {
  const out: ExtractedField[] = [];
  const ev = (k: string) => evidence.get(k) ?? '';
  const src = (k: string) => (evidence.has(k) ? 'local' : 'tap_edit') as ExtractedField['source'];
  if (f.sys && f.dia) out.push({ field: 'bp', value: { systolic: +f.sys, diastolic: +f.dia }, evidence_span: ev('bp'), confidence: 1, source: src('bp') });
  if (f.month) out.push({ field: 'gestational_month', value: +f.month, evidence_span: ev('gestational_month'), confidence: 1, source: src('gestational_month') });
  if (f.weight) out.push({ field: 'weight_kg', value: +f.weight, evidence_span: ev('weight_kg'), confidence: 1, source: src('weight_kg') });
  if (f.hb) out.push({ field: 'hb', value: +f.hb, evidence_span: ev('hb'), confidence: 1, source: src('hb') });
  f.symptoms.forEach((s) => out.push({ field: 'symptom', value: s, evidence_span: ev('s:' + s), confidence: 1, source: src('s:' + s) }));
  f.negated.forEach((s) => !f.symptoms.has(s) && out.push({ field: 'symptom', value: s, negated: true, evidence_span: ev('s:' + s), confidence: 1, source: src('s:' + s) }));
  f.medicines.forEach((s) => out.push({ field: 'medicine', value: s, evidence_span: ev('m:' + s), confidence: 1, source: src('m:' + s) }));
  f.vaccines.forEach((s) => out.push({ field: 'vaccine', value: s, evidence_span: ev('v:' + s), confidence: 1, source: src('v:' + s) }));
  return out;
}

export default function RecordVisit() {
  const { patients, param, lang, online } = useStore();
  // route param: "<patientId>" or "<patientId>~<PROGRAMME>" or "~<PROGRAMME>" (opened from a programme screen: programme is pinned)
  const [pid0, pinned0] = (param ?? '').split('~');
  const pinned = (['ANC', 'PNC_IMM', 'NCD'].includes(pinned0) ? pinned0 : null) as ProgramId | null;
  const [patientId, setPatientId] = useState<string | null>(pid0 || null);
  const patient = patients.find((p) => p.id === patientId) ?? null;
  const [q, setQ] = useState('');
  const [programmeSel, setProgramme] = useState<ProgramId | null>(pinned);
  const programme: ProgramId = programmeSel ?? 'ANC';
  const [text, setText] = useState('');
  const [ex, setEx] = useState<ExtractionResult | null>(null);
  const [form, setForm] = useState<Form>(emptyForm());
  const [evidence, setEvidence] = useState<Map<string, string>>(new Map());
  const [dangerOk, setDangerOk] = useState<Record<string, boolean | undefined>>({});
  const [confirmed, setConfirmed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState<{ client_uuid: string; visit?: Visit; queued: boolean; error?: string } | null>(null);

  useEffect(() => {
    // never silently default to the first programme: keep the pinned one, or use the only one, otherwise ask
    if (!patient || pinned) return;
    const own = patient.programmes.filter((x) => x in PROG_LABEL) as ProgramId[];
    setProgramme(own.length === 1 ? own[0] : null);
  }, [patient?.id]);

  const roster = useMemo(() => patients.map(asBeneficiary), [patients]);
  const lex = (cat: string) => cfg.lexicon.filter((e) => e.category === cat);
  const label = (id: string) => cfg.lexicon.find((e) => e.id === id)?.label[lang] ?? id;

  function understand(t: string) {
    const r = extract(t, { cfg, lang, roster: patient ? [asBeneficiary(patient)] : roster, mode: 'visit' });
    setEx(r);
    if (!patient && r.name.status === 'resolved') setPatientId(r.name.candidates[0].ben.ben_id);
    const nf = formFromFields(r.fields);
    const evm = new Map<string, string>();
    r.fields.forEach((x) => evm.set(x.field === 'symptom' ? 's:' + x.value : x.field === 'medicine' ? 'm:' + x.value : x.field === 'vaccine' ? 'v:' + x.value : x.field, x.evidence_span));
    // keep anything already typed into the form that this pass did not mention
    setForm((old) => ({
      ...nf, sys: nf.sys || old.sys, dia: nf.dia || old.dia, month: nf.month || old.month, weight: nf.weight || old.weight, hb: nf.hb || old.hb,
      // latest statement wins: "no headache" after "headache" replaces it (and vice versa), never both
      symptoms: new Set([...[...old.symptoms].filter((x) => !nf.negated.has(x)), ...nf.symptoms]),
      negated: new Set([...[...old.negated].filter((x) => !nf.symptoms.has(x)), ...nf.negated]),
      medicines: new Set([...old.medicines, ...nf.medicines]), vaccines: new Set([...old.vaccines, ...nf.vaccines]),
    }));
    setEvidence(evm);
    setDangerOk({});
    setConfirmed(false);
    if (r.programHint && !patient && !pinned) setProgramme(r.programHint);
  }

  // any edit after ticking "confirmed" withdraws the confirmation
  useEffect(() => setConfirmed(false), [form, programmeSel, dangerOk, patientId]);

  // danger words heard with medium confidence must be confirmed explicitly before they count
  const pendingDanger = (ex?.dangerChecks ?? []).filter((d) => dangerOk[d.lexId] === undefined);
  const effectiveForm = useMemo(() => {
    const f = { ...form, symptoms: new Set(form.symptoms) };
    (ex?.dangerChecks ?? []).forEach((d) => dangerOk[d.lexId] && f.symptoms.add(d.lexId));
    return f;
  }, [form, dangerOk, ex]);
  const fields = fieldsFromForm(effectiveForm, evidence);
  const bpBad = form.sys && form.dia && (+form.sys < 60 || +form.sys > 260 || +form.dia < 30 || +form.dia > 160 || +form.dia >= +form.sys);
  const monthBad = form.month && (+form.month < 1 || +form.month > 10);
  const missing = (cfg.programs[programme]?.mandatory_fields ?? []).filter((m) => m !== 'name' && !fields.some((f) => f.field === m));
  const preview = evaluateRisk(riskInputFromFields(programme, fields), cfg);
  const canSave = !!patient && !!programmeSel && confirmed && !bpBad && !monthBad && pendingDanger.length === 0 && fields.length > 0 && !saving;

  async function save() {
    if (!patient) return;
    setSaving(true);
    const client_uuid = uuid();
    const payload = {
      client_uuid, patient_id: patient.id, programme, visited_at: new Date().toISOString(), confirmed: true, client_risk_level: preview.level, provenance: ex ? 'voice' : 'manual',
      transcript_masked: ex?.masked ? ex.masked.slice(0, 2000) : null,
      fields: fields.map((f) => ({ field: f.field, value: f.value, evidence_span: (f.evidence_span || '').slice(0, 240) || null, confidence: f.confidence, negated: !!f.negated, source: f.source })),
    };
    const op = await enqueue('visit.create', payload, `Visit · ${patient.name}`);
    const res = online ? (await flush()).find((r) => r.op_id === op.op_id) : undefined;
    setSaving(false);
    if (res && (res.status === 'applied' || res.status === 'duplicate')) {
      const v: Visit = res.result.visit;
      setSaved({ client_uuid, visit: v, queued: false });
      void say(`${L(lang, 'saved_server')} ${v.risk.level === 'green' ? '' : v.risk.matched.map((m) => m.reason).join('. ')}`, lang);
    } else if (res) setSaved({ client_uuid, queued: false, error: typeof res.error === 'string' ? res.error : res.error?.message ?? 'Rejected by the server' });
    else {
      setSaved({ client_uuid, queued: true, error: undefined });
      void say(L(lang, 'saved_queue'), lang);
    }
  }

  function reset() {
    setText('');
    setEx(null);
    setForm(emptyForm());
    setEvidence(new Map());
    setDangerOk({});
    setConfirmed(false);
    setSaved(null);
  }

  if (saved) return <Saved saved={saved} patient={patient!} programme={programme} preview={preview.level} onNew={reset} />;

  const list = patients.filter((p) => !q || p.name.toLowerCase().includes(q.toLowerCase()) || p.aliases.some((a) => a.toLowerCase().includes(q.toLowerCase())));
  return (
    <Page title={L(lang, 'record')} sub={patient ? `${patient.name} · ${villageName(patient.village_id)}` : L(lang, 'choose_person')}>
      {!patient ? (
        <Card>
          <div className="relative mb-3">
            <Search className="absolute left-3 top-3 text-ink-mute" size={18} aria-hidden />
            <input className="input pl-10" placeholder={L(lang, 'search')} value={q} onChange={(e) => setQ(e.target.value)} aria-label={L(lang, 'search')} />
          </div>
          {patients.length === 0 && <Empty>No people registered yet. <button className="font-bold underline" onClick={() => go('people')}>{L(lang, 'add_family')}</button></Empty>}
          <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {list.slice(0, 60).map((p) => (
              <li key={p.id}>
                <button className="chip-btn w-full" onClick={() => setPatientId(p.id)}>
                  <span className="min-w-0">
                    <span className="block truncate">{p.name}{p.is_synthetic && <span className="pill ml-2 bg-wash text-ink-mute">synthetic</span>}</span>
                    <span className="block text-cap font-normal text-ink-mute">{villageName(p.village_id)} · {p.programmes.join(', ') || '—'}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <p className="mt-4 text-cap text-ink-mute">Or say the name in your notes below — if exactly one registered person matches, they are selected.</p>
          <div className="mt-2"><VoiceInput value={text} onChange={setText} onSubmit={understand} /></div>
          {ex && ex.name.status !== 'resolved' && <Notice tone="warn" className="mt-2">{ex.name.status === 'ambiguous' ? `Several people match: ${ex.name.candidates.map((c) => c.ben.name).join(', ')}. Tap the right one above.` : 'No registered person matched the name. Tap the person above.'}</Notice>}
        </Card>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[1fr_380px]">
          <div className="space-y-4">
            <Card>
              <div className="mb-3 flex flex-wrap items-center gap-2">
                <button className="btn-ghost !min-h-[36px]" onClick={() => (setPatientId(null), reset())}><ArrowLeft size={16} /> Change person</button>
                <select className="input !w-auto" value={programmeSel ?? ''} disabled={!!pinned} onChange={(e) => setProgramme((e.target.value || null) as ProgramId | null)} aria-label="Programme" data-testid="visit-programme">
                  {!programmeSel && <option value="">Choose programme…</option>}
                  {(Object.keys(PROG_LABEL) as ProgramId[]).map((p) => <option key={p} value={p}>{PROG_LABEL[p]}</option>)}
                </select>
                {patient.is_synthetic && <span className="pill bg-wash text-ink-mute">synthetic record</span>}
              </div>
              <VoiceInput value={text} onChange={setText} onSubmit={understand} />
              {ex?.rejected.map((r, i) => <Notice key={i} tone="warn" className="mt-2">Not used: "{r.evidence_span}" — {r.detail}</Notice>)}
            </Card>

            {pendingDanger.map((d) => (
              <Card key={d.lexId} className="border-danger/50">
                <p className="font-bold"><AlertTriangle className="mr-1 inline text-danger" size={18} /> Did you say “{label(d.lexId)}”? (heard “{d.heard}”)</p>
                <div className="mt-2 flex gap-2">
                  <button className="btn-danger" onClick={() => setDangerOk({ ...dangerOk, [d.lexId]: true })}>Yes</button>
                  <button className="btn-ghost" onClick={() => setDangerOk({ ...dangerOk, [d.lexId]: false })}>No</button>
                </div>
              </Card>
            ))}

            <Card title={L(lang, 'check')}>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Blood pressure (mmHg)" hint={evidence.get('bp') ? `Heard: “${evidence.get('bp')}”` : undefined}>
                  <div className="flex items-center gap-2">
                    <input className="input" inputMode="numeric" value={form.sys} onChange={(e) => setForm({ ...form, sys: e.target.value.replace(/\D/g, '') })} aria-label="Systolic" placeholder="120" />
                    <span className="font-bold">/</span>
                    <input className="input" inputMode="numeric" value={form.dia} onChange={(e) => setForm({ ...form, dia: e.target.value.replace(/\D/g, '') })} aria-label="Diastolic" placeholder="80" />
                  </div>
                </Field>
                {programme === 'ANC' && (
                  <Field label="Months pregnant" hint={evidence.get('gestational_month') ? `Heard: “${evidence.get('gestational_month')}”` : undefined}>
                    <input className="input" inputMode="numeric" value={form.month} onChange={(e) => setForm({ ...form, month: e.target.value.replace(/\D/g, '') })} />
                  </Field>
                )}
                <Field label="Weight (kg)"><input className="input" inputMode="decimal" value={form.weight} onChange={(e) => setForm({ ...form, weight: e.target.value.replace(/[^\d.]/g, '') })} /></Field>
                <Field label="Haemoglobin (g/dL)"><input className="input" inputMode="decimal" value={form.hb} onChange={(e) => setForm({ ...form, hb: e.target.value.replace(/[^\d.]/g, '') })} /></Field>
              </div>
              {bpBad && <Notice tone="error" className="mt-2">BP {form.sys}/{form.dia} is not plausible. Re-measure and correct it.</Notice>}
              {monthBad && <Notice tone="error" className="mt-2">Months pregnant must be 1–10.</Notice>}
              <Chips title="Symptoms" items={lex('symptom')} on={form.symptoms} off={form.negated} lang={lang}
                toggle={(id) => {
                  const s = new Set(form.symptoms), n = new Set(form.negated);
                  if (s.has(id)) (s.delete(id), n.add(id)); else if (n.has(id)) n.delete(id); else s.add(id);
                  setForm({ ...form, symptoms: s, negated: n });
                }} />
              <Chips title="Medicines given" items={lex('medicine')} on={form.medicines} lang={lang} toggle={(id) => setForm({ ...form, medicines: flip(form.medicines, id) })} />
              <Chips title="Vaccines given" items={lex('vaccine')} on={form.vaccines} lang={lang} toggle={(id) => setForm({ ...form, vaccines: flip(form.vaccines, id) })} />
              <p className="mt-2 text-[0.8125rem] text-ink-mute">Tap a symptom once for “present”, twice for “asked and not present”, three times to clear.</p>
            </Card>
          </div>

          <div className="space-y-4 lg:sticky lg:top-[72px] lg:self-start">
            <Card title="Rule check (preview)" aside={<RiskPill level={preview.level} />}>
              <RuleExplain matches={preview.matched.map((m) => {
                const rule = cfg.risk_rules[programme]?.[m.level as 'red' | 'amber']?.find((r: any) => r.id === m.rule_id) as any;
                return { ...m, level: m.level as 'red' | 'amber', observation: [], source: rule?.source ?? null };
              })} />
              {preview.level === 'green' && <p className="text-cap text-ink-mute">No rule matched the values above.</p>}
              <p className="mt-2 text-[0.8125rem] text-ink-mute">Rules {cfg.config_version}. The server re-checks after saving; its result is final. Rules need review by a clinician before field use.</p>
            </Card>
            <Card>
              {!programmeSel && <Notice tone="warn" className="mb-2">This person is in more than one programme. Choose which visit this is.</Notice>}
              {missing.length > 0 && <Notice tone="warn" className="mb-2">Missing: {missing.join(', ').replace('gestational_month', 'months pregnant').replace('bp', 'BP')}. This visit will be saved as <b>incomplete</b> and stays on your follow-up list until it is filled in.</Notice>}
              <label className="flex items-start gap-3">
                <input type="checkbox" className="mt-1 h-6 w-6 accent-[rgb(var(--brand))]" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
                <span className="font-bold">{L(lang, 'confirm_save')}</span>
              </label>
              <button className="btn-primary mt-3 w-full" disabled={!canSave} onClick={save}><Check size={18} /> {saving ? '…' : missing.length ? 'Save as incomplete' : L(lang, 'save')}</button>
              {!online && <p className="mt-2 text-cap text-ink-mute">Offline: the visit is kept on this phone and sent automatically later.</p>}
            </Card>
          </div>
        </div>
      )}
    </Page>
  );
}

function flip(s: Set<string>, id: string) {
  const n = new Set(s);
  n.has(id) ? n.delete(id) : n.add(id);
  return n;
}

function Chips({ title, items, on, off, toggle, lang }: { title: string; items: typeof cfg.lexicon; on: Set<string>; off?: Set<string>; toggle: (id: string) => void; lang: keyof (typeof cfg.lexicon)[number]['label'] }) {
  return (
    <fieldset className="mt-4">
      <legend className="field-label mb-1">{title}</legend>
      <div className="flex flex-wrap gap-1.5">
        {items.map((e) => (
          <button key={e.id} type="button" onClick={() => toggle(e.id)} aria-pressed={on.has(e.id)}
            className={cx('pill min-h-[36px] border', on.has(e.id) ? (e.danger ? 'border-danger bg-danger text-white' : 'border-brand bg-brand text-paper') : off?.has(e.id) ? 'border-rule bg-wash text-ink-mute line-through' : 'border-rule')}>
            {e.danger && !on.has(e.id) && <AlertTriangle size={13} className="text-danger" aria-hidden />}
            {e.label[lang] ?? e.label.en}
          </button>
        ))}
      </div>
    </fieldset>
  );
}

function Saved({ saved, patient, programme, preview, onNew }: { saved: { client_uuid: string; visit?: Visit; queued: boolean; error?: string }; patient: Patient; programme: ProgramId; preview: string; onNew: () => void }) {
  const lang = useStore((s) => s.lang);
  const online = useStore((s) => s.online);
  const syncError = useStore((s) => s.syncError);
  const v = saved.visit;
  const level = v?.risk.level ?? (preview as 'green' | 'amber' | 'red');
  const [refOpen, setRefOpen] = useState(false);
  const [urgency, setUrgency] = useState<'emergency' | 'urgent' | 'routine'>(level === 'red' ? 'emergency' : 'urgent');
  const [facility, setFacility] = useState('');
  const [note, setNote] = useState('');
  const [ok, setOk] = useState(false);
  const [sent, setSent] = useState<{ ref?: Referral; queued?: boolean; error?: string } | null>(null);

  async function sendReferral() {
    const op = await enqueue('referral.create', { client_uuid: uuid(), patient_id: patient.id, visit_client_uuid: saved.client_uuid, urgency, facility_name: facility || null, note: note || null, send_now: true }, `Referral · ${patient.name}`);
    const r = online ? (await flush()).find((x) => x.op_id === op.op_id) : undefined;
    if (r?.status === 'applied' || r?.status === 'duplicate') setSent({ ref: r.result.referral });
    else if (r) setSent({ error: typeof r.error === 'string' ? r.error : r.error?.message });
    else setSent({ queued: true });
  }

  return (
    <Page title={saved.error ? 'Not saved' : saved.queued ? L(lang, 'saved_queue') : L(lang, 'saved_server')} sub={`${patient.name} · ${programme}`}>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={v ? 'Server rule check' : 'Rule check (preview, not yet confirmed by the server)'} aside={<RiskPill level={level} />}>
          {saved.queued && syncError && <Notice tone="warn" className="mb-2">Not sent yet: {syncError}. It stays on this phone and is retried automatically.</Notice>}
          {saved.error && <Notice tone="error">{saved.error}</Notice>}
          {v ? <RuleExplain matches={v.risk.matched} /> : <p className="text-cap text-ink-mute">The server will re-check when the visit is sent.</p>}
          {v && v.risk.level === 'green' && <p>No rule matched. Routine follow-up.</p>}
          {v && v.risk.level !== 'green' && <Notice tone={v.risk.level === 'red' ? 'error' : 'warn'} className="mt-3">{v.risk.level === 'red' ? 'Arrange referral now. In an emergency call 108.' : 'Your ANM has been notified for review.'}</Notice>}
        </Card>
        {level !== 'green' && !saved.error && (
          <Card title={L(lang, 'refer_now')}>
            {sent ? (
              sent.error ? <Notice tone="error">{sent.error}</Notice> : sent.queued ? <Notice tone="warn">Referral saved on this phone; it will be sent to the ANM when online.</Notice> : (
                <Notice tone="ok">Referral sent to the ANM. <button className="font-bold underline" onClick={() => go('referral', sent.ref!.id)}>Open referral</button></Notice>
              )
            ) : !refOpen ? (
              <button className="btn-danger" onClick={() => setRefOpen(true)}><Send size={18} /> {L(lang, 'refer_now')}</button>
            ) : (
              <div className="space-y-3">
                <Field label="Urgency">
                  <select className="input" value={urgency} onChange={(e) => setUrgency(e.target.value as any)}>
                    <option value="emergency">Emergency</option><option value="urgent">Urgent</option><option value="routine">Routine</option>
                  </select>
                </Field>
                <Field label="Facility (optional)" hint="Pick from the Map screen to see nearby facilities."><input className="input" value={facility} onChange={(e) => setFacility(e.target.value)} /></Field>
                <Field label="Note for the ANM (optional)"><textarea className="input py-2" rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
                <label className="flex items-start gap-3"><input type="checkbox" className="mt-1 h-5 w-5" checked={ok} onChange={(e) => setOk(e.target.checked)} /><span>Send this person's details and the visit findings to the ANM.</span></label>
                <button className="btn-danger" disabled={!ok} onClick={sendReferral}><Send size={18} /> Send referral</button>
              </div>
            )}
          </Card>
        )}
      </div>
      <div className="mt-4 flex flex-wrap gap-2">
        <button className="btn-primary" onClick={onNew}>Record another visit for {patient.name}</button>
        <button className="btn-ghost" onClick={() => go('person', patient.id)}>Open history</button>
        <button className="btn-ghost" onClick={() => go('today')}>{L(lang, 'today')}</button>
      </div>
    </Page>
  );
}
