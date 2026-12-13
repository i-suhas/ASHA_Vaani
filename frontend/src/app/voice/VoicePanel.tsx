import { Mic, RotateCcw, Send, Square, Volume2, VolumeX, X } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import { cx } from '../../components/ui';
import { STATE_LABEL, type useVoiceSession } from './session';

type Session = ReturnType<typeof useVoiceSession>;

/** The one microphone UI used by every voice feature. */
export function VoicePanel({ s, prompt, placeholder, children, compact = false, testid = 'voice' }: {
  s: Session; prompt?: string; placeholder?: string; children?: ReactNode; compact?: boolean; testid?: string;
}) {
  const [typed, setTyped] = useState('');
  const listening = s.state === 'listening' || s.state === 'requesting';
  const busy = s.state === 'processing' || s.state === 'executing' || s.state === 'silence';
  return (
    <div className={cx('rounded-2xl border border-rule bg-paper shadow-lift', compact ? 'p-3' : 'p-4')} data-testid={testid} data-state={s.state}>
      <div className={cx('flex items-center gap-4', compact ? '' : 'flex-col text-center sm:flex-row sm:text-left')}>
        <button
          className={cx('relative flex shrink-0 items-center justify-center rounded-full text-paper shadow-lift transition',
            compact ? 'h-14 w-14' : 'h-20 w-20', listening ? 'bg-danger' : 'bg-brand hover:bg-teal-deep')}
          onClick={() => void s.start(prompt)} aria-label={listening ? 'Stop listening' : 'Tap and speak'} data-testid={`${testid}-mic`}>
          {listening ? <Square size={compact ? 22 : 30} /> : <Mic size={compact ? 24 : 34} />}
          {listening && <span className="absolute inset-0 animate-ping rounded-full bg-danger/30" aria-hidden />}
        </button>
        <div className="min-w-0 flex-1">
          <p className="font-bold" aria-live="polite" data-testid={`${testid}-state`}>{STATE_LABEL[s.state]}</p>
          {(listening || busy) && (
            <div className="my-1 flex h-6 items-end gap-1" aria-hidden>
              {Array.from({ length: 14 }).map((_, i) => (
                <span key={i} className={cx('w-1.5 rounded-full bg-teal', listening ? 'animate-pulse' : 'opacity-40')}
                  style={{ height: `${30 + ((i * 37) % 70)}%`, animationDelay: `${i * 70}ms` }} />
              ))}
            </div>
          )}
          {(s.interim || s.heard) && <p className="text-cap text-ink-soft" data-testid={`${testid}-heard`}>“{s.interim || s.heard}”</p>}
        </div>
        <div className="flex shrink-0 gap-1">
          {(listening || busy || s.state === 'speaking') && <button className="btn-ghost !min-h-[40px] !px-2" onClick={s.cancel} aria-label="Cancel"><X size={18} /></button>}
          <button className="btn-ghost !min-h-[40px] !px-2" onClick={s.toggleMute} aria-label={s.muted ? 'Sound on' : 'Mute'} title={s.muted ? 'Sound on' : 'Mute'}>{s.muted ? <VolumeX size={18} /> : <Volume2 size={18} />}</button>
          {s.caption && <button className="btn-ghost !min-h-[40px] !px-2" onClick={s.replay} aria-label="Replay" title="Replay"><RotateCcw size={18} /></button>}
        </div>
      </div>
      {s.caption && <p className={cx('mt-3 rounded-xl bg-wash p-3', compact ? 'max-h-20 overflow-y-auto text-cap' : 'text-lead')} aria-live="polite" data-testid={`${testid}-caption`}>{s.caption}</p>}
      {s.error && <p className="mt-2 rounded-xl bg-amber-pale p-2 text-cap" role="alert">{s.error}</p>}
      {children}
      <form className="mt-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); const t = typed; setTyped(''); void s.send(t); }}>
        <input className="input min-w-0 flex-1" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={placeholder ?? 'Or type here (keyboard or Wispr Flow dictation works too)'}
          aria-label="Type instead" data-testid={`${testid}-text`} />
        <button className="btn-primary !px-3" disabled={!typed.trim() || busy} aria-label="Send" data-testid={`${testid}-send`}><Send size={18} /></button>
      </form>
    </div>
  );
}
