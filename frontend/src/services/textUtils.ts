/**
 * Text utilities shared by the extraction engine: tokenisation with character offsets
 * (so every extracted field can quote its exact evidence), an Indic-aware phonetic key
 * for romanised names/terms, and string similarity measures.
 */

export interface Token {
  raw: string; // exactly as it appears in the transcript
  norm: string; // lower-cased, punctuation-stripped, native digits → ASCII
  start: number;
  end: number;
  index: number;
}

const NATIVE_DIGITS: Record<string, string> = {};
// Devanagari, Kannada, Telugu, Gujarati, Bengali digit blocks
[0x0966, 0x0ce6, 0x0c66, 0x0ae6, 0x09e6].forEach((base) => {
  for (let i = 0; i < 10; i++) NATIVE_DIGITS[String.fromCharCode(base + i)] = String(i);
});

export function asciiDigits(s: string): string {
  return s.replace(/[०-९೦-೯౦-౯૦-૯০-৯]/g, (c) => NATIVE_DIGITS[c] ?? c);
}

export function normalizeWord(s: string): string {
  let w = asciiDigits(s.normalize('NFC').toLowerCase());
  w = w.replace(/[’'"“”‘`]/g, '');
  // "b.p." → "bp", but keep decimal points between digits ("4.5")
  w = w.replace(/(?<!\d)\.|\.(?!\d)/g, '');
  w = w.replace(/^[^\p{L}\p{M}\p{N}/]+|[^\p{L}\p{M}\p{N}/]+$/gu, '');
  return w;
}

/** Tokenise keeping offsets. "150/100" stays one raw token and is split later by the number pass. */
export function tokenize(text: string): Token[] {
  const tokens: Token[] = [];
  const re = /[\p{L}\p{M}\p{N}]+(?:[./][\p{L}\p{M}\p{N}]+)*\.?/gu;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text))) {
    let raw = m[0];
    let end = m.index + raw.length;
    // trailing sentence period is not part of the word (but keep "b.p.")
    if (raw.endsWith('.') && !/^(?:\p{L}\.){2,}$/u.test(raw)) {
      raw = raw.slice(0, -1);
      end -= 1;
    }
    const norm = normalizeWord(raw);
    if (!norm) continue;
    tokens.push({ raw, norm, start: m.index, end, index: tokens.length });
  }
  return tokens;
}

export function spanText(text: string, tokens: Token[], from: number, to: number): string {
  if (from > to || !tokens[from] || !tokens[to]) return '';
  return text.slice(tokens[from].start, tokens[to].end);
}

const LATIN = /^[a-z0-9\s/.]+$/;

/**
 * Phonetic key for romanised Indian words. Collapses common transliteration variants:
 * Lakshmi/Laxmi/Lakshmee → "laksmi", sujan/soojan → "sujan", khoon/khun → "kun".
 */
export function phoneticKey(input: string): string {
  let s = input.toLowerCase().trim();
  if (!LATIN.test(s)) return s.replace(/\s+/g, ' '); // native script: compare as-is
  s = s.replace(/x/g, 'ks');
  s = s.replace(/chh/g, 'c').replace(/ch/g, 'c');
  s = s.replace(/sh/g, 's').replace(/kh/g, 'k').replace(/gh/g, 'g').replace(/th/g, 't').replace(/dh/g, 'd');
  s = s.replace(/ph/g, 'f').replace(/bh/g, 'b').replace(/jh/g, 'j');
  s = s.replace(/w/g, 'v').replace(/z/g, 'j').replace(/q/g, 'k');
  s = s.replace(/ee/g, 'i').replace(/ii/g, 'i').replace(/oo/g, 'u').replace(/uu/g, 'u').replace(/aa/g, 'a');
  s = s.replace(/ou/g, 'au').replace(/y(?=[^aeiou]|$)/g, 'i');
  s = s.replace(/([b-df-hj-np-tv-z])h/g, '$1');
  s = s.replace(/([a-z])\1+/g, '$1');
  s = s.replace(/(\w{3,})a\b/g, '$1'); // drop trailing schwa: sunita/sunit, goli stays
  return s.replace(/\s+/g, ' ');
}

export function levenshtein(a: string, b: string): number {
  if (a === b) return 0;
  if (!a.length) return b.length;
  if (!b.length) return a.length;
  let prev = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    const cur = [i];
    for (let j = 1; j <= b.length; j++) {
      cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    }
    prev = cur;
  }
  return prev[b.length];
}

/** 1 = identical, 0 = nothing in common */
export function similarity(a: string, b: string): number {
  const max = Math.max(a.length, b.length);
  if (!max) return 1;
  return 1 - levenshtein(a, b) / max;
}

export function jaroWinkler(a: string, b: string): number {
  if (a === b) return 1;
  if (!a.length || !b.length) return 0;
  const range = Math.max(0, Math.floor(Math.max(a.length, b.length) / 2) - 1);
  const aM = new Array(a.length).fill(false);
  const bM = new Array(b.length).fill(false);
  let matches = 0;
  for (let i = 0; i < a.length; i++) {
    const lo = Math.max(0, i - range);
    const hi = Math.min(i + range + 1, b.length);
    for (let j = lo; j < hi; j++) {
      if (bM[j] || a[i] !== b[j]) continue;
      aM[i] = bM[j] = true;
      matches++;
      break;
    }
  }
  if (!matches) return 0;
  let t = 0;
  let k = 0;
  for (let i = 0; i < a.length; i++) {
    if (!aM[i]) continue;
    while (!bM[k]) k++;
    if (a[i] !== b[k]) t++;
    k++;
  }
  const jaro = (matches / a.length + matches / b.length + (matches - t / 2) / matches) / 3;
  let prefix = 0;
  while (prefix < 4 && a[prefix] === b[prefix]) prefix++;
  return jaro + prefix * 0.1 * (1 - jaro);
}

/** Confidence for a dictionary match, from the phonetic keys of the heard phrase and the term. */
export function matchConfidence(heard: string, term: string): number {
  const h = phoneticKey(heard);
  const t = phoneticKey(term);
  if (h === t) return 0.98;
  const minLen = Math.min(h.replace(/\s/g, '').length, t.replace(/\s/g, '').length);
  if (minLen <= 4) return 0; // short words must match exactly — avoids "suj" ≈ "sur"
  const edits = levenshtein(h, t);
  if (minLen <= 6 && edits > 1) return 0;
  const sim = 1 - edits / Math.max(h.length, t.length);
  if (sim < 0.6) return 0;
  return Math.round(0.98 * Math.pow(sim, 1.5) * 100) / 100;
}

export function uuid(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID();
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
  });
}

export async function sha256(text: string): Promise<string> {
  try {
    const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
    return Array.from(new Uint8Array(buf))
      .map((b) => b.toString(16).padStart(2, '0'))
      .join('');
  } catch {
    // non-secure context fallback (FNV-1a) — still deterministic, shorter
    let h = 0x811c9dc5;
    for (let i = 0; i < text.length; i++) {
      h ^= text.charCodeAt(i);
      h = Math.imul(h, 0x01000193);
    }
    return (h >>> 0).toString(16).padStart(8, '0');
  }
}

/** "1 5 0" for speech (read digit by digit) */
export function digitsForSpeech(n: number | string): string {
  return String(n).split('').join(' ');
}

export function lastDigits(id: string, n = 4): string {
  return id.replace(/\D/g, '').slice(-n);
}
