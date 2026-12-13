/**
 * Number normaliser for code-mixed Indian speech.
 *
 *   "saat mahine"            → 7
 *   "one fifty by hundred"   → 150 / 100   (spoken-BP style: "one fifty" = 150)
 *   "ek sau pachaas"         → 150
 *   "dedh sau"               → 150
 *   "noora aivattu" (kn)     → 150
 *   "nuta yabhai" (te)       → 150
 *   "chaar point paanch"     → 4.5
 *   "७ महीने" / "150/100"     → 7 / 150, 100
 *
 * Works on tokens (with offsets) so every number keeps a link to the exact words it came from.
 */
import type { DeploymentConfig } from '../types';
import { type Token } from './textUtils';

export interface NumberSpan {
  value: number;
  from: number; // token index (inclusive)
  to: number; // token index (inclusive)
}

const ORDINALS: Record<string, number> = {
  pehla: 1, doosra: 2, teesra: 3, chautha: 4, paanchvan: 5, chhatha: 6, satvan: 7, saatvan: 7, saatva: 7,
  aathvan: 8, athvan: 8, nauvan: 9, first: 1, second: 2, third: 3, fourth: 4, fifth: 5, sixth: 6,
  seventh: 7, eighth: 8, ninth: 9,
};

let cacheKey: object | null = null;
let cacheMap: Map<string, number> = new Map();
let cacheUnits: Set<string> = new Set();
let cacheAmbiguous: Set<string> = new Set();
let cacheDecimal: Set<string> = new Set();

function maps(cfg: DeploymentConfig) {
  if (cacheKey !== cfg) {
    cacheMap = new Map();
    for (const table of Object.values(cfg.number_words)) {
      for (const [w, v] of Object.entries(table)) cacheMap.set(w.toLowerCase(), v);
    }
    cacheUnits = new Set(
      ['month', 'week', 'kg', 'bp', 'hb', 'bp_separators'].flatMap((k) => (cfg.units[k] ?? []).map((u) => u.toLowerCase().replace(/\./g, ''))),
    );
    cacheAmbiguous = new Set(cfg.ambiguous_number_words.map((w) => w.toLowerCase()));
    cacheDecimal = new Set((cfg.units.decimal ?? []).map((w) => w.toLowerCase()));
    cacheKey = cfg;
  }
  return { words: cacheMap, units: cacheUnits, ambiguous: cacheAmbiguous, decimal: cacheDecimal };
}

/** Value of a single token if it is unambiguously numeric (ignores context). */
export function tokenNumber(norm: string, cfg: DeploymentConfig): number | null {
  if (/^\d+(\.\d+)?$/.test(norm)) return parseFloat(norm);
  const ord = norm.match(/^(\d+)(st|nd|rd|th|va|vaan|van)$/);
  if (ord) return parseInt(ord[1], 10);
  if (ORDINALS[norm] !== undefined) return ORDINALS[norm];
  const v = maps(cfg).words.get(norm);
  return v === undefined ? null : v;
}

/**
 * Finds every number in the token stream. Tokens whose index is in `skip`
 * (already claimed by a lexicon phrase like "ek taraf kamzori") are left alone.
 */
export function findNumbers(tokens: Token[], cfg: DeploymentConfig, skip: Set<number> = new Set()): NumberSpan[] {
  const { words, units, ambiguous, decimal } = maps(cfg);
  const raw: (number | null)[] = tokens.map((t) => (skip.has(t.index) ? null : tokenNumber(t.norm, cfg)));

  // Ambiguous words ("do", "saath", "so", "ek"…) count as numbers only next to another number or a unit word.
  const isUnit = (i: number) => i >= 0 && i < tokens.length && units.has(tokens[i].norm);
  const isHardNumber = (i: number) =>
    i >= 0 && i < tokens.length && raw[i] !== null && !ambiguous.has(tokens[i].norm);
  const resolved = raw.map((v, i) => {
    if (v === null) return null;
    const norm = tokens[i].norm;
    if (!ambiguous.has(norm)) return v;
    const ctx = isHardNumber(i - 1) || isHardNumber(i + 1) || isUnit(i + 1) || isUnit(i - 1) ||
      (i + 1 < tokens.length && words.get(tokens[i + 1].norm) === 100);
    return ctx ? v : null;
  });

  const spans: NumberSpan[] = [];
  let cur: number | null = null;
  let from = -1;
  let to = -1;
  let pendingDecimal = false;

  const flush = () => {
    if (cur !== null) spans.push({ value: Math.round(cur * 100) / 100, from, to });
    cur = null;
    pendingDecimal = false;
  };

  for (let i = 0; i < tokens.length; i++) {
    const v = resolved[i];
    const norm = tokens[i].norm;

    if (v === null) {
      // bridges inside one number: "one hundred AND fifty", "chaar POINT paanch"
      const nextNum = i + 1 < tokens.length ? resolved[i + 1] : null;
      if (cur !== null && (norm === 'and' || norm === 'aur') && cur >= 100 && cur % 100 === 0 && nextNum !== null && nextNum < 100) {
        continue;
      }
      if (cur !== null && decimal.has(norm) && Number.isInteger(cur) && nextNum !== null && nextNum < 10) {
        pendingDecimal = true;
        continue;
      }
      flush();
      continue;
    }

    if (cur === null) {
      cur = v;
      from = to = i;
      continue;
    }

    if (pendingDecimal) {
      cur = parseFloat(`${cur}.${v}`);
      pendingDecimal = false;
      to = i;
      continue;
    }

    const isDigitToken = /^\d/.test(norm);
    const prevIsDigitToken = /^\d/.test(tokens[to].norm);

    if (v === 100 && !isDigitToken && (cur < 10 || cur === 1.5 || cur === 2.5)) {
      cur = cur * 100; // "ek sau", "dedh sau", "two hundred"
    } else if (cur >= 100 && cur % 100 === 0 && v < 100 && !(isDigitToken && prevIsDigitToken)) {
      cur += v; // "ek sau pachaas", "noora aivattu"
    } else if (cur >= 100 && cur % 10 === 0 && cur % 100 !== 0 && v < 10 && !isDigitToken) {
      cur += v; // "one forty five"
    } else if (cur >= 1 && cur < 10 && Number.isInteger(cur) && v >= 10 && v < 100 && v % 10 === 0 && !isDigitToken && !prevIsDigitToken) {
      cur = cur * 100 + v; // spoken BP: "one fifty" → 150, "one forty" → 140
    } else if (cur >= 20 && cur < 100 && cur % 10 === 0 && v < 10 && !isDigitToken && !prevIsDigitToken) {
      cur += v; // "twenty five"
    } else {
      flush();
      cur = v;
      from = i;
    }
    to = i;
  }
  flush();
  return spans;
}

/** Utility for display/tests: replaces number words with digits. */
export function normaliseNumbersInText(text: string, tokens: Token[], cfg: DeploymentConfig): string {
  const spans = findNumbers(tokens, cfg);
  let out = '';
  let last = 0;
  for (const s of spans) {
    out += text.slice(last, tokens[s.from].start) + String(s.value);
    last = tokens[s.to].end;
  }
  return out + text.slice(last);
}
