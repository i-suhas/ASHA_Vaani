/**
 * India-wide language intelligence (client side, works offline). Mirrors backend/app/services/languages.py.
 * Recommendation order: 1 explicit choice → 2 current GPS state/district (or assigned village) → 3 browser languages
 * → 4 popular Indian languages → 5 English. Every suggestion says why. Screens are translated only for the
 * languages marked `ui`; others keep English screens while speech, dictation and dates use the chosen locale.
 */
import data from '../config/india_languages.json';
import type { Lang } from '../types';

export interface LangInfo { code: string; name: string; native: string; locale: string; script: string; ui: Lang | null }
export interface Region { name: string; type: 'state' | 'ut'; iso: string[]; capital: string; lat: number; lng: number; languages: string[]; aliases: string[]; districts: Record<string, string[]> }
export type SuggestionSource = 'explicit' | 'location' | 'village' | 'browser' | 'popular' | 'fallback';
export interface Suggestion { code: string; locale: string; name: string; native: string; source: SuggestionSource; reason: string; ui_lang: Lang; ui_translated: boolean }
export interface Place {
  village: string | null; district: string | null; state: string | null; state_iso?: string | null; lat?: number; lng?: number;
  source: 'gps' | 'search' | 'map' | 'village' | 'offline gazetteer' | 'nominatim'; approximate?: boolean; note?: string | null; at?: string;
  /** v3.2: richer address when the live provider has it; accuracy of the GPS fix; whether the name came from a live service */
  street?: string | null; locality?: string | null; postcode?: string | null; formatted?: string | null; accuracy_m?: number | null;
  live?: boolean; provider?: string | null; nearby?: { streets: string[]; areas: string[] } | null;
}

export const LANGUAGES = data.languages as LangInfo[];
export const REGIONS = data.regions as Region[];
export const POPULAR = data.popular as string[];
export const GAZETTEER = data.gazetteer as { name: string; state: string; district: string | null; lat: number; lng: number; kind: string }[];

const norm = (s: string | null | undefined) =>
  (s ?? '').normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/&/g, 'and').replace(/[^a-z0-9]+/g, ' ').trim();

export const langByCode = (c: string) => LANGUAGES.find((l) => l.code === c.toLowerCase()) ?? null;

export function validLocale(tag: string): boolean {
  if (!tag || tag.length > 35) return false;
  try {
    return Intl.getCanonicalLocales(tag.replace(/_/g, '-')).length === 1;
  } catch {
    return false;
  }
}
export function canonicalLocale(tag: string): string {
  try {
    return Intl.getCanonicalLocales(tag.replace(/_/g, '-'))[0];
  } catch {
    return tag;
  }
}

export function findRegion(state?: string | null, iso?: string | null): Region | null {
  if (iso) {
    const r = REGIONS.find((x) => x.iso.includes(iso.toUpperCase()));
    if (r) return r;
  }
  const n = norm(state);
  if (!n) return null;
  return REGIONS.find((r) => norm(r.name) === n || r.aliases.some((a) => norm(a) === n)) ?? null;
}

export function districtLanguages(r: Region, district?: string | null): { langs: string[]; matched: string | null } {
  const n = norm(district).replace(/ district$/, '');
  if (n) for (const [k, v] of Object.entries(r.districts)) if (norm(k) === n || n.split(' ').includes(norm(k)) || n.startsWith(norm(k))) return { langs: v, matched: k };
  return { langs: r.languages, matched: null };
}

function suggestion(code: string, source: SuggestionSource, reason: string, locale?: string): Suggestion {
  const l = langByCode(code);
  if (!l) return { code, locale: locale ?? code, name: locale ?? code, native: locale ?? code, source, reason, ui_lang: 'en', ui_translated: false };
  return { code: l.code, locale: locale ?? l.locale, name: l.name, native: l.native, source, reason, ui_lang: l.ui ?? 'en', ui_translated: !!l.ui };
}

export function recommend(o: { explicit?: string | null; place?: Place | null; villageState?: string | null; browser?: readonly string[] }): {
  recommended: Suggestion; options: Suggestion[]; region: Region | null; matched: string | null;
} {
  const out: Suggestion[] = [];
  const seen = new Set<string>();
  const add = (s: Suggestion) => {
    if (!seen.has(s.locale.toLowerCase())) {
      seen.add(s.locale.toLowerCase());
      out.push(s);
    }
  };
  if (o.explicit && validLocale(o.explicit)) {
    const loc = canonicalLocale(o.explicit);
    const base = loc.split('-')[0];
    add(suggestion(base, 'explicit', langByCode(base) ? 'You chose this language.' : 'You chose this custom locale.', loc));
  }
  const region = findRegion(o.place?.state, o.place?.state_iso);
  let matched: string | null = null;
  if (region) {
    const d = districtLanguages(region, o.place?.district);
    matched = d.matched ? `${d.matched} district, ${region.name}` : region.name;
    d.langs.forEach((c, i) => add(suggestion(c, 'location', `${i === 0 ? 'Most used' : 'Also widely used'} in ${matched} (${o.place?.source === 'gps' ? 'your current GPS location' : 'the place you chose'}).`)));
  }
  const vr = findRegion(o.villageState);
  if (vr && vr !== region) vr.languages.slice(0, 4).forEach((c, i) => add(suggestion(c, 'village', `${i === 0 ? 'Main' : 'Also used'} language of ${vr.name}, where your assigned village is.`)));
  for (const b of o.browser ?? []) {
    const base = b.split('-')[0].toLowerCase();
    const l = langByCode(base);
    if (l) add(suggestion(base, 'browser', `Your phone or browser is set to ${l.name}.`));
  }
  POPULAR.forEach((c) => add(suggestion(c, 'popular', 'Widely spoken across India.')));
  add(suggestion('en', 'fallback', 'English fallback.'));
  return { recommended: out[0], options: out, region, matched };
}

