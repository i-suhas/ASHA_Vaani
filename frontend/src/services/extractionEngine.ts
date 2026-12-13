/**
 * Grounded extraction engine (deterministic, temperature-0 behaviour by construction).
 *
 * Pipeline:  tokenise (with offsets) → lexicon phrase match (fuzzy + phonetic, longest wins,
 * negation-aware) → number normaliser → vitals patterns (BP, gestational month, weight, Hb)
 * → roster name match → program inference → plausibility + evidence validation gate.
 *
 * Anti-hallucination rule: every field is { field, value, evidence_span, confidence } and the
 * evidence_span must be an exact substring of the transcript. Anything that fails the gate is
 * rejected, never "fixed up". An optional LLM hook can only ADD fields, and its output passes
 * through the same gate.
 */
import type {
  Beneficiary,
  DeploymentConfig,
  ExtractedField,
  FieldName,
  Lang,
  LexiconEntry,
  ProgramId,
} from '../types';
import { findNumbers, type NumberSpan } from './numberNormaliser';
import {
  type Token,
  jaroWinkler,
  matchConfidence,
  normalizeWord,
  phoneticKey,
  similarity,
  spanText,
  tokenize,
} from './textUtils';

// ───────────────────────────── types ─────────────────────────────

export type ExtractMode = 'visit' | 'slot' | 'correction';

export interface ExtractionContext {
  cfg: DeploymentConfig;
  lang: Lang;
  roster: Beneficiary[];
  mode: ExtractMode;
  slotField?: FieldName;
}

export interface NameCandidate {
  ben: Beneficiary;
  score: number;
  span: [number, number]; // token indices
  evidence: string; // verbatim text (filled in by extract / callers)
  fullName: boolean;
}

export interface Clarification {
  kind: 'lexicon';
  heard: string;
  evidence_span: string;
  options: { id: string; score: number }[];
}

export interface DangerCheck {
  lexId: string;
  heard: string;
  evidence_span: string;
  confidence: number;
}

export interface Rejection {
  field: FieldName;
  evidence_span: string;
  reason: 'implausible' | 'no_evidence' | 'low_confidence';
  detail: string;
}

export interface NameResolution {
  status: 'resolved' | 'ambiguous' | 'clarify' | 'missing';
  candidates: NameCandidate[];
  resolvedBy?: 'name' | 'village' | 'context';
}

export interface ExtractionResult {
  transcript: string;
  wordCount: number;
  fields: ExtractedField[];
  rejected: Rejection[];
  clarifications: Clarification[];
  dangerChecks: DangerCheck[];
  name: NameResolution;
  programHint: ProgramId | null;
  noise: boolean;
  masked: string;
}

// ───────────────────────────── lexicon index ─────────────────────────────

interface TermRef {
  entry: LexiconEntry;
  term: string;
  nTokens: number;
}

const termCache = new WeakMap<DeploymentConfig, Map<string, TermRef[]>>();

/** Active regional lexicon = English + the district language + Hindi (the common code-mix language). */
export function activeTerms(cfg: DeploymentConfig, lang: Lang): TermRef[] {
  let byLang = termCache.get(cfg);
  if (!byLang) {
    byLang = new Map();
    termCache.set(cfg, byLang);
  }
  const hit = byLang.get(lang);
  if (hit) return hit;
  const langs = Array.from(new Set<Lang>(['en', lang, 'hi']));
  const refs: TermRef[] = [];
  for (const entry of cfg.lexicon) {
    for (const l of langs) {
      for (const term of entry.terms[l] ?? []) {
        const norm = tokenize(term).map((t) => t.norm).join(' ');
        if (!norm) continue;
        refs.push({ entry, term: norm, nTokens: norm.split(' ').length });
      }
    }
  }
  byLang.set(lang, refs);
  return refs;
}

export function lexEntry(cfg: DeploymentConfig, id: string): LexiconEntry | undefined {
  return cfg.lexicon.find((e) => e.id === id);
}

// ───────────────────────────── helpers ─────────────────────────────

