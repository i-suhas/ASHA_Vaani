/**
 * Voice-first text entry with a choice of method. Every method lands in the same text box, which the user can edit.
 *  • Browser dictation — Web Speech API (SpeechRecognition / webkitSpeechRecognition) in the selected locale (e.g. kn-IN).
 *  • Server speech-to-text — the configured provider (Sarvam by default); keys stay on the server.
 *  • Wispr Flow API — server-side, needs WISPR_API_KEY and data-processing approval.
 *  • Wispr Flow app / keyboard dictation — we focus the box; the app types into it. The app controls its own language.
 * Nothing here invents a transcript. Errors are shown as they are. Typed text is kept; new dictation is appended.
 */
import { AlertTriangle, ExternalLink, Keyboard, Mic, Server, Square, Wand2 } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { cx } from '../../components/ui';
import { startRecorder, type RecorderHandle } from '../../services/recorder';
import { ApiError } from '../api';
import { serverSttReady, speechStatus, transcribe, type SpeechStatus } from '../device';
import { L } from '../i18n';
import { DICTATION_LIKELY, describeLocale, langByCode, scriptMismatch } from '../languages';
import { useLocale, useStore } from '../store';

export type VoiceMethod = 'browser' | 'server' | 'wispr_api' | 'wispr_app';
const METHOD_KEY = 'asha-vaani.voice-method';

