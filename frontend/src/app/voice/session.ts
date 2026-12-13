/**
 * One shared voice session controller for every voice feature (Speak a task, registration, edit, visit, search).
 *
 * Loop: listen → (≈2.2 s of silence after real speech) → process → speak the reply → if another answer is expected,
 * listen again automatically. The microphone is never open while Vaani is speaking (no self-capture), a pause only
 * triggers processing (never a write), and the worker can stop or cancel at any time. Typed text goes through the
 * same handler. Capture: browser speech recognition (locale of the chosen language) when available, otherwise the
 * server speech-to-text when it is configured; otherwise the session says so and the worker types.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { startRecorder, type RecorderHandle } from '../../services/recorder';
import { tts } from '../../services/tts';
import { ApiError } from '../api';
import { say, serverSttReady, speechStatus, transcribe } from '../device';
import { useLocale, useStore } from '../store';
import { dictationError, speechRecognitionCtor } from '../ui/VoiceInput';

export type VoiceState =
  | 'idle' | 'requesting' | 'listening' | 'silence' | 'processing' | 'clarifying' | 'speaking'
  | 'confirm' | 'executing' | 'completed' | 'error' | 'cancelled';

export interface Reply {
  /** what Vaani says (also shown as a caption) */
  say?: string | null;
  /** open the microphone again after speaking (another answer is expected) */
  listen?: boolean;
  /** state to show while waiting for that answer */
  state?: VoiceState;
}

export const STATE_LABEL: Record<VoiceState, string> = {
  idle: 'Tap the microphone and speak', requesting: 'Allow the microphone…', listening: 'Listening…', silence: 'Got it — one moment',
  processing: 'Understanding…', clarifying: 'Answer the question', speaking: 'Vaani is speaking', confirm: 'Say yes, no or a correction',
  executing: 'Saving…', completed: 'Done', error: 'Could not finish (see the message below)', cancelled: 'Stopped. Nothing more will be saved.',
};

const SILENCE_MS = 2200;
const MAX_LISTEN_MS = 30000;

