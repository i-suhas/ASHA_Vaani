/** Vaani assistant: one request → one allowed tool. Anything that would change a record opens the normal screen with a confirmation step. */
import { SchemeList } from '../ui/Schemes';
import { History, Pause, Play, Plus, Save, Square, Trash2 } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { ApiError, del, get, post, type Patient } from '../api';
import { uuid } from '../local';
import { useVoiceSession, type Reply } from '../voice/session';
import { VoicePanel } from '../voice/VoicePanel';
import { getPosition } from '../device';
import { L } from '../i18n';
import { errText, go, toast, useStore } from '../store';
import { Card, Notice, Page } from '../ui/kit';
import { GuidanceView, askGuidance } from './Guide';

interface Turn { q: string; r?: any; a?: string; err?: string; offline?: boolean; at: string }
interface ConvMeta { id: string; title: string; turn_count: number; status: string; updated_at: string }
const SUGGEST: Record<string, string> = { todays_visits: "Today's visits", find_patient: 'Find a person', pending_vaccinations: 'Pending vaccinations', nearest_facility: 'Nearest health centre', read_messages: 'Read ANM messages', health_question: 'Ask a health question', schemes: 'Government schemes for a person (e.g. "schemes for Kavya")' };
const DRAFT_KEY = 'asha-vaani.vaani-draft';