/** Split "150/100" style tokens into number, slash, number while keeping offsets. */
export function expandTokens(tokens: Token[]): Token[] {
  const out: Token[] = [];
  for (const t of tokens) {
    const m = t.norm.match(/^(\d+(?:\.\d+)?)\/(\d+(?:\.\d+)?)$/);
    if (m) {
      const slash = t.raw.indexOf('/');
      out.push({ raw: t.raw.slice(0, slash), norm: m[1], start: t.start, end: t.start + slash, index: 0 });
      out.push({ raw: '/', norm: '/', start: t.start + slash, end: t.start + slash + 1, index: 0 });
      out.push({ raw: t.raw.slice(slash + 1), norm: m[2], start: t.start + slash + 1, end: t.end, index: 0 });
    } else out.push({ ...t });
  }
  out.forEach((t, i) => (t.index = i));
  return out;
}

function phraseSet(list: string[]): Set<string> {
  return new Set(list.map((p) => tokenize(p).map((t) => t.norm).join(' ')));
}

function hasPhrase(tokens: Token[], phrases: Set<string>, maxLen = 4): { from: number; to: number } | null {
  for (let n = maxLen; n >= 1; n--) {
    for (let i = 0; i + n <= tokens.length; i++) {
      const p = tokens.slice(i, i + n).map((t) => t.norm).join(' ');
      if (phrases.has(p)) return { from: i, to: i + n - 1 };
    }
  }
  return null;
}

function nameSim(a: string, b: string): number {
  const pa = phoneticKey(a);
  const pb = phoneticKey(b);
  if (pa === pb) return 1;
  return 0.5 * jaroWinkler(pa, pb) + 0.5 * similarity(pa, pb);
}

// ───────────────────────────── lexicon matching ─────────────────────────────

interface LexMatch {
  entry: LexiconEntry;
  from: number;
  to: number;
  conf: number;
  alternatives: { id: string; score: number }[];
  negated: boolean;
}

function matchLexicon(tokens: Token[], ctx: ExtractionContext): LexMatch[] {
  const refs = activeTerms(ctx.cfg, ctx.lang);
  const maxN = Math.min(6, Math.max(...refs.map((r) => r.nTokens)));
  const candidates: LexMatch[] = [];
  for (let n = maxN; n >= 1; n--) {
    for (let i = 0; i + n <= tokens.length; i++) {
      const win = tokens.slice(i, i + n);
      if (win.some((t) => /^[\d/.]+$/.test(t.norm))) continue;
      const phrase = win.map((t) => t.norm).join(' ');
      const scores = new Map<string, { entry: LexiconEntry; conf: number }>();
      for (const r of refs) {
        if (r.nTokens !== n) continue;
        const c = matchConfidence(phrase, r.term);
        if (c <= 0) continue;
        const prev = scores.get(r.entry.id);
        if (!prev || c > prev.conf) scores.set(r.entry.id, { entry: r.entry, conf: c });
      }
      if (!scores.size) continue;
      const ranked = [...scores.values()].sort((a, b) => b.conf - a.conf);
      const best = ranked[0];
      const floor = best.entry.danger ? ctx.cfg.extraction.danger_confirm_min : ctx.cfg.extraction.clarify_min;
      if (best.conf < floor) continue;
      candidates.push({
        entry: best.entry,
        from: i,
        to: i + n - 1,
        conf: best.conf,
        alternatives: ranked.slice(0, 3).map((r) => ({ id: r.entry.id, score: r.conf })),
        negated: false,
      });
    }
  }
  // longer phrases win ("khoon ki kami" beats "khoon", "pair mein sujan" beats "sujan"),
  // but an exact short match beats a weak fuzzy long one ("chakar" beats "chakar aate"≈"chakkar aana")
  const priority = (c: LexMatch) => c.conf + 0.15 * (c.to - c.from);
  candidates.sort((a, b) => priority(b) - priority(a));
  const taken = new Set<number>();
  const chosen: LexMatch[] = [];
  for (const c of candidates) {
    let free = true;
    for (let k = c.from; k <= c.to; k++) if (taken.has(k)) free = false;
    if (!free) continue;
    for (let k = c.from; k <= c.to; k++) taken.add(k);
    chosen.push(c);
  }

  // negation: "khoon nahi aaya", "no bleeding", "koi bleeding nahi"
  const after = phraseSet(ctx.cfg.negators.after);
  const before = new Set(ctx.cfg.negators.before.map((w) => normalizeWord(w)));
  for (const c of chosen) {
    if (c.entry.category !== 'symptom') continue;
    const nextOne = tokens[c.to + 1]?.norm;
    const nextTwo = tokens.slice(c.to + 1, c.to + 3).map((t) => t.norm).join(' ');
    const nextThree = tokens.slice(c.to + 1, c.to + 4).map((t) => t.norm).join(' ');
    const prev1 = tokens[c.from - 1]?.norm;
    const prev2 = tokens[c.from - 2]?.norm;
    if ((nextOne && after.has(nextOne)) || after.has(nextTwo) || after.has(nextThree) ||
        (tokens[c.to + 2] && after.has(tokens[c.to + 2].norm) && !chosen.some((o) => o.from === c.to + 1))) {
      c.negated = true;
    } else if ((prev1 && before.has(prev1)) || (prev2 && before.has(prev2) && prev1 !== undefined && !/^\d/.test(prev1))) {
      c.negated = true;
    }
    if (c.negated) {
      // extend evidence to include the negator so the span quotes what was actually said
      for (let k = c.to + 1; k <= Math.min(tokens.length - 1, c.to + 3); k++) {
        if (after.has(tokens[k].norm)) {
          c.to = Math.max(c.to, k);
          break;
        }
      }
      for (let k = c.from - 1; k >= Math.max(0, c.from - 2); k--) {
        if (before.has(tokens[k].norm)) c.from = k;
      }
    }
  }
  return chosen;
}