export function useVoiceSession(handler: (text: string) => Promise<Reply>) {
  const lang = useStore((s) => s.lang);
  const online = useStore((s) => s.online);
  const locale = useLocale();
  const [state, setState] = useState<VoiceState>('idle');
  const [interim, setInterim] = useState('');
  const [heard, setHeard] = useState('');
  const [caption, setCaption] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [muted, setMuted] = useState(tts.getState().muted);
  const active = useRef(false);
  const stopper = useRef<(() => void) | null>(null);
  const handlerRef = useRef(handler);
  handlerRef.current = handler;
  const lastSay = useRef('');
  /** Bumped by every new start / typed send / cancel: callbacks from an older capture or turn are ignored (no stale results). */
  const gen = useRef(0);
  /** A turn is being processed: a second one (double tap, late recogniser result) is dropped instead of sent twice. */
  const inTurn = useRef(false);

  useEffect(() => () => {
    gen.current++;
    active.current = false;
    stopper.current?.();
    tts.stop();
  }, []);

  /** Capture one utterance. Resolves with the text ('' = nothing heard). */
  const capture = useCallback(async (): Promise<string> => {
    const SR = speechRecognitionCtor();
    if (SR && online) {
      return new Promise<string>((resolve, reject) => {
        const r = new SR();
        r.lang = locale;
        r.continuous = true;
        r.interimResults = true;
        r.maxAlternatives = 1;
        let finalText = '';
        let partial = '';
        let lastAt = 0;
        let done = false;
        const finish = (err?: string) => {
          if (done) return;
          done = true;
          clearInterval(tick);
          stopper.current = null;
          try { r.stop(); } catch { /* already stopped */ }
          if (err && err !== 'no-speech' && err !== 'aborted') reject(new Error(dictationError(err, locale)));
          else resolve((finalText.trim() || partial).trim());
        };
        const started = Date.now();
        const tick = setInterval(() => {
          // silence after real speech → stop and process; hard cap on very long turns
          if (lastAt && Date.now() - lastAt > SILENCE_MS) { setState('silence'); finish(); }
          else if (Date.now() - started > MAX_LISTEN_MS) finish();
          else if (!lastAt && Date.now() - started > 9000) finish(); // nothing said
        }, 200);
        r.onresult = (e: any) => {
          let fin = '', mid = '';
          for (let i = 0; i < e.results.length; i++) {
            const t = e.results[i][0].transcript;
            if (e.results[i].isFinal) fin += t + ' '; else mid += t;
          }
          finalText = fin;
          partial = (fin + mid).trim();
          lastAt = Date.now();
          setInterim((fin + mid).trim());
        };
        r.onerror = (e: any) => finish(e.error);
        r.onend = () => {
          // some browsers end on their own after a pause: treat as end of utterance
          if (!done) finish();
        };
        stopper.current = () => finish();
        setState('listening');
        r.start();
      });
    }
    const st = await speechStatus();
    if (!serverSttReady(st).ok) throw new Error(!online ? 'You are offline: speech recognition needs a connection. Type instead — it works the same.' : `No speech input on this device. ${serverSttReady(st).reason ?? ''} Type instead.`);
    setState('requesting');
    return new Promise<string>((resolve, reject) => {
      let h: RecorderHandle | null = null;
      startRecorder({ silenceMs: SILENCE_MS, maxMs: MAX_LISTEN_MS }, {
        async onStop(wav, reason) {
          stopper.current = null;
          if (!wav || reason === 'nospeech') return resolve('');
          setState('processing');
          try {
            const t = await transcribe(wav, lang);
            setInterim(t.text);
            resolve(t.text);
          } catch (e) {
            reject(new Error(e instanceof ApiError ? e.message : String(e)));
          }
        },
      }).then((x) => { h = x; setState('listening'); stopper.current = () => h?.stop(); }, (e) => reject(new Error(String(e?.message ?? e))));
    });
  }, [online, locale, lang]);

  const speak = useCallback(async (text: string) => {
    if (!text) return;
    lastSay.current = text;
    setCaption(text);
    setState('speaking');
    try { await say(text, lang); } catch { /* caption is still shown */ }
  }, [lang]);

  /** Run one turn with given text (typed or captured) and continue the loop if the reply expects an answer. */
  const turn = useCallback(async (text: string, my: number): Promise<void> => {
    if (inTurn.current) return; // one request at a time
    inTurn.current = true;
    setHeard(text);
    setInterim('');
    setError(null);
    setState('processing');
    let rep: Reply;
    try {
      rep = await handlerRef.current(text);
    } catch (e) {
      inTurn.current = false;
      if (my !== gen.current) return;
      setError(e instanceof ApiError ? e.message : String((e as Error)?.message ?? e));
      setState('error');
      active.current = false;
      return;
    }
    inTurn.current = false;
    if (my !== gen.current) return; // cancelled or superseded while the server was answering
    if (rep.say) await speak(rep.say);
    if (my !== gen.current) return;
    if (rep.listen && active.current) {
      setState(rep.state ?? 'clarifying');
      await listenLoop(my);
    } else {
      setState(rep.state ?? (rep.listen ? 'clarifying' : 'completed'));
      active.current = false;
    }
  }, [speak]); // eslint-disable-line react-hooks/exhaustive-deps

  const listenLoop = useCallback(async (my: number): Promise<void> => {
    setError(null);
    let text = '';
    try {
      text = await capture();
    } catch (e) {
      if (my !== gen.current) return;
      setError(String((e as Error).message));
      setState('error');
      active.current = false;
      return;
    }
    if (my !== gen.current || !active.current) return; // stopped by a typed answer, cancel or a newer start
    if (!text) {
      setState('idle');
      setError('I did not hear anything. Tap the microphone and speak, or type.');
      active.current = false;
      return;
    }
    await turn(text, my);
  }, [capture, turn]);

  /** Mic button: start a conversation turn (or stop listening if already listening → the words so far are processed). */
  const start = useCallback(async (prompt?: string) => {
    if (active.current && (state === 'listening' || state === 'silence')) { stopper.current?.(); return; }
    if (inTurn.current) return;
    const my = ++gen.current;
    stopper.current?.();
    tts.stop();
    active.current = true;
    setError(null);
    if (prompt) await speak(prompt);
    if (my !== gen.current) return;
    await listenLoop(my);
  }, [state, listenLoop, speak]);

  /** Typed input: same handler. Any open microphone is closed and its partial words are discarded. */
  const send = useCallback(async (text: string) => {
    if (!text.trim() || inTurn.current) return;
    const my = ++gen.current;
    stopper.current?.();
    tts.stop();
    await turn(text.trim(), my);
  }, [turn]);

  /** End the conversation now (after a save, or from a button): no more listening, speaking or callbacks. */
  const end = useCallback((final: VoiceState = 'completed') => {
    gen.current++;
    active.current = false;
    stopper.current?.();
    setInterim('');
    setState(final);
  }, []);

  const stop = useCallback(() => { stopper.current?.(); }, []);
  const cancel = useCallback(() => {
    gen.current++;
    active.current = false;
    inTurn.current = false;
    stopper.current?.();
    tts.stop();
    setInterim('');
    setState('cancelled');
  }, []);
  const toggleMute = useCallback(() => { const m = !tts.getState().muted; tts.setMuted(m); setMuted(m); }, []);
  const replay = useCallback(() => { if (lastSay.current) void say(lastSay.current, lang); }, [lang]);
  const stopSpeaking = useCallback(() => tts.stop(), []);
  const reset = useCallback(() => { cancel(); setHeard(''); setCaption(''); setError(null); setState('idle'); }, [cancel]);

  return { state, interim, heard, caption, error, muted, start, send, stop, cancel, end, reset, speak, toggleMute, replay, stopSpeaking, setState, active };
}