/** Ask Vaani on the shared voice session: speak or type; pause / resume / stop; save the conversation to your account. */
export default function Vaani() {
  const { lang, online, position } = useStore();
  const [turns, setTurns] = useState<Turn[]>(() => {
    try { return JSON.parse(sessionStorage.getItem(DRAFT_KEY) ?? '[]'); } catch { return []; }
  });
  const [convId, setConvId] = useState<string>(() => sessionStorage.getItem(DRAFT_KEY + '.id') ?? uuid());
  const [paused, setPaused] = useState(false);
  const [savedAt, setSavedAt] = useState<string | null>(null);
  const [history, setHistory] = useState<ConvMeta[] | null>(null);
  const [histErr, setHistErr] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const turnsRef = useRef(turns);
  turnsRef.current = turns;

  // the open conversation survives page changes in this tab (context is kept for pause / resume)
  useEffect(() => {
    sessionStorage.setItem(DRAFT_KEY, JSON.stringify(turns.slice(-60)));
    sessionStorage.setItem(DRAFT_KEY + '.id', convId);
  }, [turns, convId]);

  async function answer(q: string): Promise<Turn> {
    const turn: Turn = { q, at: new Date().toISOString() };
    try {
      if (!online) {
        const g = await askGuidance(q, lang, false);
        turn.r = { tool: 'health_question', guidance: g };
        turn.offline = true;
      } else {
        let r = await post<any>('/api/assistant/chat', { text: q, lang, lat: position?.lat, lng: position?.lng });
        if (r.needs === 'location') {
          const p = await getPosition().catch(() => null);
          if (p) r = await post<any>('/api/assistant/chat', { text: q, lang, lat: p.lat, lng: p.lng });
        }
        turn.r = r;
      }
      turn.a = speakable(turn.r) ?? '';
    } catch (e) {
      turn.err = e instanceof ApiError ? e.message : String(e);
    }
    return turn;
  }

  async function handle(q: string): Promise<Reply> {
    if (paused) return { say: null, state: 'idle' };
    const t = await answer(q);
    setTurns((x) => [...x, t]);
    setSavedAt(null);
    setTimeout(() => end.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }), 50);
    // one question → one answer; the mic opens again only when the worker taps it (no endless listening)
    return { say: t.err ? `Sorry: ${t.err}` : t.a || null, state: t.err ? 'error' : 'completed' };
  }

  const s = useVoiceSession(handle);

  function pause() { s.end('idle'); s.stopSpeaking(); setPaused(true); }
  function resume() { setPaused(false); void s.start(); }
  function stop() { s.end('idle'); s.stopSpeaking(); setPaused(false); }

  async function save() {
    if (!turnsRef.current.length) return;
    try {
      const r = await post<ConvMeta>('/api/assistant/conversations', {
        id: convId, status: paused ? 'paused' : 'saved',
        turns: turnsRef.current.map((t) => ({ q: t.q.slice(0, 600), a: (t.err ? `Error: ${t.err}` : t.a ?? '').slice(0, 4000), tool: t.r?.tool ?? null, at: t.at })),
      });
      setSavedAt(r.updated_at);
      toast('Conversation saved to your account.', 'ok');
      if (history) void loadHistory();
    } catch (e) {
      toast(e instanceof ApiError && e.status === 0 ? 'Offline: not saved. It stays on this screen; save again when online.' : `Not saved: ${errText(e)}`, 'warn', 6000);
    }
  }

  async function loadHistory() {
    setHistErr(null);
    try { setHistory((await get<{ items: ConvMeta[] }>('/api/assistant/conversations')).items); } catch (e) { setHistErr(errText(e)); }
  }

  async function open(id: string) {
    try {
      const c = await get<{ id: string; turns: { q: string; a: string; tool: string | null; at: string | null }[]; status: string }>(`/api/assistant/conversations/${id}`);
      s.end('idle');
      setTurns(c.turns.map((t) => ({ q: t.q, a: t.a, at: t.at ?? '', r: undefined })));
      setConvId(c.id);
      setPaused(c.status === 'paused');
      setSavedAt('loaded');
      setHistory(null);
    } catch (e) { toast(errText(e), 'warn'); }
  }

  function fresh() { s.reset(); setTurns([]); setConvId(uuid()); setPaused(false); setSavedAt(null); }

  return (
    <Page title={L(lang, 'vaani')} sub="Vaani can look things up and prepare actions. It never saves, sends or changes anything without your confirmation.">
      <div className="mx-auto max-w-3xl space-y-3">
        <div className="flex flex-wrap items-center gap-2" data-testid="vaani-controls">
          {paused
            ? <button className="btn-primary !min-h-[40px]" onClick={resume} data-testid="vaani-resume"><Play size={17} /> Resume</button>
            : <button className="btn-ghost !min-h-[40px]" onClick={pause} disabled={!turns.length && s.state === 'idle'} data-testid="vaani-pause"><Pause size={17} /> Pause</button>}
          <button className="btn-ghost !min-h-[40px]" onClick={stop} data-testid="vaani-stop"><Square size={16} /> Stop</button>
          <button className="btn-ghost !min-h-[40px]" onClick={() => void save()} disabled={!turns.length} data-testid="vaani-save"><Save size={17} /> {savedAt ? 'Saved' : 'Save conversation'}</button>
          <button className="btn-ghost !min-h-[40px]" onClick={() => (history ? setHistory(null) : void loadHistory())} data-testid="vaani-history"><History size={17} /> History</button>
          {turns.length > 0 && <button className="btn-ghost !min-h-[40px]" onClick={fresh}><Plus size={17} /> New</button>}
          {paused && <span className="pill bg-amber-pale" data-testid="vaani-paused">Paused · context kept</span>}
        </div>
        {histErr && <Notice tone="warn">{histErr}</Notice>}
        {history && (
          <Card title="Saved conversations" data-testid="vaani-history-list">
            {history.length === 0 ? <p className="text-cap text-ink-mute">Nothing saved yet.</p> : (
              <ul className="divide-y divide-rule">
                {history.map((h) => (
                  <li key={h.id} className="flex items-center gap-2 py-2">
                    <button className="min-w-0 flex-1 text-left" onClick={() => void open(h.id)}>
                      <span className="block truncate font-bold">{h.title}</span>
                      <span className="text-[0.8125rem] text-ink-mute">{h.turn_count} questions · {new Date(h.updated_at).toLocaleString()}{h.status === 'paused' ? ' · paused' : ''}</span>
                    </button>
                    <button className="btn-ghost !min-h-[36px] !px-2" aria-label="Delete" onClick={() => void del(`/api/assistant/conversations/${h.id}`).then(loadHistory, (e: unknown) => toast(errText(e), 'warn'))}><Trash2 size={16} /></button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        )}
        {turns.length === 0 && (
          <Card>
            <p className="mb-2 text-ink-mute">Try:</p>
            <div className="flex flex-wrap gap-2">
              {['aaj ki visit list', 'teeka kiska baaki hai', 'nearest PHC', 'ANM ke sandesh', 'garbhavastha mein khatre ke lakshan kya hain?'].map((x) => (
                <button key={x} className="pill min-h-[36px] border border-rule" onClick={() => void s.send(x)}>{x}</button>
              ))}
            </div>
          </Card>
        )}
        {turns.map((t, i) => (
          <div key={i} className="space-y-2" data-testid="vaani-turn">
            <div className="ml-auto w-fit max-w-[85%] rounded-2xl bg-brand px-4 py-2 text-paper">{t.q}</div>
            <Card className="mr-6">
              {t.err ? <Notice tone="error">{t.err}</Notice> : t.r ? <Result r={t.r} /> : <p className="whitespace-pre-wrap">{t.a || '—'}<span className="mt-1 block text-[0.75rem] text-ink-mute">Saved answer</span></p>}
              {t.offline && <p className="mt-2 text-[0.8125rem] text-ink-mute">Offline — only guideline summaries stored on this phone are available.</p>}
            </Card>
          </div>
        ))}
        <div ref={end} />
        <div className="sticky bottom-[72px] z-10 lg:bottom-4">
          <VoicePanel s={s} testid="vaani" compact placeholder={paused ? 'Paused. Tap Resume, or type to continue.' : 'Speak or type your request'} />
        </div>
      </div>
    </Page>
  );
}

function speakable(r: any): string | null {
  if (r.tool === 'schemes' && r.schemes) return r.schemes.length ? `${r.matches?.[0]?.name}: ${r.schemes.map((x: any) => x.name).join(', ')}` : 'No scheme found for this record.';
  if (r.tool === 'health_question') return r.guidance?.found ? r.guidance.answer?.replace(/\[\d+\]/g, '') : null;
  if (r.items) return r.items.length ? r.items.slice(0, 5).map((x: any) => x.patient ?? x.name ?? x.title).join(', ') : 'Nothing found.';
  if (r.matches) return r.matches.length ? r.matches.map((p: Patient) => p.name).join(', ') : 'No one found with that name.';
  return null;
}

function Result({ r }: { r: any }) {
  if (!r.tool) return <div><p>Sorry, I did not understand. I can help with:</p><ul className="mt-1 list-disc pl-5 text-cap">{(r.suggestions ?? []).map((s: string) => <li key={s}>{SUGGEST[s] ?? s}</li>)}</ul></div>;
  if (r.tool === 'health_question') return <GuidanceView g={r.guidance} />;
  if (r.tool === 'schemes' && r.schemes) return <div><p className="mb-2">Schemes for <b>{r.matches?.[0]?.name}</b>:</p><SchemeList items={r.schemes} /></div>;
  if (r.needs === 'location') return <Notice tone="warn">I need your location for this. Allow location and ask again, or open the Map.</Notice>;
  if (r.proposed_action) {
    const a = r.proposed_action;
    return (
      <div className="space-y-2">
        <p>{a.type === 'record_visit' ? `Record a visit for ${r.matches[0]?.name}?` : `Prepare a ${a.urgency} referral for ${r.matches[0]?.name}?`}</p>
        {a.reasons?.length > 0 && <p className="text-cap text-ink-mute">Based on: {a.reasons.map((x: any) => x.reason).join('; ')}</p>}
        <button className="btn-primary" onClick={() => (a.type === 'record_visit' ? go('visit', a.patient_id) : go('referrals', `new:${a.patient_id}:${a.visit_id ?? ''}`))}>
          {a.type === 'record_visit' ? 'Open visit form' : 'Review and send'}
        </button>
      </div>
    );
  }
  if (r.matches) {
    if (!r.matches.length) return <p>No one in your villages matches that name.</p>;
    return <ul className="space-y-1">{r.matches.map((p: Patient) => <li key={p.id}><button className="font-bold text-brand underline" onClick={() => go('person', p.id)}>{p.name}</button> <span className="text-cap text-ink-mute">{p.programmes.join(', ')}</span></li>)}{r.needs === 'choose_patient' && <li className="text-cap text-ink-mute">Several matches — tap the right person.</li>}</ul>;
  }
  if (r.tool === 'generate_report') return <p>Last {r.period_days} days: {r.visits} visits ({r.by_risk.red} urgent, {r.by_risk.amber} review), {r.referrals} referrals ({r.open_referrals} open). <button className="font-bold text-brand underline" onClick={() => go('reports')}>Open reports</button></p>;
  if (r.items) {
    if (!r.items.length) return <p>{r.hint ?? 'Nothing found.'}</p>;
    return (
      <ul className="divide-y divide-rule">
        {r.items.map((x: any) => (
          <li key={x.id ?? x.appointment_id} className="py-2">
            {x.patient ? <button className="text-left" onClick={() => go('person', x.patient_id)}><b>{x.patient}</b> — {x.title} {x.overdue && <span className="pill bg-danger-pale text-danger">overdue</span>}</button>
              : x.distance_km != null ? <span><b>{x.name}</b> · {x.distance_km} km · {x.verified ? 'verified' : 'not verified (OpenStreetMap)'}</span>
                : <button className="text-left" onClick={() => x.ref_type === 'referral' && go('referral', x.ref_id)}><b>{x.title}</b>{x.body ? ` — ${x.body}` : ''}</button>}
          </li>
        ))}
      </ul>
    );
  }
  return <pre className="text-cap">{JSON.stringify(r, null, 2)}</pre>;
}
