/**
 * Text-to-speech read-back (Web Speech Synthesis) with on-screen captions.
 *
 * - Picks a voice for the active language; if the device has none (common for kn/te on
 *   desktop), Marathi falls back to a Hindi voice and other languages fall back to English,
 *   using the English wording so the audio still makes sense.
 * - Long text is split into sentences (Chrome stops long utterances after ~15 s).
 * - Every promise resolves even if the browser never fires `onend`.
 * - If autoplay rules block speech before the first tap, the caption still shows and
 *   `blocked` is set so the UI can offer a replay button.
 */
import type { Lang } from '../types';

export type TextBuilder = string | ((lang: Lang) => string);

export interface TtsState {
  speaking: boolean;
  caption: string | null;
  captionLang: Lang;
  fallbackNote: string | null;
  blocked: boolean;
  muted: boolean;
}

const BCP47: Record<Lang, string> = { hi: 'hi-IN', en: 'en-IN', kn: 'kn-IN', mr: 'mr-IN', te: 'te-IN' };
const LABEL: Record<Lang, string> = { hi: 'Hindi', en: 'English', kn: 'Kannada', mr: 'Marathi', te: 'Telugu' };

let state: TtsState = { speaking: false, caption: null, captionLang: 'en', fallbackNote: null, blocked: false, muted: false };
const listeners = new Set<() => void>();
let generation = 0;
let captionTimer: ReturnType<typeof setTimeout> | null = null;

function set(p: Partial<TtsState>) {
  state = { ...state, ...p };
  listeners.forEach((l) => l());
}

export const tts = {
  subscribe(fn: () => void) {
    listeners.add(fn);
    return () => listeners.delete(fn);
  },
  getState: () => state,

  supported(): boolean {
    return typeof window !== 'undefined' && 'speechSynthesis' in window;
  },

  setMuted(muted: boolean) {
    set({ muted });
    if (muted) this.stop();
  },

  voices(): SpeechSynthesisVoice[] {
    return this.supported() ? window.speechSynthesis.getVoices() : [];
  },

  voiceFor(lang: Lang): { voice: SpeechSynthesisVoice | null; speakLang: Lang } {
    const vs = this.voices();
    const find = (l: Lang) => {
      const tag = BCP47[l].toLowerCase();
      return (
        vs.find((v) => v.lang.replace('_', '-').toLowerCase() === tag) ??
        vs.find((v) => v.lang.toLowerCase().startsWith(l)) ??
        null
      );
    };
    const direct = find(lang);
    if (direct) return { voice: direct, speakLang: lang };
    if (lang === 'mr') {
      const hi = find('hi');
      if (hi) return { voice: hi, speakLang: 'mr' }; // Devanagari reads acceptably with a Hindi voice
    }
    const en = find('en') ?? vs.find((v) => v.lang.toLowerCase().startsWith('en')) ?? null;
    return { voice: en, speakLang: 'en' };
  },

  stop() {
    generation++;
    if (this.supported()) window.speechSynthesis.cancel();
    set({ speaking: false });
  },

  dismissCaption() {
    set({ caption: null, fallbackNote: null });
  },

  /** Speak and caption. Resolves when speech finishes (or immediately-ish when muted/unsupported). */
  speak(text: TextBuilder, lang: Lang): Promise<void> {
    const gen = ++generation;
    const local = typeof text === 'function' ? text(lang) : text;
    if (captionTimer) clearTimeout(captionTimer);

    if (!this.supported() || state.muted) {
      set({ caption: local, captionLang: lang, fallbackNote: state.muted ? 'Sound is off' : null, speaking: false });
      captionTimer = setTimeout(() => gen === generation && set({ caption: null }), Math.min(9000, 2500 + local.length * 40));
      return new Promise((r) => setTimeout(r, state.muted ? 350 : 600));
    }

    const synth = window.speechSynthesis;
    synth.cancel();
    const { voice, speakLang } = this.voiceFor(lang);
    const spoken = speakLang === lang ? local : typeof text === 'function' ? text(speakLang) : local;
    const fallbackNote = speakLang !== lang ? `No ${LABEL[lang]} voice on this device — reading in ${LABEL[speakLang]}` : null;
    set({ speaking: true, caption: local, captionLang: lang, fallbackNote, blocked: false });

    const chunks = spoken.match(/[^.!?।]+[.!?।]?/g)?.map((s) => s.trim()).filter(Boolean) ?? [spoken];
    return new Promise<void>((resolve) => {
      let i = 0;
      let finished = false;
      const done = () => {
        if (finished) return;
        finished = true;
        if (gen === generation) {
          set({ speaking: false });
          captionTimer = setTimeout(() => gen === generation && set({ caption: null, fallbackNote: null }), 4000);
        }
        resolve();
      };
      const estimate = Math.min(20000, 1500 + spoken.length * 85);
      const safety = setTimeout(done, estimate * 1.6 + 1500);
      const next = () => {
        if (gen !== generation) {
          clearTimeout(safety);
          return done();
        }
        if (i >= chunks.length) {
          clearTimeout(safety);
          return done();
        }
        const u = new SpeechSynthesisUtterance(chunks[i++]);
        if (voice) u.voice = voice;
        u.lang = voice?.lang ?? BCP47[speakLang];
        u.rate = 0.95;
        u.onend = () => next();
        u.onerror = (e: any) => {
          if (e?.error === 'not-allowed') {
            set({ blocked: true });
            clearTimeout(safety);
            return done();
          }
          next();
        };
        synth.speak(u);
      };
      next();
    });
  },
};

// voices load asynchronously in Chrome
if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
  window.speechSynthesis.onvoiceschanged = () => listeners.forEach((l) => l());
}