/** Which translated screen language to use for a locale (English when no translation exists — never blocks the user). */
export function uiLangFor(locale: string): Lang {
  return langByCode(locale.split('-')[0])?.ui ?? 'en';
}

export function describeLocale(locale: string): string {
  const l = langByCode(locale.split('-')[0]);
  if (l) return `${l.native} (${l.name})`;
  try {
    return new Intl.DisplayNames(['en'], { type: 'language' }).of(locale) ?? locale;
  } catch {
    return locale;
  }
}

// ───────── scripts: used to warn when dictation output is in a different script than the chosen language ─────────

const SCRIPT_RANGES: Record<string, [number, number]> = {
  Deva: [0x0900, 0x097f], Beng: [0x0980, 0x09ff], Guru: [0x0a00, 0x0a7f], Gujr: [0x0a80, 0x0aff], Orya: [0x0b00, 0x0b7f], Taml: [0x0b80, 0x0bff],
  Telu: [0x0c00, 0x0c7f], Knda: [0x0c80, 0x0cff], Mlym: [0x0d00, 0x0d7f], Arab: [0x0600, 0x06ff], Olck: [0x1c50, 0x1c7f], Mtei: [0xabc0, 0xabff], Latn: [0x0041, 0x024f],
};
export const SCRIPT_NAME: Record<string, string> = {
  Deva: 'Devanagari (Hindi/Marathi)', Beng: 'Bengali–Assamese', Guru: 'Gurmukhi (Punjabi)', Gujr: 'Gujarati', Orya: 'Odia', Taml: 'Tamil', Telu: 'Telugu', Knda: 'Kannada',
  Mlym: 'Malayalam', Arab: 'Perso-Arabic (Urdu)', Olck: 'Ol Chiki (Santali)', Mtei: 'Meetei Mayek', Latn: 'Latin',
};

export function scriptCounts(text: string): Record<string, number> {
  const c: Record<string, number> = {};
  for (const ch of text) {
    const cp = ch.codePointAt(0)!;
    for (const [s, [a, b]] of Object.entries(SCRIPT_RANGES)) if (cp >= a && cp <= b) c[s] = (c[s] ?? 0) + 1;
  }
  return c;
}

/**
 * Returns a warning when newly dictated text is mostly in an Indian script other than the chosen language's script
 * (e.g. Kannada chosen, Devanagari produced → the dictation tool probably produced Hindi). Latin text is allowed
 * (numbers, units, English medical words) and never triggers a warning.
 */
export function scriptMismatch(text: string, locale: string): { expected: string; found: string } | null {
  const l = langByCode(locale.split('-')[0]);
  if (!l || l.script === 'Latn') return null;
  const c = scriptCounts(text);
  delete c.Latn;
  const total = Object.values(c).reduce((a, b) => a + b, 0);
  if (total < 3) return null;
  const [top, n] = Object.entries(c).sort((a, b) => b[1] - a[1])[0];
  if (top !== l.script && n / total > 0.5) return { expected: SCRIPT_NAME[l.script] ?? l.script, found: SCRIPT_NAME[top] ?? top };
  return null;
}

export function formatDate(d: string | Date, locale: string, opts: Intl.DateTimeFormatOptions = { day: 'numeric', month: 'short', year: 'numeric' }): string {
  const dt = typeof d === 'string' ? new Date(d) : d;
  try {
    return new Intl.DateTimeFormat(locale, opts).format(dt);
  } catch {
    return new Intl.DateTimeFormat('en-IN', opts).format(dt);
  }
}

/** Browser SpeechRecognition locales we expect to work for Indian languages (Chrome/Edge). Others may still work. */
export const DICTATION_LIKELY = new Set(['hi-IN', 'kn-IN', 'te-IN', 'ta-IN', 'ml-IN', 'mr-IN', 'bn-IN', 'gu-IN', 'pa-IN', 'ur-IN', 'en-IN', 'ne-NP', 'or-IN']);