// ───────────────────────────── name matching ─────────────────────────────

export function matchNames(
  tokens: Token[],
  roster: Beneficiary[],
  cfg: DeploymentConfig,
  claimed: Set<number>,
  fuzzyWindow = 3,
): NameCandidate[] {
  const stop = new Set(cfg.stopwords.map((w) => normalizeWord(w)));
  const unitWords = new Set(Object.values(cfg.units).flat().map((w) => normalizeWord(w)));
  const usable = tokens.filter(
    (t) => !claimed.has(t.index) && !stop.has(t.norm) && !unitWords.has(t.norm) && !/^[\d/.]+$/.test(t.norm) && t.norm.length >= 2,
  );
  const fuzzyAllowed = new Set(usable.slice(0, fuzzyWindow).map((t) => t.index));
  const results: NameCandidate[] = [];

  for (const ben of roster) {
    const fullForms = [ben.name, ...ben.aliases.filter((a) => a.trim().includes(' '))].map((f) =>
      tokenize(f).map((t) => t.norm).join(' '),
    );
    const firstForms = [ben.name.split(' ')[0], ...ben.aliases.filter((a) => !a.trim().includes(' '))].map((f) => normalizeWord(f));
    let best: NameCandidate | null = null;
    for (const t of usable) {
      // bigram → full name
      const next = tokens[t.index + 1];
      if (next && usable.includes(next)) {
        const bi = `${t.norm} ${next.norm}`;
        for (const f of fullForms) {
          const s = nameSim(bi, f);
          if (s >= 0.92 && (!best || s > best.score || (s === best.score && !best.fullName))) {
            best = { ben, score: s, span: [t.index, next.index], evidence: `${t.raw} ${next.raw}`, fullName: true };
          }
        }
      }
      for (const f of firstForms) {
        let s = nameSim(t.norm, f) * 0.97;
        if (s < 0.9 * 0.97 && !fuzzyAllowed.has(t.index)) continue;
        const lenRatio = Math.min(t.norm.length, f.length) / Math.max(t.norm.length, f.length);
        if (lenRatio < 0.6) s *= 0.85;
        if (!best || s > best.score) best = { ben, score: s, span: [t.index, t.index], evidence: t.raw, fullName: false };
      }
    }
    if (best && best.score >= 0.5) results.push(best);
  }
  return results.sort((a, b) => b.score - a.score);
}

