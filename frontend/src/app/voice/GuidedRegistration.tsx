import { Check, ClipboardList, UserPlus } from 'lucide-react';
import { useRef, useState } from 'react';
import { ApiError, post } from '../api';
import { uuid } from '../local';
import { go, refreshAll, useStore } from '../store';
import { Card, Notice } from '../ui/kit';
import { useVoiceSession, type Reply } from './session';
import { VoicePanel } from './VoicePanel';

interface RegResp {
  draft: Record<string, any>; status: 'asking' | 'confirm' | 'duplicate' | 'ready' | 'cancelled' | 'existing';
  next?: { field: string | null; question?: string } | null; say?: string | null; readback?: string; heard?: string[];
  options?: { key: string; label: string }[]; warnings?: string[]; existing?: { id: string; name: string };
}

const LABELS: Record<string, string> = {
  name: 'Name', head_name: 'Head of family', age: 'Age', sex: 'Sex', village: 'Village', gestational_age: 'Pregnancy', bp: 'Blood pressure',
  weight_kg: 'Weight', glucose: 'Sugar', house_no: 'House no.', member_count: 'Members', consent: 'Consent', followup_date: 'Next visit',
};
const ORDER: Record<string, string[]> = {
  ANC: ['name', 'age', 'village', 'gestational_age', 'bp', 'followup_date'],
  PNC_IMM: ['name', 'age', 'sex', 'village', 'weight_kg', 'followup_date'],
  NCD: ['name', 'age', 'sex', 'village', 'bp', 'glucose', 'followup_date'],
  FAMILY: ['head_name', 'village', 'house_no', 'member_count', 'consent'],
};

function show(k: string, v: any): string {
  if (v === undefined || v === null || v === '') return '';
  if (k === 'bp') return `${v.systolic}/${v.diastolic} mmHg`;
  if (k === 'gestational_age') return `${v.value} ${v.unit}`;
  if (k === 'glucose') return `${v.value} mg/dL`;
  if (k === 'weight_kg') return `${v} kg`;
  if (k === 'sex') return v === 'F' ? 'Female' : v === 'M' ? 'Male' : v;
  if (k === 'consent') return v ? 'Yes' : 'No';
  if (k === 'village') return String(v).split(' (')[0];
  return String(v);
}

/**
 * Guided (one question at a time) and one-shot (everything in one sentence) registration. Same draft, same save.
 * The draft stays here until the worker says "yes"; the server confirms the save before Vaani says "saved".
 */
