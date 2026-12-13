/**
 * Validates an edited deployment.json before it can be applied. The live editor runs this on
 * every keystroke; Apply stays disabled until there are zero errors.
 */
import type { Condition, DeploymentConfig, ProgramId } from '../types';

export interface ValidationIssue {
  path: string;
  message: string;
}

const PROGRAMS: ProgramId[] = ['ANC', 'PNC_IMM', 'NCD'];
const FIELDS = ['name', 'gestational_month', 'bp', 'weight_kg', 'hb'];

export function parseAndValidate(text: string): { cfg: DeploymentConfig | null; issues: ValidationIssue[] } {
  let raw: any;
  try {
    raw = JSON.parse(text);
  } catch (e: any) {
    return { cfg: null, issues: [{ path: '(json)', message: `Not valid JSON: ${e.message}` }] };
  }
  const issues = validateConfig(raw);
  return { cfg: issues.length ? null : (raw as DeploymentConfig), issues };
}

export function validateConfig(c: any): ValidationIssue[] {
  const out: ValidationIssue[] = [];
  const err = (path: string, message: string) => out.push({ path, message });
  const isNum = (v: any) => typeof v === 'number' && Number.isFinite(v);

  for (const key of ['config_version', 'districts', 'languages', 'extraction', 'programs', 'thresholds', 'risk_rules', 'escalation', 'lexicon', 'number_words', 'grammar', 'beneficiaries']) {
    if (c?.[key] === undefined) err(key, 'Required section is missing');
  }
  if (out.length) return out;
  if (typeof c.config_version !== 'string' || !c.config_version.trim()) err('config_version', 'Must be a non-empty string');

  // thresholds
  const t = c.thresholds;
  for (const [k, v] of Object.entries<any>(t)) {
    if (!isNum(v?.systolic) || v.systolic < 80 || v.systolic > 250) err(`thresholds.${k}.systolic`, 'Must be a number between 80 and 250');
    if (!isNum(v?.diastolic) || v.diastolic < 40 || v.diastolic > 150) err(`thresholds.${k}.diastolic`, 'Must be a number between 40 and 150');
  }
  for (const p of ['anc', 'ncd']) {
    const a = t[`${p}_amber_bp`];
    const r = t[`${p}_red_bp`];
    if (a && r && isNum(a.systolic) && isNum(r.systolic) && a.systolic >= r.systolic)
      err(`thresholds.${p}_amber_bp.systolic`, `Amber systolic (${a.systolic}) must be below red systolic (${r.systolic})`);
    if (a && r && isNum(a.diastolic) && isNum(r.diastolic) && a.diastolic >= r.diastolic)
      err(`thresholds.${p}_amber_bp.diastolic`, `Amber diastolic (${a.diastolic}) must be below red diastolic (${r.diastolic})`);
  }

  // extraction thresholds
  const x = c.extraction;
  if (!(isNum(x.clarify_min) && isNum(x.auto_accept) && x.clarify_min < x.auto_accept && x.auto_accept <= 1))
    err('extraction', 'Need 0 < clarify_min < auto_accept ≤ 1');
  if (!(isNum(x.danger_confirm_min) && isNum(x.danger_confirm_max) && x.danger_confirm_min < x.danger_confirm_max && x.danger_confirm_max <= 1))
    err('extraction', 'Need danger_confirm_min < danger_confirm_max ≤ 1');
  if (!isNum(x.silence_ms) || x.silence_ms < 500 || x.silence_ms > 10000) err('extraction.silence_ms', 'Must be 500–10000 ms');
  if (!isNum(x.min_words) || x.min_words < 1) err('extraction.min_words', 'Must be at least 1');
  if (x.bp && !(x.bp.systolic_min < x.bp.systolic_max && x.bp.diastolic_min < x.bp.diastolic_max)) err('extraction.bp', 'Ranges must be min < max');

  // escalation
  if (!isNum(c.escalation.red_hours) || c.escalation.red_hours <= 0) err('escalation.red_hours', 'Must be a positive number of hours');
  if (!isNum(c.escalation.amber_hours) || c.escalation.amber_hours <= 0) err('escalation.amber_hours', 'Must be a positive number of hours');
  if (isNum(c.escalation.red_hours) && isNum(c.escalation.amber_hours) && c.escalation.red_hours > c.escalation.amber_hours)
    err('escalation', 'Red escalation must be faster than amber');

  // lexicon
  const lexIds = new Set<string>();
  (c.lexicon as any[]).forEach((e, i) => {
    if (!e?.id) err(`lexicon[${i}]`, 'Entry needs an id');
    else if (lexIds.has(e.id)) err(`lexicon[${i}].id`, `Duplicate id "${e.id}"`);
    else lexIds.add(e.id);
    if (!['symptom', 'medicine', 'vaccine', 'status'].includes(e?.category)) err(`lexicon[${i}].category`, 'Must be symptom, medicine, vaccine or status');
    if (!e?.label?.en) err(`lexicon[${i}].label.en`, 'English label is required');
    const termCount = Object.values<any>(e?.terms ?? {}).reduce((n, arr) => n + (Array.isArray(arr) ? arr.length : 0), 0);
    if (!termCount) err(`lexicon[${i}].terms`, 'Needs at least one spoken term');
  });

  // programs + rules
  for (const p of PROGRAMS) {
    const prog = c.programs[p];
    if (!prog) {
      err(`programs.${p}`, 'Missing programme');
      continue;
    }
    (prog.mandatory_fields ?? []).forEach((f: string) => {
      if (!FIELDS.includes(f)) err(`programs.${p}.mandatory_fields`, `Unknown field "${f}"`);
    });
    const rules = c.risk_rules[p];
    if (!rules) {
      err(`risk_rules.${p}`, 'Missing rules');
      continue;
    }
    for (const level of ['red', 'amber']) {
      if (!Array.isArray(rules[level])) {
        err(`risk_rules.${p}.${level}`, 'Must be a list of rules');
        continue;
      }
      rules[level].forEach((r: any, i: number) => {
        if (!r?.id) err(`risk_rules.${p}.${level}[${i}]`, 'Rule needs an id');
        checkCondition(r?.when, `risk_rules.${p}.${level}[${i}].when`, t, lexIds, err);
      });
    }
    for (const lv of ['green', 'amber', 'red']) if (!rules.actions?.[lv]) err(`risk_rules.${p}.actions.${lv}`, 'Missing action message key');
  }

  // beneficiaries
  const benIds = new Set<string>();
  const districtIds = new Set((c.districts as any[]).map((d) => d.id));
  (c.beneficiaries as any[]).forEach((b, i) => {
    if (!b?.ben_id) err(`beneficiaries[${i}]`, 'Needs ben_id');
    else if (benIds.has(b.ben_id)) err(`beneficiaries[${i}].ben_id`, `Duplicate ${b.ben_id}`);
    else benIds.add(b.ben_id);
    if (!districtIds.has(b?.district_id)) err(`beneficiaries[${i}].district_id`, `Unknown district "${b?.district_id}"`);
    if (!PROGRAMS.includes(b?.program)) err(`beneficiaries[${i}].program`, 'Unknown programme');
  });
  return out;
}

function checkCondition(c: Condition | any, path: string, thresholds: any, lexIds: Set<string>, err: (p: string, m: string) => void) {
  if (!c || typeof c !== 'object') return err(path, 'Condition is missing');
  if ('any' in c || 'all' in c) {
    const list = c.any ?? c.all;
    if (!Array.isArray(list) || !list.length) return err(path, '"any"/"all" needs a non-empty list');
    list.forEach((x: any, i: number) => checkCondition(x, `${path}[${i}]`, thresholds, lexIds, err));
    return;
  }
  if ('not' in c) return checkCondition(c.not, `${path}.not`, thresholds, lexIds, err);
  if ('bp_at_least' in c) {
    if (!thresholds[c.bp_at_least]) err(path, `Unknown threshold "${c.bp_at_least}"`);
    return;
  }
  if ('symptom_any' in c) {
    (c.symptom_any as string[]).forEach((s) => {
      if (!lexIds.has(s)) err(path, `Unknown symptom id "${s}"`);
    });
    return;
  }
  if ('gestational_month_at_least' in c) return;
  err(path, `Unknown condition ${JSON.stringify(c).slice(0, 60)}`);
}
