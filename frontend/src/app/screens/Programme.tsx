import { ClipboardList, Eye, Mic, Pencil, UserPlus } from 'lucide-react';
import { useEffect, useState } from 'react';
import { ApiError, get, patch, post } from '../api';
import { uuid } from '../local';
import { errText, go, refreshAll, toast, useStore } from '../store';
import { Card, Empty, Field, fmtDate, Modal, Notice, Page, Spinner } from '../ui/kit';
import { GuidedRegistration } from '../voice/GuidedRegistration';
import { useVoiceSession } from '../voice/session';
import { VoicePanel } from '../voice/VoicePanel';
import { PlanConversation } from './VoiceCommand';
import { Register } from './People';
import { PROG_NAMES, RecordList, type ProgId, type RecordRow } from './Records';
import grammar from '../../config/voice_grammar.json';

type Tab = 'view' | 'add' | 'edit' | 'visit';
const INDICATORS: { key: string; label: string }[] = (grammar as any).family_indicators.items.map((i: any) => ({ key: i.key, label: i.label }));

interface Survey { id: string; household_id: string; surveyed_on: string; status: string; consent: boolean; indicators: Record<string, boolean>; member_count: number | null; notes: string | null; version: number; history: any[] }
interface Summary { programmes: Record<ProgId, Record<string, number>>; today: string }

/**
 * One programme, one layout for all four: View Records (default) · Add · Edit / Update · Record visit.
 * Route param: "ANC" (optionally "~<householdId>" for a family, or "~review" to open View filtered to waiting-for-review).
 */
export default function Programme({ param }: { param: string | null }) {
  const [p0, extra] = (param ?? 'ANC').split('~');
  const prog = (['ANC', 'PNC_IMM', 'NCD', 'FAMILY'].includes(p0) ? p0 : 'ANC') as ProgId;
  const hh = extra && extra !== 'review' ? extra : undefined;
  const user = useStore((s) => s.user);
  const [tab, setTab] = useState<Tab>(hh ? 'edit' : 'view');
  const [manual, setManual] = useState(false);
  const [survey, setSurvey] = useState<{ hid: string; label: string } | null>(hh ? { hid: hh, label: 'Household' } : null);
  const [sum, setSum] = useState<Summary | null>(null);
  const asha = user?.role === 'asha';
  const fam = prog === 'FAMILY';

  useEffect(() => {
    get<Summary>('/api/programmes/summary').then(setSum).catch(() => undefined);
  }, [prog, survey, manual, tab]);

  const counts = sum?.programmes[prog];
  const tabs: { id: Tab; label: string; icon: typeof Eye; show: boolean }[] = [
    { id: 'view', label: 'View records', icon: Eye, show: true },
    { id: 'add', label: fam ? 'Add family' : 'Add new beneficiary', icon: UserPlus, show: asha },
    { id: 'edit', label: 'Edit / update records', icon: Pencil, show: true },
    { id: 'visit', label: fam ? 'Record survey' : 'Record visit', icon: fam ? ClipboardList : Mic, show: asha },
  ];

  return (
    <Page title={PROG_NAMES[prog]} sub={counts ? Object.entries(counts).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(' · ') : 'Loading counts…'}>
      <div className="mb-3 flex gap-1.5 overflow-x-auto pb-1" aria-label="Programmes" data-testid="prog-switch">
        {(['ANC', 'PNC_IMM', 'NCD', 'FAMILY'] as ProgId[]).map((id) => (
          <button key={id} onClick={() => go('programme', id)} aria-current={id === prog ? 'page' : undefined}
            className={`pill shrink-0 border ${id === prog ? 'border-brand bg-brand text-paper' : 'border-rule bg-paper'}`}>{PROG_NAMES[id]}</button>
        ))}
      </div>
      <div className="mb-4 grid grid-cols-2 gap-2 lg:grid-cols-4" role="tablist">
        {tabs.filter((t) => t.show).map((t) => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} data-testid={`prog-tab-${t.id}`}
            className={tab === t.id ? 'btn-primary !justify-start' : 'btn-ghost !justify-start'} onClick={() => setTab(t.id)}>
            <t.icon size={18} /> {t.label}
          </button>
        ))}
      </div>
      {/* key: switching programme or tab never carries a draft into another programme */}
      {tab === 'view' && <ViewRecords key={`v-${prog}`} prog={prog} initialStatus={extra === 'review' ? 'pending_review' : ''} onFamily={(r) => setSurvey({ hid: r.id, label: `House ${r.house_no ?? '—'} · ${r.head_name}` })} />}
      {tab === 'add' && <GuidedRegistration key={`a-${prog}`} programme={prog} onManual={() => setManual(true)} />}
      {tab === 'edit' && (fam
        ? <Card><Notice className="mb-3">Pick a household to update its survey. Every change keeps the old value in its history.</Notice>
            <RecordList programme={prog} onPick={(r) => setSurvey({ hid: r.id, label: `House ${r.house_no ?? '—'} · ${r.head_name}` })} actionLabel={() => 'edit'} /></Card>
        : <EditRecords key={`e-${prog}`} prog={prog} />)}
      {tab === 'visit' && (fam
        ? <Card><Notice className="mb-3">Pick the household to survey.</Notice>
            <RecordList programme={prog} onPick={(r) => setSurvey({ hid: r.id, label: `House ${r.house_no ?? '—'} · ${r.head_name}` })} actionLabel={() => 'survey'} /></Card>
        : <div className="space-y-3">
            <PlanConversation key={`r-${prog}`} programme={prog} hint="e.g. I visited Lakshmi Gowda today, BP 120 over 80, weight 58 kg, no fever or headache, next visit Monday" />
            <details className="rounded-xl border border-rule bg-paper p-3"><summary className="cursor-pointer font-bold">Or open the visit form for a person</summary>
              <div className="mt-3"><RecordList programme={prog} onPick={(r) => go('visit', `${r.id}~${prog}`)} actionLabel={() => 'form'} /></div></details>
          </div>)}
      <Register open={manual} onClose={() => (setManual(false), void refreshAll())} programme={prog} />
      {survey && <SurveyModal hid={survey.hid} label={survey.label} canEdit={asha} onClose={() => setSurvey(null)} />}
    </Page>
  );
}

