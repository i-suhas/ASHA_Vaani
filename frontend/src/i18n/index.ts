import type { Lang } from '../types';
import { STRINGS, type StringKey } from './strings';

export type { StringKey };

export function t(lang: Lang, key: StringKey, params: Record<string, string | number> = {}): string {
  const entry = STRINGS[key] as Record<Lang, string>;
  let s = entry?.[lang] ?? entry?.en ?? key;
  for (const [k, v] of Object.entries(params)) s = s.split(`{${k}}`).join(String(v));
  return s;
}

/** Joins items naturally: "A, B or C" in the given language. */
export function joinOr(lang: Lang, items: string[]): string {
  if (items.length <= 1) return items.join('');
  return `${items.slice(0, -1).join(', ')} ${t(lang, 'or')} ${items[items.length - 1]}`;
}

export function formatDate(iso: string, lang: Lang): string {
  const locale = { hi: 'hi-IN', en: 'en-IN', kn: 'kn-IN', mr: 'mr-IN', te: 'te-IN' }[lang];
  try {
    return new Date(iso).toLocaleDateString(locale, { day: 'numeric', month: 'short' });
  } catch {
    return new Date(iso).toDateString();
  }
}

export function formatTime(iso: string, lang: Lang): string {
  const locale = { hi: 'hi-IN', en: 'en-IN', kn: 'kn-IN', mr: 'mr-IN', te: 'te-IN' }[lang];
  try {
    return new Date(iso).toLocaleTimeString(locale, { hour: 'numeric', minute: '2-digit' });
  } catch {
    return new Date(iso).toTimeString().slice(0, 5);
  }
}
