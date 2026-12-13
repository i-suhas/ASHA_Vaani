import { Check, CircleAlert, Mic, RotateCcw, Route as RouteIcon, Trash2, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { ApiError, post } from '../api';
import { errText, go, refreshAll, setVoiceRoute, toast, useStore } from '../store';
import { Card, Empty, Notice, Page, Spinner } from '../ui/kit';
import { useVoiceSession, type Reply } from '../voice/session';
import { VoicePanel } from '../voice/VoicePanel';
import { uuid } from '../local';

/**
 * Voice command centre. The server plans; nothing is written until the worker confirms (tap or spoken yes).
 * Reads (who is due, who needs review) run at once. Every write returns a receipt.
 */
export interface PlanAction { id: string; intent: string; write: boolean; status: string; summary: string; errors: string[]; clause?: string }
export interface PlanOption { key: string; label: string }
export interface PlanClar { id: string; action_id: string | null; kind: string; question: string; options: PlanOption[]; blocking: boolean; field?: string | null }
export interface PlanResult { action_id: string; intent: string; status: string; result?: any; error?: string }
export interface Receipt { action_id: string; intent: string; status: string; entity_type: string | null; entity_id: string | null; result: any; error: string | null }
export interface Plan {
  plan_id: string; version: number; status: string; planner: string; expires_at: string; language?: any; transcript_masked?: string | null;
  actions: PlanAction[]; clarifications: PlanClar[]; results: PlanResult[]; needs_confirmation: boolean; speak: string; receipts?: Receipt[]; replay?: boolean;
}

/** Guidance shortcuts inside Speak a task. They help; they never restrict what can be said. */
export const SHORTCUTS: Record<string, { label: string; text: string; prompt: string }> = {
  visit: { label: 'Record new visit', text: '', prompt: 'Whose visit? Say the name and what you found, for example: Lakshmi BP 120 over 80, no headache.' },
  find: { label: 'Find beneficiary', text: '', prompt: 'Who should I find? Say: find, and the name.' },
  review: { label: 'Who needs review?', text: 'who needs review', prompt: '' },
  tomorrow: { label: 'What is due tomorrow?', text: 'what is due tomorrow', prompt: '' },
};

const PROGS = [
  { id: '', label: 'Any programme' }, { id: 'ANC', label: 'Pregnancy (ANC)' }, { id: 'PNC_IMM', label: 'Immunisation (PNC)' },
  { id: 'NCD', label: 'BP screening (NCD)' }, { id: 'FAMILY', label: 'Family survey' },
];

function itemLine(i: any): string {
  const who = i.patient ?? i.patient_name ?? i.name ?? i.head_name ?? '';
  const what = i.title ?? i.vaccine ?? i.programme ?? '';
  const when = i.due_date ?? i.date ?? i.visited_at?.slice(0, 10) ?? '';
  const extra = i.distance_m != null ? `${Math.round(i.distance_m)} m` : i.risk ?? i.status ?? '';
  return [who, what, when, extra].filter(Boolean).join(' · ');
}


/** The shared plan → clarify → confirm conversation, used by Speak a task and by every programme's Record visit / Edit tab. */
export function PlanConversation({ programme: pinned, shortcuts = false, preset, hint, prefix }: {
  programme?: string | null; shortcuts?: boolean; preset?: string | null; hint?: string;
  /** text put in front of every new request (e.g. the selected beneficiary's name in Edit) */
  prefix?: string;
}) {
  const { lang, user } = useStore();
  const [programme, setProgramme] = useState<string>(() => pinned ?? (preset?.startsWith('prog:') ? preset.slice(5) : ''));
  const [plan, setPlan] = useState<Plan | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const keyRef = useRef<{ k: string; v: string } | null>(null);
  const planRef = useRef<Plan | null>(null);
  const origRef = useRef('');
  planRef.current = plan;

  function replyFor(p: Plan): Reply {
    const open = p.status === 'needs_clarification' || p.status === 'proposed';
    return { say: p.speak, listen: open, state: p.status === 'proposed' ? 'confirm' : open ? 'clarifying' : 'completed' };
  }

  async function call<T>(fn: () => Promise<T>): Promise<T> {
    setBusy(true);
    setErr(null);
    try {
      return await fn();
    } catch (e) {
      const m = e instanceof ApiError ? e.message : errText(e);
      setErr(m);
      if (e instanceof ApiError && (e.status === 409 || e.status === 410)) toast(m, 'warn', 6000);
      throw e;
    } finally {
      setBusy(false);
    }
  }

  async function makePlan(t: string): Promise<Plan> {
    const text = prefix && !t.toLowerCase().includes(prefix.toLowerCase()) ? `${prefix} ${t}` : t;
    origRef.current = text;
    keyRef.current = null;
    const p = await call(() => post<Plan>('/api/voice/plan', { text: text.trim(), input_mode: 'browser', response_lang: lang, selected_programme: programme || null }));
    setPlan(p);
    return p;
  }

  async function clarify(body: { answers?: Record<string, string>; text?: string; remove_actions?: string[] }): Promise<Plan> {
    const cur = planRef.current!;
    const p = await call(() => post<Plan>('/api/voice/clarify', { plan_id: cur.plan_id, version: cur.version, answers: {}, ...body }));
    setPlan(p);
    return p;
  }

  const confirming = useRef<Promise<Plan> | null>(null);
  /** One confirm at a time: a tap on "Save all" and a spoken "yes" together still send one request. */
  function confirm(spokenText?: string): Promise<Plan> {
    if (confirming.current) return confirming.current;
    confirming.current = doConfirm(spokenText).finally(() => { confirming.current = null; });
    return confirming.current;
  }

  async function doConfirm(spokenText?: string): Promise<Plan> {
    const cur = planRef.current!;
    // one idempotency key per plan version: a retry after a network error can never write twice
    const v = `${cur.plan_id}:${cur.version}`;
    if (keyRef.current?.v !== v) keyRef.current = { k: uuid(), v };
    const r = await call(() => post<Plan & { corrected?: boolean }>('/api/voice/confirm', { plan_id: cur.plan_id, version: cur.version, idempotency_key: keyRef.current!.k, spoken: spokenText || null }));
    const next = r.receipts ? { ...cur, ...r } : r;
    setPlan(next);
    if (r.status === 'executed') void refreshAll();
    return next;
  }

  /** One spoken or typed turn. */
  async function handle(text: string): Promise<Reply> {
    const cur = planRef.current;
    const done = !cur || ['executed', 'cancelled', 'failed', 'rolled_back'].includes(cur.status);
    if (done) return replyFor(await makePlan(text));
    if (cur.status === 'needs_clarification') {
      try {
        return replyFor(await clarify({ text }));
      } catch (e) {
        // "Save all" / an unclear answer while a question is open: nothing is saved; ask the same question again
        if (e instanceof ApiError && e.status === 422) {
          setErr(null);
          const q = cur.clarifications.find((c) => c.blocking) ?? cur.clarifications[0];
          return { say: `Not saved yet. ${q?.question ?? cur.speak}${q?.options?.length ? ' You can also tap an option.' : ''}`, listen: true, state: 'clarifying' };
        }
        throw e;
      }
    }
    if (cur.status === 'proposed') {
      try {
        return replyFor(await confirm(text));
      } catch (e) {
        // not yes / no / a correction → a NEW request added mid-conversation: re-plan everything together, confirm again
        if (e instanceof ApiError && e.status === 422) {
          setErr(null);
          return replyFor(await makePlan(`${origRef.current}. ${text}`));
        }
        throw e;
      }
    }
    return replyFor(await makePlan(text));
  }

  const s = useVoiceSession(handle);
  const ran = useRef(false);
  useEffect(() => {
    if (ran.current || !preset) return;
    ran.current = true;
    const sc = SHORTCUTS[preset];
    if (sc?.text) void s.send(sc.text);
    else if (sc?.prompt) void s.start(sc.prompt);
  }, [preset]); // eslint-disable-line react-hooks/exhaustive-deps

  async function tap(fn: () => Promise<Plan>) {
    s.end('idle'); // a tap closes the mic: nothing heard afterwards can act on the old question
    try {
      const rep = replyFor(await fn());
      if (rep.say) await s.speak(rep.say);
      s.setState(rep.state ?? 'idle');
    } catch { /* error shown */ }
  }

  function reset() {
    s.reset();
    setPlan(null);
    setErr(null);
    keyRef.current = null;
  }

  const blocking = plan?.clarifications.filter((c) => c.blocking) ?? [];
  const optional = plan?.clarifications.filter((c) => !c.blocking) ?? [];
  const done = plan && ['executed', 'cancelled', 'failed', 'rolled_back'].includes(plan.status);

  return (
    <div className="space-y-3">
      {user?.role === 'admin' && <Notice tone="warn">Admins cannot record field data by voice.</Notice>}
      {!pinned && !plan && (
        <select className="input" value={programme} onChange={(e) => setProgramme(e.target.value)} aria-label="Programme (optional)" data-testid="cmd-programme">
          {PROGS.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
        </select>
      )}
      <VoicePanel s={s} testid="cmd" placeholder={hint ?? 'e.g. Lakshmi BP 120/80, follow-up Monday. Who is due tomorrow?'}>
        {shortcuts && (
          <div className="mt-3 grid grid-cols-2 gap-2" role="group" aria-label="Shortcuts">
            {Object.entries(SHORTCUTS).map(([id, sc]) => (
              <button key={id} className="chip-btn !min-h-[44px] !py-2 text-[0.95rem]" data-testid={`shortcut-${id}`}
                onClick={() => { reset(); if (sc.text) void s.send(sc.text); else void s.start(sc.prompt); }}>
                {sc.label}
              </button>
            ))}
          </div>
        )}
      </VoicePanel>
      {busy && <Spinner label="Working…" />}
      {err && <Notice tone="error">{err}</Notice>}

      {plan && (
        <div className="space-y-3" data-testid="cmd-plan" data-status={plan.status}>
          <Card title="What I understood" aside={<span className="pill bg-wash">{plan.status.replace('_', ' ')}</span>}>
            {plan.transcript_masked && <p className="mb-2 text-cap text-ink-mute">“{plan.transcript_masked}”{plan.language?.dominant ? ` · ${plan.language.dominant}${plan.language.code_mixed ? ' (mixed)' : ''}` : ''}</p>}
            {plan.actions.length === 0 ? <Empty>No task recognised. Try again with a name and what was done.</Empty> : (
              <ul className="divide-y divide-rule">
                {plan.actions.map((a) => {
                  const answered = !a.write && plan.results.some((r) => r.action_id === a.id && r.status === 'executed');
                  return (
                    <li key={a.id} className="flex items-start gap-2 py-2" data-testid="cmd-action" data-intent={a.intent} data-status={a.status}>
                      <span className="mt-0.5">{a.status === 'executed' || answered ? <Check size={18} className="text-ok" /> : a.status === 'failed' || a.status === 'rejected' ? <CircleAlert size={18} className="text-danger" /> : <Mic size={18} className="text-teal-deep" />}</span>
                      <span className="min-w-0 flex-1">
                        <span className="block font-bold">{a.summary || a.intent}</span>
                        <span className="block text-[0.8125rem] text-ink-mute">{a.write ? 'will save' : 'look-up'} · {answered ? 'answered' : a.status}{a.errors?.length ? ` · ${a.errors.join('; ')}` : ''}</span>
                      </span>
                      {a.write && !done && a.status !== 'skipped' && (
                        <button className="btn-ghost !min-h-[34px] !px-2" aria-label={`Remove ${a.summary}`} onClick={() => void tap(() => clarify({ remove_actions: [a.id] }))}><Trash2 size={16} /></button>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </Card>

          {plan.results.length > 0 && (
            <Card title="Answers">
              {plan.results.map((r) => {
                const items: any[] | undefined = r.result?.items ?? (r.result?.overdue ? [...r.result.overdue, ...r.result.due_today, ...r.result.upcoming] : undefined);
                return (
                  <div key={r.action_id} className="mb-2">
                    <p className="text-cap font-bold">{r.intent.replace(/_/g, ' ')}</p>
                    {r.error && <Notice tone="error">{r.error}</Notice>}
                    {items && (items.length === 0 ? <Empty>None.</Empty> : (
                      <ul className="text-cap">{items.slice(0, 12).map((i, n) => (
                        <li key={n} className="py-1">{i.patient_id ? <button className="text-left underline decoration-rule" onClick={() => go('person', i.patient_id)}>{itemLine(i)}</button> : itemLine(i)}</li>
                      ))}</ul>
                    ))}
                    {r.intent === 'plan_visits' && r.result?.route && (
                      <div className="mt-2">
                        <p className="text-cap text-ink-mute">{r.result.distance_km} km · about {r.result.duration_min} min · {r.result.order_basis ?? ''}</p>
                        <button className="btn-primary mt-2" data-testid="open-plan-route" onClick={() => { setVoiceRoute(r.result.route); go('map'); }}>
                          <RouteIcon size={18} /> Open route on map
                        </button>
                      </div>
                    )}
                    {r.result?.guidance && <p className="text-cap">{r.result.guidance.answer ?? r.result.guidance.message}</p>}
                    {r.result?.navigate && <button className="btn-ghost" onClick={() => go(r.result.navigate)}>Open {r.result.navigate}</button>}
                  </div>
                );
              })}
            </Card>
          )}

          {!done && [...blocking, ...optional].map((c) => (
            <Card key={c.id} title={c.blocking ? 'I need to check' : 'Optional'} className={c.blocking ? 'border-amber/50' : ''}>
              <p className="mb-2 font-bold" data-testid="cmd-question">{c.question}</p>
              <div className="flex flex-wrap gap-2">
                {c.options.map((o) => (
                  <button key={o.key} className="chip-btn !min-h-[44px]" data-testid="cmd-option" onClick={() => void tap(() => clarify({ answers: { [c.id]: o.key } }))}>{o.label}</button>
                ))}
              </div>
              <p className="mt-2 text-cap text-ink-mute">Tap an answer, or say it.</p>
            </Card>
          ))}

          {plan.needs_confirmation && !done && (
            <Card title="Confirm to save" className="border-teal/50">
              <p className="mb-2 text-cap">Say “yes / haan / ಹೌದು”, “no”, or a correction such as “BP is actually 130 over 90”. Or tap.</p>
              <div className="flex flex-wrap gap-2">
                <button className="btn-primary" disabled={busy} onClick={() => void tap(() => confirm())} data-testid="cmd-confirm"><Check size={18} /> Save all</button>
                <button className="btn-ghost" disabled={busy} onClick={() => void tap(() => confirm('no'))}><X size={18} /> Cancel</button>
              </div>
            </Card>
          )}

          {plan.receipts && (
            <Card title={plan.replay ? 'Already saved (same request)' : 'Receipts'}>
              <ul className="space-y-1 text-cap" data-testid="cmd-receipts">
                {plan.receipts.map((r) => (
                  <li key={r.action_id} className="flex gap-2">
                    {r.status === 'executed' ? <Check size={16} className="text-ok" /> : <CircleAlert size={16} className="text-danger" />}
                    <span>{r.result?.summary ?? r.intent} · {r.status}{r.error ? ` · ${r.error}` : ''}</span>
                    {(() => { const pid = r.result?.patient_id ?? (plan.actions.find((a) => a.id === r.action_id) as any)?.patient_id; return pid ? <button className="ml-auto underline" onClick={() => go('person', pid)}>open</button> : null; })()}
                  </li>
                ))}
              </ul>
            </Card>
          )}

          <button className="btn-ghost" onClick={reset}><RotateCcw size={18} /> New task</button>
        </div>
      )}
    </div>
  );
}

export default function VoiceCommand({ preset }: { preset?: string | null }) {
  return (
    <Page title="Speak a task" sub="Tap the microphone once and talk naturally. Vaani reads back, you say yes, it saves. Nothing is saved before you confirm.">
      <PlanConversation shortcuts preset={preset} />
    </Page>
  );
}