/** View records: manual search/filters + voice search ("Find Kavya Hegde", "children with pending vaccines"). Mic starts only on tap. */
function ViewRecords({ prog, initialStatus, onFamily }: { prog: ProgId; initialStatus: string; onFamily: (r: RecordRow) => void }) {
  const lang = useStore((s) => s.lang);
  const [q, setQ] = useState<string | undefined>(undefined);
  const [answer, setAnswer] = useState<any[] | null>(null);
  const s = useVoiceSession(async (text) => {
    const p = await post<any>('/api/voice/plan', { text, input_mode: 'browser', response_lang: lang, selected_programme: prog });
    const find = p.actions.find((a: any) => a.intent === 'find_beneficiary');
    if (find) setQ(find.patient_name ?? find.query ?? '');
    else {
      const name = p.actions.find((a: any) => a.patient_name)?.patient_name;
      if (name) setQ(name);
    }
    const items = p.results.flatMap((r: any) => r.result?.items ?? (r.result?.overdue ? [...r.result.overdue, ...r.result.due_today, ...r.result.upcoming] : []));
    setAnswer(items.length ? items : null);
    const writes = p.actions.filter((a: any) => a.write);
    return { say: writes.length ? 'To change records, use Edit or Record visit. ' + (p.speak || '') : p.speak || 'Done.', state: 'completed' };
  });
  return (
    <div className="space-y-3">
      <VoicePanel s={s} compact testid="search" placeholder="Find Kavya Hegde · show children with pending vaccines · who needs review" />
      {answer && (
        <Card title="Vaani found">
          <ul className="text-cap" data-testid="search-answer">{answer.slice(0, 10).map((i, n) => (
            <li key={n} className="py-1"><button className="text-left underline decoration-rule" onClick={() => i.patient_id && go('person', i.patient_id)}>
              {[i.patient ?? i.patient_name ?? i.name, i.title ?? i.programme, i.due_date ?? i.visited_at?.slice(0, 10)].filter(Boolean).join(' · ')}</button></li>
          ))}</ul>
        </Card>
      )}
      <Card>
        <RecordList programme={prog} externalQ={q} initialStatus={initialStatus} onPick={(r) => (r.kind === 'household' ? onFamily(r) : go('person', r.id))} />
      </Card>
    </div>
  );
}