export function GuidedRegistration({ programme, onManual }: { programme: string; onManual?: () => void }) {
  const lang = useStore((s) => s.lang);
  const [r, setR] = useState<RegResp | null>(null);
  const [saved, setSaved] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const rRef = useRef<RegResp | null>(null);
  /** commit in flight or done: a second "yes" (voice + tap, or a repeated word) never saves or announces again */
  const committed = useRef<'no' | 'saving' | 'saved'>('no');
  const keyRef = useRef(uuid());
  rRef.current = r;

  async function parse(text: string, extra: Record<string, unknown> = {}): Promise<RegResp> {
    const cur = rRef.current;
    const expect = cur?.status === 'asking' ? cur.next?.field ?? null : null;
    const res = await post<RegResp>('/api/voice/register/parse', { programme, draft: cur?.draft ?? {}, text, expect, lang, ...extra });
    setR(res);
    return res;
  }

  async function commit(res: RegResp): Promise<Reply> {
    if (committed.current !== 'no') return { say: null, state: committed.current === 'saved' ? 'completed' : 'executing' };
    committed.current = 'saving';
    try {
      const out = await post<any>('/api/voice/register/commit', { programme, draft: res.draft, idempotency_key: keyRef.current });
      committed.current = 'saved';
      setSaved(out);
      void refreshAll();
      // announced once; the session ends (no further listening)
      return { say: `Saved. ${out.summary}. ${out.appointment_id ? 'Next visit scheduled.' : ''}`.trim(), state: 'completed' };
    } catch (e) {
      committed.current = 'no';
      const m = e instanceof ApiError ? (e.status === 0 ? 'No connection. Nothing was saved; try again when online.' : e.message) : String(e);
      setErr(m);
      return { say: `Not saved: ${m}`, state: 'error' };
    }
  }

  async function handle(text: string): Promise<Reply> {
    if (committed.current !== 'no') return { say: null, state: 'completed' }; // already saved: ignore late words
    setErr(null);
    const res = await parse(text);
    if (res.status === 'ready') return commit(res);
    if (res.status === 'cancelled') return { say: res.say, state: 'cancelled' };
    if (res.status === 'existing') return { say: res.say, state: 'completed' };
    return { say: res.say, listen: true, state: res.status === 'asking' ? 'clarifying' : 'confirm' };
  }

  const s = useVoiceSession(handle);

  async function startGuided() {
    reset();
    const first = await post<RegResp>('/api/voice/register/parse', { programme, draft: {}, text: '', expect: null, lang });
    setR(first);
    rRef.current = first;
    await s.start(first.say ?? undefined);
  }

  async function chooseVillage(id: string) {
    s.end('idle');
    const res = await parse('', { choose_village: id });
    const rep = res.status === 'ready' ? await commit(res) : { say: res.say, listen: true };
    if (rep.say) await s.speak(rep.say);
    if (rep.listen) void s.start();
  }

  async function tapYes() {
    if (committed.current !== 'no') return;
    s.end('executing'); // close the mic first so nothing else is heard while saving
    const res = await parse('yes');
    if (res.status === 'ready') {
      const rep = await commit(res);
      if (rep.say) await s.speak(rep.say);
      s.setState(rep.state ?? 'completed');
    }
  }

  function reset() {
    s.reset();
    setR(null);
    setSaved(null);
    setErr(null);
    keyRef.current = uuid();
    committed.current = 'no';
  }

  const d = r?.draft ?? {};
  const fam = programme === 'FAMILY';
  return (
    <div className="space-y-3" data-testid="reg">
      {!r && !saved && (
        <div className="grid gap-2 sm:grid-cols-2">
          <button className="btn-primary !min-h-[56px]" onClick={() => void startGuided()} data-testid="reg-guided"><UserPlus size={20} /> {fam ? 'Add family by voice (guided)' : 'Register by voice (guided)'}</button>
          {onManual && <button className="btn-ghost !min-h-[56px]" onClick={onManual}><ClipboardList size={20} /> Use the form instead</button>}
        </div>
      )}
      <VoicePanel s={s} testid="reg" placeholder={fam ? 'e.g. Family of Suresh Patil, Hosahalli, 5 members, consent given' : 'e.g. Register Kavya Hegde, 25 years, Hosahalli, three months pregnant, BP 120 over 80'} />
      {r?.options && r.status === 'asking' && r.next?.field === 'village' && (
        <div className="flex flex-wrap gap-2">{r.options.map((o) => <button key={o.key} className="chip-btn !min-h-[44px]" onClick={() => void chooseVillage(o.key)}>{o.label}</button>)}</div>
      )}
      {r?.warnings?.map((w) => <Notice key={w} tone="warn">{w}</Notice>)}
      {err && <Notice tone="error">{err}</Notice>}
      {(r || saved) && (
        <Card title={saved ? 'Saved' : r?.status === 'confirm' ? 'Check and confirm' : r?.status === 'duplicate' ? 'Possible duplicate' : 'Registration draft (not saved yet)'}>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-cap" data-testid="reg-draft">
            {ORDER[programme].map((k) => {
              const v = k === 'village' ? d.village : d[k];
              const active = r?.status === 'asking' && r.next?.field === k;
              return (
                <div key={k} className="contents">
                  <dt className={active ? 'font-bold text-teal-deep' : 'text-ink-mute'}>{LABELS[k]}</dt>
                  <dd className={active ? 'font-bold text-teal-deep' : ''} data-field={k}>{show(k, v) || (active ? 'listening…' : (d.skipped ?? []).includes(k) ? 'skipped' : '—')}</dd>
                </div>
              );
            })}
          </dl>
          {r?.status === 'duplicate' && r.draft.duplicate && (
            <div className="mt-2 flex flex-wrap gap-2">
              <button className="btn-ghost" onClick={() => go('person', r.draft.duplicate.id)}>Open {r.draft.duplicate.name}</button>
              <button className="btn-ghost" onClick={() => void parse("no").then((x) => { if (x.say) void s.speak(x.say); })}>No, a different person</button>
            </div>
          )}
          {r?.status === 'confirm' && !saved && (
            <div className="mt-3 flex flex-wrap gap-2">
              <button className="btn-primary" onClick={() => void tapYes()} data-testid="reg-confirm"><Check size={18} /> Yes, save</button>
              <span className="self-center text-cap text-ink-mute">or say “yes”, “change the age to 26”, “cancel”</span>
            </div>
          )}
          {saved && (
            <div className="mt-3 flex flex-wrap gap-2" data-testid="reg-saved">
              {saved.patient_id && <button className="btn-primary" onClick={() => go('person', saved.patient_id)}>Open record</button>}
              <button className="btn-ghost" onClick={reset}>Register another</button>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
