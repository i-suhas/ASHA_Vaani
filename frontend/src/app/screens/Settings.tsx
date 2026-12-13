import { LogOut, RefreshCw, Trash2 } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Toggle } from '../../components/ui';
import { TeamCredit } from '../../components/shell/Brand';
import { liveConnected } from '../events';
import { permissionState, speechStatus, type SpeechStatus } from '../device';
import { L } from '../i18n';
import { LanguagePanel, LocationPanel } from '../ui/LocationLanguage';
import { discardOp, flush, retryOp, setSpeakNotices, setTheme, signOut, useStore } from '../store';
import { ago, Card, Empty, Notice, Page } from '../ui/kit';
import { get } from '../api';

export default function Settings() {
  const { user, lang, theme, outbox, lastSync, speakNotices, online, dataAt } = useStore();
  const [sp, setSp] = useState<SpeechStatus | null>(null);
  const [geo, setGeo] = useState<string>('…');
  useEffect(() => {
    void speechStatus(true).then(setSp);
    void permissionState().then(setGeo);
  }, []);
  return (
    <Page title={L(lang, 'settings')} sub={`${user?.name ?? ''} · ${user?.phone_masked} · ${user?.role?.toUpperCase()}`}>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Location and language">
          <LocationPanel compact />
          <hr className="my-4 border-rule" />
          <LanguagePanel />
        </Card>
        <SystemStatus />
        <Card title="Display">
          <div className="space-y-2">
            <Toggle checked={theme === 'dark'} onChange={(v) => setTheme(v ? 'dark' : 'light')} label="Dark theme" />
            <Toggle checked={speakNotices} onChange={setSpeakNotices} label="Read new messages aloud" sub="Uses the server voice when available, otherwise the phone's voice." />
          </div>
        </Card>
        <Card title="Sync">
          <p className="text-cap">{online ? 'Online' : 'Offline'} · live updates {liveConnected() ? 'connected' : 'polling every 30 s'} · last sync {lastSync ? ago(lastSync) : 'not this session'} · records fetched {ago(dataAt)}</p>
          <button className="btn-ghost mt-2" onClick={() => flush()}><RefreshCw size={16} /> Sync now</button>
          <h3 className="mt-4 font-bold">Waiting to be sent ({outbox.length})</h3>
          {outbox.length === 0 ? <Empty>Nothing waiting.</Empty> : (
            <ul className="mt-2 space-y-2">{outbox.map((o) => (
              <li key={o.op_id} className="rounded-xl border border-rule p-2 text-cap">
                <b>{o.label}</b> · {o.status} · {ago(o.created_at)}
                {o.error && <span className="block text-danger">{o.error}</span>}
                {(o.status === 'rejected' || o.status === 'conflict') && (
                  <span className="mt-1 flex gap-2">
                    <button className="btn-ghost !min-h-[34px]" onClick={() => retryOp(o)}>Retry</button>
                    <button className="btn-ghost !min-h-[34px] text-danger" onClick={() => confirm('Discard this record? It was never saved on the server.') && discardOp(o.op_id)}>Discard</button>
                  </span>
                )}
              </li>
            ))}</ul>
          )}
        </Card>
        <Card title="Voice and AI services (server)">
          {!sp ? <p className="text-cap text-ink-mute">Status unavailable (offline?).</p> : (
            <ul className="space-y-1 text-cap">
              <li>Data-processing approval: <b>{sp.data_processing_approved ? 'yes' : 'no — cloud speech and AI are off'}</b></li>
              <li>Speech-to-text: <b>{sp.stt_provider}</b> — {sp.stt[sp.stt_provider]?.configured ? 'configured' : 'no API key'}</li>
              <li>Voice output: <b>{sp.tts_provider}</b> — {sp.tts_provider === 'none' ? 'phone voice' : sp.tts[sp.tts_provider]?.configured ? 'configured' : 'no API key (phone voice used)'}</li>
              <li>Wispr Flow (optional): dictate into any text box with the Wispr Flow app, or the server can use it as the speech provider when <code>STT_PROVIDER=wispr</code>.</li>
            </ul>
          )}
          <Notice className="mt-3">Speech recognition needs internet. Offline, type or use your keyboard's voice typing.</Notice>
        </Card>
        <Card title="Privacy">
          <ul className="list-disc space-y-1 pl-5 text-cap">
            <li>Location permission: <b>{geo}</b>. Read only when you tap a location button.</li>
            <li>Recordings are sent to the server for transcription and are not stored.</li>
            <li>This phone keeps a copy of your villages' records for offline use. It is deleted when you sign out.</li>
            <li>Health guidance answers come from guideline documents only; patient records are never sent to the AI model.</li>
          </ul>
          <button className="btn-danger mt-4" onClick={() => (outbox.length && !confirm(`${outbox.length} record(s) have not been sent yet and will be lost. Sign out anyway?`) ? null : signOut())}>
            <LogOut size={18} /> {L(lang, 'sign_out')}
          </button>
          <button className="btn-ghost ml-2 mt-4" onClick={async () => { if (!confirm('Delete the cached app files and data on this phone and reload?')) return; await signOut(); const regs = await navigator.serviceWorker?.getRegistrations?.(); await Promise.all((regs ?? []).map((r) => r.unregister())); for (const k of await caches.keys()) await caches.delete(k); location.reload(); }}>
            <Trash2 size={18} /> Reset app on this phone
          </button>
        </Card>
      </div>
      <TeamCredit className="mt-6" />
    </Page>
  );
}

/** What is really configured on the server (no secrets): speech, LLM, database, knowledge base, rules. */
function SystemStatus() {
  const [c, setC] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    get('/api/config/status').then(setC, (e) => setErr(String(e?.message ?? e)));
  }, []);
  const row = (k: string, v: string, ok?: boolean) => (
    <div className="flex justify-between gap-3 border-t border-rule py-1.5 first:border-0"><span className="text-ink-mute">{k}</span><span className={ok === false ? 'font-bold text-danger' : 'font-bold'}>{v}</span></div>
  );
  return (
    <Card title="System status">
      {err ? <Notice tone="warn">{err}</Notice> : !c ? <p className="text-ink-mute">…</p> : (
        <div className="text-cap" data-testid="system-status">
          {row('Mode', `${c.env}${c.local_only ? ' · local only (no cloud)' : ''}`)}
          {row('Speech-to-text', `${c.speech?.stt_provider ?? 'browser only'}${c.speech?.stt?.[c.speech?.stt_provider]?.configured ? '' : ' (not configured)'}`, !!c.speech?.stt?.[c.speech?.stt_provider]?.configured)}
          {row('AI helper (optional)', c.llm?.usable ? `${c.llm.provider} · ${c.llm.model}` : `off — ${c.llm?.reason ?? 'rules only'}`)}
          {row('Planner', c.voice?.planner ?? '—')}
          {row('Nearby search', c.database?.nearby_method ?? '—')}
          {row('Knowledge base', c.knowledge_base?.ready ? `${c.knowledge_base.documents} documents` : 'not loaded', c.knowledge_base?.ready)}
          {row('Clinical rules', `${c.rules?.config_version} · ${c.rules?.status}`, false)}
          {c.knowledge_base?.note && <p className="mt-2 text-ink-mute">{c.knowledge_base.note}</p>}
          <p className="mt-2 text-ink-mute">Cloud speech and AI are used only when the server says data processing is approved ({c.data_processing_approved ? 'approved' : 'not approved'}).</p>
        </div>
      )}
    </Card>
  );
}