function resolveName(
  cands: NameCandidate[],
  tokens: Token[],
  cfg: DeploymentConfig,
  programHint: ProgramId | null,
): NameResolution {
  if (!cands.length) return { status: 'missing', candidates: [] };
  const { auto_accept, clarify_min } = cfg.extraction;
  const top = cands[0].score;
  if (top < clarify_min) return { status: 'missing', candidates: [] };
  if (top < auto_accept * 0.97) {
    return { status: 'clarify', candidates: cands.filter((c) => c.score >= clarify_min).slice(0, 3) };
  }
  let group = cands.filter((c) => c.score >= auto_accept * 0.97);
  const full = group.filter((c) => c.fullName);
  if (full.length) group = full;
  if (group.length === 1) return { status: 'resolved', candidates: group, resolvedBy: 'name' };

  // village mentioned? ("Ramnagar wali Lakshmi")
  const byVillage = group.filter((c) =>
    tokens.some((t) => nameSim(t.norm, normalizeWord(c.ben.village.split(' ')[0])) >= 0.9),
  );
  if (byVillage.length === 1) return { status: 'resolved', candidates: byVillage, resolvedBy: 'village' };

  // programme context ("saat mahine ki pregnant" → the ANC Lakshmi)
  if (programHint) {
    const byProg = group.filter((c) => c.ben.program === programHint);
    if (byProg.length === 1) return { status: 'resolved', candidates: byProg, resolvedBy: 'context' };
  }
  return { status: 'ambiguous', candidates: group };
}

// ───────────────────────────── main extraction ─────────────────────────────