/* Minimal typing for the Web Speech API (not in lib.dom for all TS versions). */
interface SR extends EventTarget {
  lang: string; continuous: boolean; interimResults: boolean; maxAlternatives: number;
  start(): void; stop(): void; abort(): void;
  onresult: ((e: any) => void) | null; onerror: ((e: any) => void) | null; onend: (() => void) | null; onstart: (() => void) | null;
}
export function speechRecognitionCtor(): (new () => SR) | null {
  const w = window as any;
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export function appendDictation(existing: string, add: string): string {
  const a = add.trim();
  if (!a) return existing;
  if (!existing.trim()) return a;
  return /\s$/.test(existing) ? existing + a : `${existing} ${a}`;
}

export function dictationError(code: string, locale: string): string {
  switch (code) {
    case 'not-allowed':
    case 'service-not-allowed':
      return 'Microphone permission is off. Tap the lock icon in the address bar, allow the microphone for this site, then try again. You can also type.';
    case 'no-speech':
      return 'No speech heard. Hold the phone closer, speak after the beep, or type.';
    case 'audio-capture':
      return 'No microphone was found on this device.';
    case 'network':
      return 'Browser dictation needs internet (the browser sends audio to its speech service). Type now, or try again when online.';
    case 'language-not-supported':
      return `This browser cannot dictate ${describeLocale(locale)} (${locale}). Try Chrome on Android, the server method, or your keyboard's voice typing.`;
    case 'aborted':
      return 'Dictation stopped.';
    default:
      return `Dictation failed (${code}). Type instead, or try another method.`;
  }
}

function initialMethod(): VoiceMethod {
  const saved = localStorage.getItem(METHOD_KEY) as VoiceMethod | null;
  if (saved && ['browser', 'server', 'wispr_api', 'wispr_app'].includes(saved)) return saved;
  return speechRecognitionCtor() ? 'browser' : 'wispr_app';
}

export function VoiceInput({ value, onChange, onSubmit, submitLabel, rows = 3, autoSubmit = false, placeholder, compact = false }: {
  value: string;
  onChange: (v: string) => void;
  onSubmit?: (v: string) => void;
  submitLabel?: string;
  rows?: number;
  autoSubmit?: boolean;
  placeholder?: string;
  /** small dropdown instead of method chips (chat-style composers) */
  compact?: boolean;
}) {
  const lang = useStore((s) => s.lang);
  const online = useStore((s) => s.online);
  const locale = useLocale();
  const [method, setMethodState] = useState<VoiceMethod>(initialMethod);
  const [state, setState] = useState<'idle' | 'listening' | 'transcribing'>('idle');
  const [interim, setInterim] = useState('');
  const [level, setLevel] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const [meta, setMeta] = useState<string | null>(null);
  const [status, setStatus] = useState<SpeechStatus | null>(null);
  const [mismatch, setMismatch] = useState<{ expected: string; found: string } | null>(null);
  const rec = useRef<RecorderHandle | null>(null);
  const sr = useRef<SR | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const valueRef = useRef(value);
  valueRef.current = value;
  const before = useRef<string>('');
  const wisprBase = useRef<string>(value);

  useEffect(() => {
    void speechStatus().then(setStatus);
    return () => {
      rec.current?.cancel();
      sr.current?.abort();
    };
  }, []);

  const setMethod = (m: VoiceMethod) => {
    sr.current?.abort();
    rec.current?.cancel();
    setState('idle');
    setErr(null);
    setMeta(null);
    setMethodState(m);
    localStorage.setItem(METHOD_KEY, m);
    if (m === 'wispr_app') {
      wisprBase.current = valueRef.current;
      setTimeout(() => box.current?.focus(), 0);
    }
  };

  const ready = serverSttReady(status);
  const wisprReady = !!status?.data_processing_approved && !!status?.stt?.wispr?.configured;
  const SRCtor = speechRecognitionCtor();
  const lname = langByCode(locale.split('-')[0])?.name ?? locale;

  const availability: Record<VoiceMethod, { ok: boolean; reason?: string }> = {
    browser: !SRCtor ? { ok: false, reason: 'This browser has no built-in dictation. Use Chrome or Edge, or another method.' } : !online ? { ok: false, reason: 'Browser dictation needs internet. Type, or use keyboard dictation.' } : { ok: true },
    server: !online ? { ok: false, reason: 'Offline: server speech needs internet. Type instead.' } : ready,
    wispr_api: !online ? { ok: false, reason: 'Offline.' } : !status ? { ok: false, reason: 'Server status unknown.' } : !status.data_processing_approved ? { ok: false, reason: 'Wispr Flow API is off until the organisation approves data processing (DATA_PROCESSING_APPROVED).' } : !status.stt?.wispr?.configured ? { ok: false, reason: 'Wispr Flow API key is not configured on the server (WISPR_API_KEY).' } : { ok: true },
    wispr_app: { ok: true },
  };
  const avail = availability[method];

  function checkScript(added: string) {
    setMismatch(scriptMismatch(added, locale));
  }

  function startBrowser() {
    if (!SRCtor) return;
    setErr(null);
    setMeta(null);
    setInterim('');
    before.current = valueRef.current;
    const r = new SRCtor();
    r.lang = locale;
    r.continuous = true;
    r.interimResults = true;
    r.maxAlternatives = 1;
    let finalText = '';
    r.onstart = () => setState('listening');
    r.onresult = (e: any) => {
      let inter = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const t = e.results[i][0].transcript;
        if (e.results[i].isFinal) {
          finalText = appendDictation(finalText, t);
          const next = appendDictation(valueRef.current, t);
          onChange(next);
          valueRef.current = next;
        } else inter += t;
      }
      setInterim(inter);
    };
    r.onerror = (e: any) => {
      if (e.error !== 'aborted') setErr(dictationError(e.error, locale));
    };
    r.onend = () => {
      setState('idle');
      setInterim('');
      sr.current = null;
      if (finalText) {
        setMeta(`Browser dictation · ${locale}`);
        checkScript(finalText);
        if (autoSubmit && onSubmit) onSubmit(valueRef.current);
      }
    };
    sr.current = r;
    try {
      r.start();
    } catch (e) {
      setErr(`Could not start dictation: ${(e as Error).message}`);
    }
  }

  async function startRecorderMethod(provider?: string) {
    setErr(null);
    setMeta(null);
    try {
      rec.current = await startRecorder(
        { silenceMs: 1400, maxMs: 45000 },
        {
          onLevel: (rms) => setLevel(Math.min(1, rms * 12)),
          onStop: async (wav, reason) => {
            rec.current = null;
            setLevel(0);
            if (!wav) {
              setState('idle');
              if (reason === 'nospeech') setErr(dictationError('no-speech', locale));
              return;
            }
            setState('transcribing');
            try {
              const r = await transcribe(wav, locale.split('-')[0], provider);
              const text = appendDictation(valueRef.current, r.text);
              onChange(text);
              checkScript(r.text);
              setMeta(`${r.provider} · ${(r.latency_ms / 1000).toFixed(1)} s${r.language ? ` · heard ${r.language}` : ''}`);
              if (autoSubmit && onSubmit) onSubmit(text);
            } catch (e) {
              setErr(e instanceof ApiError ? e.message : 'Speech service failed');
            } finally {
              setState('idle');
            }
          },
        },
      );
      setState('listening');
    } catch (e: any) {
      setErr(e?.name === 'NotAllowedError' ? dictationError('not-allowed', locale) : 'Could not open the microphone.');
      setState('idle');
    }
  }

  function micPress() {
    if (state === 'listening') {
      if (method === 'browser') sr.current?.stop();
      else rec.current?.stop();
      return;
    }
    if (method === 'browser') startBrowser();
    else if (method === 'server') void startRecorderMethod();
    else if (method === 'wispr_api') void startRecorderMethod('wispr');
    else box.current?.focus();
  }

  const METHODS: { id: VoiceMethod; label: string; icon: typeof Mic }[] = [
    { id: 'browser', label: 'Browser dictation', icon: Mic },
    { id: 'server', label: 'Server speech', icon: Server },
    { id: 'wispr_api', label: 'Wispr Flow API', icon: Wand2 },
    { id: 'wispr_app', label: 'Wispr Flow app / keyboard', icon: Keyboard },
  ];

  return (
    <div className="space-y-2">
      {compact ? (
        <div className="flex flex-wrap items-center gap-2 text-[0.8125rem]">
          <select className="input !min-h-[34px] !w-auto !py-0 text-[0.8125rem]" value={method} onChange={(e) => setMethod(e.target.value as VoiceMethod)} aria-label="Voice input method">
            {METHODS.map((m) => <option key={m.id} value={m.id}>{m.label}{availability[m.id].ok ? '' : ' (off)'}</option>)}
          </select>
          <span className="text-ink-mute" data-testid="dictation-lang">{locale}</span>
        </div>
      ) : (<>
      <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Voice input method">
        {METHODS.map((m) => (
          <button key={m.id} type="button" role="radio" aria-checked={method === m.id} onClick={() => setMethod(m.id)}
            className={cx('pill min-h-[34px] border', method === m.id ? 'border-brand bg-teal-pale text-brand' : 'border-rule bg-paper text-ink-soft')}
            title={availability[m.id].ok ? m.label : availability[m.id].reason}>
            <m.icon size={14} aria-hidden /> {m.label}
            {!availability[m.id].ok && <span className="text-ink-mute">·off</span>}
          </button>
        ))}
      </div>
      <p className="text-[0.8125rem] text-ink-mute" data-testid="dictation-lang">
        Dictation language: <b>{describeLocale(locale)} · {locale}</b>
        {method === 'browser' && !DICTATION_LIKELY.has(locale) && ' (your browser may not support this locale)'}
        {method === 'wispr_app' && ' — Wispr Flow uses the language set inside the Wispr Flow app'}
      </p>
      </>)}
      <div className="flex items-stretch gap-2">
        <button
          type="button"
          onClick={micPress}
          disabled={(!avail.ok && method !== 'wispr_app') || state === 'transcribing'}
          className={cx(
            'relative flex h-[64px] w-[64px] shrink-0 items-center justify-center rounded-full text-white shadow-mic transition-colors disabled:opacity-40 disabled:shadow-none',
            state === 'listening' ? 'bg-danger' : 'bg-teal',
          )}
          aria-label={state === 'listening' ? L(lang, 'stop') : method === 'wispr_app' ? 'Focus the text box for Wispr Flow or keyboard dictation' : `${L(lang, 'speak')} (${locale})`}
          title={avail.ok ? L(lang, 'speak') : avail.reason}
        >
          {state === 'listening' && <span className="absolute inset-0 rounded-full bg-danger/40" style={{ transform: `scale(${1 + level * 0.5})` }} aria-hidden />}
          {state === 'listening' ? <Square size={24} className="relative" /> : method === 'wispr_app' ? <Keyboard size={26} /> : <Mic size={28} />}
        </button>
        <div className="min-w-0 flex-1">
          <textarea
            ref={box}
            className="input min-h-[64px] py-2"
            rows={rows}
            lang={locale}
            value={value}
            onChange={(e) => {
              onChange(e.target.value);
              if (method === 'wispr_app') {
                // everything typed or dictated since Wispr mode was chosen
                const v = e.target.value;
                checkScript(v.startsWith(wisprBase.current) ? v.slice(wisprBase.current.length) : v);
              }
            }}
            placeholder={placeholder ?? L(lang, 'type_here')}
            aria-label="Visit notes text"
            data-testid="voice-text"
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && onSubmit) onSubmit(value);
            }}
          />
          {interim && <p className="mt-1 text-cap italic text-ink-mute" aria-live="polite">… {interim}</p>}
        </div>
      </div>
      {method === 'wispr_app' && (
        <div className="rounded-xl bg-wash p-2 text-[0.8125rem]" data-testid="wispr-help">
          The text box is ready. Use your Wispr Flow shortcut (or your keyboard's mic key) and speak; the text appears here and you can edit it.
          Wispr Flow chooses the language itself: in the Wispr Flow app open <b>Settings → Language</b> and select <b>{lname}</b>.{' '}
          <a className="font-bold text-brand underline" href="https://wisprflow.ai" target="_blank" rel="noreferrer">Wispr Flow <ExternalLink size={12} className="inline" /></a>
        </div>
      )}
      {mismatch && (
        <div className="rounded-xl border border-amber/50 bg-amber-pale p-2 text-cap" role="alert" data-testid="script-warning">
          <p className="font-bold"><AlertTriangle size={15} className="mr-1 inline" />You chose {lname}, but the text is in {mismatch.found} script{/Devanagari/.test(mismatch.found) ? ' — the dictation tool may have produced Hindi' : ''}.</p>
          <p className="mt-1">Check the text before using it. You can:</p>
          <div className="mt-1 flex flex-wrap gap-2">
            {SRCtor && <button type="button" className="btn-ghost !min-h-[36px]" onClick={() => { setMismatch(null); setMethod('browser'); setTimeout(startBrowser, 50); }}>Retry with browser {lname} dictation ({locale})</button>}
            <button type="button" className="btn-ghost !min-h-[36px]" onClick={() => { setMismatch(null); setMethod('wispr_app'); }}>Set {lname} in Wispr Flow and retry</button>
            <button type="button" className="btn-ghost !min-h-[36px]" onClick={() => setMismatch(null)}>Keep the text</button>
          </div>
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-2 text-cap">
        <span className="text-ink-mute" aria-live="polite" data-testid="voice-status">
          {state === 'listening' ? `${L(lang, 'listening')} (${locale})` : state === 'transcribing' ? L(lang, 'transcribing') : meta ?? (avail.ok ? (method === 'wispr_app' ? 'Dictate with Wispr Flow or your keyboard, or type.' : `${L(lang, 'speak')} · ${locale}`) : avail.reason)}
        </span>
        {onSubmit && (
          <button type="button" className="btn-primary" disabled={!value.trim() || state !== 'idle'} onClick={() => onSubmit(value)}>
            {submitLabel ?? L(lang, 'understand')}
          </button>
        )}
      </div>
      {err && <p className="rounded-xl bg-danger-pale p-2 text-cap font-bold text-danger" role="alert">{err}</p>}
      {wisprReady ? null : null}
    </div>
  );
}