/** Edit / update: say or pick WHO, then say WHAT changes. New measurements become a new visit (history is never overwritten). */
function EditRecords({ prog }: { prog: ProgId }) {
  const lang = useStore((s) => s.lang);
  const [who, setWho] = useState<{ id: string; name: string; version?: number; birth_year?: number | null } | null>(null);
  const [matches, setMatches] = useState<{ id: string; name: string }[]>([]);
  const finder = useVoiceSession(async (text) => {
    const p = await post<any>('/api/voice/plan', { text: /^(find|search)\b/i.test(text) ? text : `find ${text}`, input_mode: 'browser', response_lang: lang, selected_programme: prog });
    const a = p.actions[0];
    if (a?.patient_id) {
      setWho({ id: a.patient_id, name: a.patient_name });
      return { say: `${a.patient_name}. What would you like to update?`, state: 'completed' };
    }
    const items = p.results.flatMap((r: any) => r.result?.items ?? []).filter((i: any) => i.id || i.patient_id);
    setMatches(items.map((i: any) => ({ id: i.patient_id ?? i.id, name: i.name ?? i.patient })));
    return { say: items.length > 1 ? `I found ${items.length}. Tap the right person.` : items.length ? 'Tap the person.' : 'No one found with that name.', state: 'completed' };
  });
  if (!who) {
    return (
      <div className="space-y-3">
        <VoicePanel s={finder} compact testid="edit-find" prompt="Which beneficiary would you like to update?" placeholder="Say or type the name, e.g. Lakshmi Gowda" />
        {matches.length > 0 && <div className="flex flex-wrap gap-2">{matches.map((m) => <button key={m.id} className="chip-btn" onClick={() => setWho(m)}>{m.name}</button>)}</div>}
        <Card><RecordList programme={prog} onPick={(r) => setWho({ id: r.id, name: r.name ?? '' })} actionLabel={() => 'edit'} /></Card>
      </div>
    );
  }
  return (
    <div className="space-y-3">
      <Card title={`Updating ${who.name}`} aside={<button className="btn-ghost !min-h-[34px]" onClick={() => setWho(null)}>Change person</button>}>
        <p className="text-cap text-ink-mute">Say what changed, e.g. “weight 58 kilograms and BP 130 over 90” (saved as a new observation, history kept),
          or “BP is actually 130 over 90” to correct today’s visit. Name, age and phone: <button className="underline" onClick={() => go('person', who.id)}>open the record</button>.</p>
      </Card>
      <PlanConversation key={who.id} programme={prog} prefix={who.name} hint={`e.g. weight 58 kg and BP 130 over 90`} />
    </div>
  );
}