export function extract(transcript: string, ctx: ExtractionContext): ExtractionResult {
  const { cfg } = ctx;
  const tokens = expandTokens(tokenize(transcript));
  const wordCount = tokens.filter((t) => t.norm !== '/').length;
  const fields: ExtractedField[] = [];
  const rejected: Rejection[] = [];
  const clarifications: Clarification[] = [];
  const dangerChecks: DangerCheck[] = [];
  const claimed = new Set<number>();
  const ev = (a: number, b: number) => spanText(transcript, tokens, a, b);
  const { auto_accept, clarify_min, danger_confirm_min, danger_confirm_max } = cfg.extraction;

  // 1 — lexicon phrases
  const lex = matchLexicon(tokens, ctx);
  for (const m of lex) {
    for (let k = m.from; k <= m.to; k++) claimed.add(k);
    const evidence = ev(m.from, m.to);
    const field: FieldName = m.entry.category === 'status' ? 'status' : (m.entry.category as FieldName);
    if (m.entry.danger && !m.negated && m.conf >= danger_confirm_min && m.conf <= danger_confirm_max) {
      dangerChecks.push({ lexId: m.entry.id, heard: evidence, evidence_span: evidence, confidence: m.conf });
      continue;
    }
    if (m.conf >= auto_accept || (m.entry.danger && m.conf > danger_confirm_max)) {
      fields.push({ field, value: m.entry.id, evidence_span: evidence, confidence: m.conf, source: 'local', negated: m.negated || undefined });
    } else if (m.conf >= clarify_min) {
      clarifications.push({ kind: 'lexicon', heard: evidence, evidence_span: evidence, options: m.alternatives.filter((a) => a.score >= clarify_min * 0.8) });
    }
  }

  // 2 — numbers + vitals patterns
  const nums = findNumbers(tokens, cfg, claimed);
  const unit = (k: string) => new Set((cfg.units[k] ?? []).map((u) => normalizeWord(u)));
  const MONTH = unit('month');
  const WEEK = unit('week');
  const KG = unit('kg');
  const BPK = unit('bp');
  const HBK = unit('hb');
  const SEP = unit('bp_separators');
  const used = new Set<NumberSpan>();
  const nextNorm = (i: number) => tokens[i]?.norm;

  // BP: N sep N  — or  "bp N N"
  for (let i = 0; i < nums.length; i++) {
    const a = nums[i];
    const b = nums[i + 1];
    if (!b || used.has(a)) continue;
    const sepIdx = a.to + 1;
    const withSep = b.from === a.to + 2 && SEP.has(nextNorm(sepIdx) ?? '');
    let kwFrom = -1;
    for (let k = a.from - 1; k >= Math.max(0, a.from - 3); k--) {
      if (BPK.has(tokens[k].norm) || (tokens[k].norm === 'pressure' && tokens[k - 1]?.norm === 'blood')) {
        kwFrom = tokens[k].norm === 'pressure' && tokens[k - 1]?.norm === 'blood' ? k - 1 : k;
        break;
      }
    }
    const adjacentWithKw = kwFrom >= 0 && b.from === a.to + 1;
    const slotBp = ctx.slotField === 'bp' && (withSep || b.from === a.to + 1);
    if (!withSep && !adjacentWithKw && !slotBp) continue;
    used.add(a);
    used.add(b);
    const from = kwFrom >= 0 ? kwFrom : a.from;
    const evidence = ev(from, b.to);
    const s = a.value;
    const d = b.value;
    const r = cfg.extraction.bp;
    if (s < r.systolic_min || s > r.systolic_max || d < r.diastolic_min || d > r.diastolic_max || d >= s) {
      rejected.push({ field: 'bp', evidence_span: evidence, reason: 'implausible', detail: `${s}/${d}` });
      continue;
    }
    const conf = kwFrom >= 0 ? (withSep ? 0.98 : 0.93) : withSep ? 0.94 : 0.9;
    fields.push({ field: 'bp', value: { systolic: s, diastolic: d }, evidence_span: evidence, confidence: conf, source: ctx.mode === 'slot' ? 'slot' : 'local' });
  }

  for (const n of nums) {
    if (used.has(n)) continue;
    const u1 = nextNorm(n.to + 1);
    const u2 = nextNorm(n.to + 2);
    const prev = nextNorm(n.from - 1);
    // gestational month / weeks
    if ((u1 && MONTH.has(u1)) || (u1 && WEEK.has(u1))) {
      const weeks = WEEK.has(u1);
      const months = weeks ? Math.round(n.value / 4.345) : n.value;
      const evidence = ev(n.from, n.to + 1);
      used.add(n);
      const g = cfg.extraction.gestational_month;
      if (!Number.isInteger(n.value) || months < g.min || months > g.max) {
        rejected.push({ field: 'gestational_month', evidence_span: evidence, reason: 'implausible', detail: String(n.value) });
        continue;
      }
      fields.push({ field: 'gestational_month', value: months, evidence_span: evidence, confidence: weeks ? 0.9 : 0.96, source: ctx.mode === 'slot' ? 'slot' : 'local' });
      continue;
    }
    // weight: "4.5 kilo", "wajan 4 point 5 kilo"
    if ((u1 && KG.has(u1)) || (u2 && KG.has(u2) && u1 === 'ka')) {
      const end = u1 && KG.has(u1) ? n.to + 1 : n.to + 2;
      const evidence = ev(n.from, end);
      used.add(n);
      const w = cfg.extraction.weight_kg;
      if (n.value < w.min || n.value > w.max) {
        rejected.push({ field: 'weight_kg', evidence_span: evidence, reason: 'implausible', detail: String(n.value) });
        continue;
      }
      fields.push({ field: 'weight_kg', value: n.value, evidence_span: evidence, confidence: 0.95, source: 'local' });
      continue;
    }
    // haemoglobin: "hb 9.5"
    if (prev && HBK.has(prev)) {
      const evidence = ev(n.from - 1, n.to);
      used.add(n);
      const h = cfg.extraction.hb;
      if (n.value < h.min || n.value > h.max) {
        rejected.push({ field: 'hb', evidence_span: evidence, reason: 'implausible', detail: String(n.value) });
        continue;
      }
      fields.push({ field: 'hb', value: n.value, evidence_span: evidence, confidence: 0.95, source: 'local' });
      continue;
    }
    // slot answers: bare "saat" when we asked for months
    if (ctx.slotField === 'gestational_month' && Number.isInteger(n.value)) {
      const g = cfg.extraction.gestational_month;
      used.add(n);
      const evidence = ev(n.from, n.to);
      if (n.value < g.min || n.value > g.max) {
        rejected.push({ field: 'gestational_month', evidence_span: evidence, reason: 'implausible', detail: String(n.value) });
        continue;
      }
      fields.push({ field: 'gestational_month', value: n.value, evidence_span: evidence, confidence: 0.92, source: 'slot' });
    }
  }
  const numberTokens = new Set<number>();
  for (const n of nums) for (let k = n.from; k <= n.to; k++) numberTokens.add(k);
  for (const n of nums) if (used.has(n)) for (let k = n.from; k <= n.to; k++) claimed.add(k);
  // unit words are never names; a separator ("by", "bai") is claimed only when it sits between numbers,
  // so "Lakshmi Bai" still matches as a full name.
  tokens.forEach((t) => {
    if (MONTH.has(t.norm) || WEEK.has(t.norm) || KG.has(t.norm) || BPK.has(t.norm)) claimed.add(t.index);
    else if (SEP.has(t.norm) && (numberTokens.has(t.index - 1) || numberTokens.has(t.index + 1))) claimed.add(t.index);
  });

  // 3 — programme hint from context
  const lexIds = new Set(fields.filter((f) => !f.negated).map((f) => f.value as string));
  let programHint: ProgramId | null = null;
  if (fields.some((f) => f.field === 'gestational_month') || lexIds.has('pregnant') || lexIds.has('td_vaccine')) programHint = 'ANC';
  else if (lexIds.has('baby') || ['pentavalent', 'opv', 'mr_vaccine'].some((v) => lexIds.has(v)) || fields.some((f) => f.field === 'weight_kg' && f.value < 15)) programHint = 'PNC_IMM';

  // 4 — roster name match
  const allowFuzzy = ctx.mode !== 'correction';
  const cands = matchNames(tokens, ctx.roster, cfg, claimed, allowFuzzy ? 3 : 0);
  for (const c of cands) c.evidence = ev(c.span[0], c.span[1]);
  const name = resolveName(cands, tokens, cfg, programHint);
  let masked = transcript;
  if (name.status === 'resolved') {
    const c = name.candidates[0];
    const [a, b] = c.span;
    const evidence = c.evidence;
    fields.unshift({ field: 'name', value: c.ben.ben_id, evidence_span: evidence, confidence: Math.min(0.99, c.score), source: ctx.mode === 'slot' ? 'slot' : 'local', display: c.ben.name });
    masked = transcript.slice(0, tokens[a].start) + `[${c.ben.ben_id}]` + transcript.slice(tokens[b].end);
  } else if (name.candidates.length) {
    // mask every candidate span so PII never reaches logs or an external model
    const spans = name.candidates.map((c) => c.span).sort((x, y) => y[0] - x[0]);
    const seen = new Set<string>();
    for (const [a, b] of spans) {
      const key = `${a}:${b}`;
      if (seen.has(key)) continue;
      seen.add(key);
      masked = masked.slice(0, tokens[a].start) + '[BEN_?]' + masked.slice(tokens[b].end);
    }
  }

  // 5 — validation gate
  const gated: ExtractedField[] = [];
  for (const f of fields) {
    const v = validateEvidence(transcript, f, cfg);
    if (v.ok) gated.push(f);
    else rejected.push({ field: f.field, evidence_span: f.evidence_span, reason: 'no_evidence', detail: v.reason });
  }

  const hasContent = gated.length > 0 || dangerChecks.length > 0 || clarifications.length > 0 || name.candidates.length > 0;
  const noise = ctx.mode === 'visit' ? wordCount < cfg.extraction.min_words || !hasContent : !hasContent && rejected.length === 0;

  return { transcript, wordCount, fields: gated, rejected, clarifications, dangerChecks, name, programHint, noise, masked };
}

