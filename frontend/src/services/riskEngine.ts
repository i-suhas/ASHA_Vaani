/**
 * Deterministic clinical risk engine. Pure function of (visit facts, deployment.json).
 * No LLM, no network, no randomness: the same inputs always produce the same level,
 * and every result lists the rule ids that fired so ANMs can audit the decision.
 */
import type { Condition, DeploymentConfig, ExtractedField, ProgramId, RiskLevel, RiskMatch, RiskResult } from '../types';

export interface RiskInput {
  program: ProgramId;
  bp?: { systolic: number; diastolic: number };
  symptoms: string[]; // positive (non-negated) lexicon ids
  gestational_month?: number;
}

export function riskInputFromFields(program: ProgramId, fields: ExtractedField[]): RiskInput {
  const pos = fields.filter((f) => !f.negated);
  return {
    program,
    bp: pos.find((f) => f.field === 'bp')?.value,
    gestational_month: pos.find((f) => f.field === 'gestational_month')?.value,
    symptoms: pos.filter((f) => f.field === 'symptom').map((f) => f.value as string),
  };
}

/** "At least 140/90" means systolic ≥ 140 OR diastolic ≥ 90 (standard hypertension definition). */
export function bpAtLeast(bp: RiskInput['bp'], t: { systolic: number; diastolic: number }): boolean {
  if (!bp) return false;
  return bp.systolic >= t.systolic || bp.diastolic >= t.diastolic;
}

export function evaluateCondition(c: Condition, input: RiskInput, cfg: DeploymentConfig): boolean {
  if ('any' in c) return c.any.some((x) => evaluateCondition(x, input, cfg));
  if ('all' in c) return c.all.every((x) => evaluateCondition(x, input, cfg));
  if ('not' in c) return !evaluateCondition(c.not, input, cfg);
  if ('bp_at_least' in c) {
    const t = cfg.thresholds[c.bp_at_least];
    if (!t) throw new Error(`Unknown threshold "${c.bp_at_least}"`);
    return bpAtLeast(input.bp, t);
  }
  if ('symptom_any' in c) return c.symptom_any.some((s) => input.symptoms.includes(s));
  if ('gestational_month_at_least' in c) return (input.gestational_month ?? 0) >= c.gestational_month_at_least;
  throw new Error(`Unknown condition ${JSON.stringify(c)}`);
}

export function evaluateRisk(input: RiskInput, cfg: DeploymentConfig): RiskResult {
  const rules = cfg.risk_rules[input.program];
  const matched: RiskMatch[] = [];
  for (const level of ['red', 'amber'] as const) {
    for (const r of rules[level]) {
      if (evaluateCondition(r.when, input, cfg)) matched.push({ rule_id: r.id, level, reason: r.reason });
    }
  }
  const level: RiskLevel = matched.some((m) => m.level === 'red') ? 'red' : matched.length ? 'amber' : 'green';
  return {
    level,
    matched,
    action_key: rules.actions[level],
    escalation_hours: level === 'red' ? cfg.escalation.red_hours : level === 'amber' ? cfg.escalation.amber_hours : null,
    config_version: cfg.config_version,
  };
}