function SurveyModal({ hid, label, canEdit, onClose }: { hid: string; label: string; canEdit: boolean; onClose: () => void }) {
  const [list, setList] = useState<Survey[] | null>(null);
  const [editing, setEditing] = useState<Survey | null>(null);
  const [consent, setConsent] = useState(false);
  const [ind, setInd] = useState<Record<string, boolean | undefined>>({});
  const [members, setMembers] = useState('');
  const [notes, setNotes] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function load() {
    try {
      setList(await get<Survey[]>(`/api/households/${hid}/surveys`));
    } catch (e) {
      setErr(errText(e));
    }
  }
  useEffect(() => {
    void load();
  }, [hid]);

  function startEdit(s: Survey | null) {
    setEditing(s);
    setInd(s ? { ...s.indicators } : {});
    setMembers(s?.member_count ? String(s.member_count) : '');
    setNotes(s?.notes ?? '');
    setConsent(!!s?.consent);
    setReason('');
  }

  async function save() {
    setBusy(true);
    setErr(null);
    // unknown stays unknown: only answered indicators are sent
    const indicators = Object.fromEntries(Object.entries(ind).filter(([, v]) => v !== undefined)) as Record<string, boolean>;
    try {
      if (editing) await patch(`/api/surveys/${editing.id}`, { version: editing.version, reason, indicators, member_count: members ? +members : null, notes: notes || null });
      else await post(`/api/households/${hid}/surveys`, { client_uuid: uuid(), consent, indicators, member_count: members ? +members : null, notes: notes || null });
      toast('Survey saved.', 'ok');
      startEdit(null);
      setList(null);
      await load();
    } catch (e) {
      setErr(e instanceof ApiError && e.status === 409 ? 'Changed on another device. Reloaded — please check and save again.' : errText(e));
      if (e instanceof ApiError && e.status === 409) await load();
    } finally {
      setBusy(false);
    }
  }

  const latest = list?.[0];
  return (
    <Modal open onClose={onClose} title={`Family survey · ${label}`} wide>
      {err && <Notice tone="error" className="mb-2">{err}</Notice>}
      {!list ? <Spinner label="Loading…" /> : (
        <div className="space-y-3">
          {list.length === 0 ? <Empty>No survey yet for this household.</Empty> : (
            <ul className="space-y-2">
              {list.map((s) => (
                <li key={s.id} className="rounded-xl border border-rule p-3 text-cap">
                  <div className="flex justify-between gap-2"><b>{fmtDate(s.surveyed_on)} · {s.status}</b><span>v{s.version}{s.history?.length ? ` · ${s.history.length} change(s)` : ''}</span></div>
                  <p>{INDICATORS.map((i) => `${i.label}: ${s.indicators[i.key] === undefined ? 'not asked' : s.indicators[i.key] ? 'yes' : 'no'}`).join(' · ')}{s.member_count ? ` · ${s.member_count} members` : ''}</p>
                  {s.history?.map((h: any, n: number) => <p key={n} className="text-ink-mute">Changed {fmtDate(h.at)}: {h.reason}</p>)}
                  {canEdit && <button className="btn-ghost mt-1 !min-h-[34px]" onClick={() => startEdit(s)}><Pencil size={16} /> Update</button>}
                </li>
              ))}
            </ul>
          )}
          {canEdit && (
            <div className="rounded-xl bg-wash p-3">
              <p className="mb-2 font-bold">{editing ? `Update survey of ${fmtDate(editing.surveyed_on)}` : latest ? 'Record a new survey' : 'Record the first survey'}</p>
              {!editing && (
                <label className="mb-2 flex items-start gap-2"><input type="checkbox" className="mt-1 h-5 w-5" checked={consent} onChange={(e) => setConsent(e.target.checked)} data-testid="survey-consent" />
                  <span>The family agreed to answer this survey (verbal consent).</span></label>
              )}
              <div className="grid gap-2 sm:grid-cols-2">
                {INDICATORS.map((i) => (
                  <Field key={i.key} label={i.label}>
                    <select className="input" value={ind[i.key] === undefined ? '' : ind[i.key] ? 'yes' : 'no'} onChange={(e) => setInd({ ...ind, [i.key]: e.target.value === '' ? undefined : e.target.value === 'yes' })}>
                      <option value="">Not asked</option><option value="yes">Yes</option><option value="no">No</option>
                    </select>
                  </Field>
                ))}
                <Field label="Members in household"><input className="input" inputMode="numeric" value={members} onChange={(e) => setMembers(e.target.value.replace(/\D/g, ''))} /></Field>
                <Field label="Notes"><input className="input" value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={1000} /></Field>
                {editing && <Field label="Reason for change (required)"><input className="input" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={300} /></Field>}
              </div>
              <div className="mt-2 flex gap-2">
                <button className="btn-primary" disabled={busy || (editing ? reason.trim().length < 3 : !consent)} onClick={save} data-testid="survey-save">{busy ? '…' : 'Save survey'}</button>
                {editing && <button className="btn-ghost" onClick={() => startEdit(null)}>Cancel</button>}
              </div>
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}