/** The evidence gate: span must be quoted verbatim and must actually contain the value. */
export function validateEvidence(transcript: string, f: ExtractedField, cfg: DeploymentConfig): { ok: boolean; reason: string } {
  const span = (f.evidence_span ?? '').trim();
  if (!span) return { ok: false, reason: 'empty evidence_span' };
  if (!transcript.includes(span)) return { ok: false, reason: 'evidence_span is not a verbatim quote of the transcript' };
  if (typeof f.confidence !== 'number' || f.confidence < 0 || f.confidence > 1) return { ok: false, reason: 'confidence out of range' };
  const numbersIn = () => findNumbers(expandTokens(tokenize(span)), cfg).map((n) => n.value);
  switch (f.field) {
    case 'bp': {
      const nums = numbersIn();
      if (!f.value || !nums.includes(f.value.systolic) || !nums.includes(f.value.diastolic)) return { ok: false, reason: 'BP digits not present in evidence' };
      const r = cfg.extraction.bp;
      if (f.value.systolic < r.systolic_min || f.value.systolic > r.systolic_max || f.value.diastolic < r.diastolic_min || f.value.diastolic > r.diastolic_max)
        return { ok: false, reason: 'BP outside plausible range' };
      return { ok: true, reason: '' };
    }
    case 'gestational_month': {
      const nums = numbersIn();
      const g = cfg.extraction.gestational_month;
      if (!nums.length) return { ok: false, reason: 'no number in evidence' };
      if (f.value < g.min || f.value > g.max) return { ok: false, reason: 'month outside 1–9' };
      return { ok: true, reason: '' };
    }
    case 'weight_kg':
    case 'hb': {
      const nums = numbersIn();
      if (!nums.includes(f.value)) return { ok: false, reason: 'value not present in evidence' };
      return { ok: true, reason: '' };
    }
    case 'symptom':
    case 'medicine':
    case 'vaccine':
    case 'status':
      if (!lexEntry(cfg, f.value)) return { ok: false, reason: `unknown lexicon id ${f.value}` };
      return { ok: true, reason: '' };
    case 'name':
      return { ok: true, reason: '' };
    default:
      return { ok: false, reason: 'unknown field' };
  }
}

// ───────────────────────────── intents & closed grammar ─────────────────────────────

export type Intent =
  | { kind: 'visit' }
  | { kind: 'new_visit' }
  | { kind: 'find'; query: string }
  | { kind: 'review' }
  | { kind: 'due' };

export function detectIntent(text: string, cfg: DeploymentConfig): Intent {
  const tokens = expandTokens(tokenize(text));
  const hasVitals = findNumbers(tokens, cfg).length > 0;
  if (hasVitals) return { kind: 'visit' };
  const n = tokens.length;
  if (n <= 6 && hasPhrase(tokens, phraseSet(cfg.intents.review))) return { kind: 'review' };
  if (n <= 8 && hasPhrase(tokens, phraseSet(cfg.intents.due))) return { kind: 'due' };
  if (n <= 5 && hasPhrase(tokens, phraseSet(cfg.intents.new_visit))) return { kind: 'new_visit' };
  const f = hasPhrase(tokens, phraseSet(cfg.intents.find), 3);
  if (f && n <= 6) {
    const rest = tokens.filter((_, i) => i < f.from || i > f.to).map((t) => t.raw).join(' ');
    return { kind: 'find', query: rest };
  }
  return { kind: 'visit' };
}

export type Confirmation = { kind: 'yes' } | { kind: 'no'; rest: string } | { kind: 'unknown' };

export function parseConfirmation(text: string, cfg: DeploymentConfig): Confirmation {
  const t = text.trim();
  if (t === '__yes__') return { kind: 'yes' };
  if (t === '__no__') return { kind: 'no', rest: '' };
  const tokens = tokenize(t);
  if (!tokens.length) return { kind: 'unknown' };
  const yes = phraseSet(cfg.grammar.yes);
  const no = phraseSet(cfg.grammar.no);
  const lead = (set: Set<string>) => {
    for (let n = Math.min(3, tokens.length); n >= 1; n--) {
      if (set.has(tokens.slice(0, n).map((x) => x.norm).join(' '))) return n;
    }
    return 0;
  };
  const y = lead(yes);
  const nn = lead(no);
  if (nn > 0 && nn >= y) {
    let k = nn;
    while (k < tokens.length && no.has(tokens[k].norm)) k++; // "nahi nahi, 140 by 90"
    const rest = k < tokens.length ? t.slice(tokens[k].start) : '';
    return { kind: 'no', rest: rest.replace(/^[\s,.;:!-]+/, '') };
  }
  if (y > 0) {
    const rest = tokens.slice(y).filter((x) => !yes.has(x.norm));
    if (!rest.length) return { kind: 'yes' };
    // "haan … 140 by 90" → treat trailing content as a correction
    if (findNumbers(rest, cfg).length) return { kind: 'no', rest: t.slice(rest[0].start) };
    return { kind: 'yes' };
  }
  // bare correction with no leading yes/no ("140 by 90")
  if (findNumbers(expandTokens(tokens), cfg).length) return { kind: 'no', rest: t };
  // trailing "nahi" / "no" anywhere in a short reply
  if (tokens.length <= 3 && tokens.some((x) => no.has(x.norm))) return { kind: 'no', rest: '' };
  if (tokens.length <= 3 && tokens.some((x) => yes.has(x.norm))) return { kind: 'yes' };
  return { kind: 'unknown' };
}

export interface ChoiceOption {
  keywords: string[];
}

/** Closed-grammar choice: "pehla", "second", "Ramnagar", "4821", "pregnancy"… Returns index, -1 for none, null if unclear. */
export function parseChoice(text: string, options: ChoiceOption[], cfg: DeploymentConfig): number | null {
  const t = text.trim();
  const opt = t.match(/^__opt:(\d+)__$/);
  if (opt) return parseInt(opt[1], 10);
  if (t === '__none__') return -1;
  const tokens = expandTokens(tokenize(t));
  if (!tokens.length) return null;
  if (hasPhrase(tokens, phraseSet(cfg.grammar.none))) return -1;
  // keyword match first (more specific than ordinals)
  let best = -1;
  let bestScore = 0;
  options.forEach((o, i) => {
    for (const kw of o.keywords) {
      const kn = tokenize(kw).map((x) => x.norm).join(' ');
      if (!kn) continue;
      const kTokens = kn.split(' ').length;
      for (let s = 0; s + kTokens <= tokens.length; s++) {
        const phrase = tokens.slice(s, s + kTokens).map((x) => x.norm).join(' ');
        const sc = /^\d+$/.test(kn) ? (phrase === kn ? 1 : 0) : nameSim(phrase, kn);
        if (sc > bestScore) {
          bestScore = sc;
          best = i;
        }
      }
    }
  });
  if (bestScore >= 0.88) return best;
  const ord: ('first' | 'second' | 'third')[] = ['first', 'second', 'third'];
  for (let i = 0; i < Math.min(3, options.length); i++) {
    if (hasPhrase(tokens, phraseSet(cfg.grammar[ord[i]]), 2)) return i;
  }
  const yes = parseConfirmation(t, cfg);
  if (options.length === 1 && yes.kind === 'yes') return 0;
  if (yes.kind === 'no' && !yes.rest) return -1;
  return null;
}

// ───────────────────────────── draft helpers ─────────────────────────────

export function fieldOf(fields: ExtractedField[], name: FieldName): ExtractedField | undefined {
  return fields.find((f) => f.field === name && !f.negated);
}

export function missingMandatory(fields: ExtractedField[], program: ProgramId | null, cfg: DeploymentConfig): FieldName[] {
  if (!program) return fieldOf(fields, 'name') ? [] : ['name'];
  return cfg.programs[program].mandatory_fields.filter((f) => !fieldOf(fields, f));
}

/** Merge a correction/slot answer into a draft: scalar fields are replaced, list fields are added or removed. */
export function mergeFields(draft: ExtractedField[], incoming: ExtractedField[]): { fields: ExtractedField[]; changed: FieldName[] } {
  let out = [...draft];
  const changed: FieldName[] = [];
  const scalar: FieldName[] = ['name', 'gestational_month', 'bp', 'weight_kg', 'hb'];
  for (const f of incoming) {
    if (scalar.includes(f.field)) {
      out = out.filter((x) => x.field !== f.field);
      out.push(f);
      changed.push(f.field);
    } else if (f.negated) {
      const before = out.length;
      out = out.filter((x) => !(x.field === f.field && x.value === f.value));
      if (out.length !== before) changed.push(f.field);
      out.push(f);
    } else if (!out.some((x) => x.field === f.field && x.value === f.value && !x.negated)) {
      out = out.filter((x) => !(x.field === f.field && x.value === f.value));
      out.push(f);
      changed.push(f.field);
    }
  }
  return { fields: out, changed };
}
