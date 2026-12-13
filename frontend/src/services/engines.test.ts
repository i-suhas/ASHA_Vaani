import { describe, expect, it } from 'vitest';
import raw from '../config/deployment.json';
import type { DeploymentConfig } from '../types';
import { detectIntent, extract, matchNames, mergeFields, missingMandatory, parseChoice, parseConfirmation, validateEvidence } from './extractionEngine';
import { findNumbers } from './numberNormaliser';
import { evaluateRisk, riskInputFromFields } from './riskEngine';
import { tokenize } from './textUtils';
import { validateConfig } from './configValidator';
import { expandTokens } from './extractionEngine';

const cfg = raw as unknown as DeploymentConfig;
const roster = cfg.beneficiaries.filter((b) => b.district_id === 'lucknow');
const ctx = { cfg, lang: 'hi' as const, roster, mode: 'visit' as const };
const nums = (s: string) => findNumbers(expandTokens(tokenize(s)), cfg).map((n) => n.value);
const get = (r: ReturnType<typeof extract>, f: string) => r.fields.filter((x) => x.field === f);

describe('number normaliser', () => {
  it('handles Hindi, English and spoken-BP styles', () => {
    expect(nums('saat mahine')).toEqual([7]);
    expect(nums('one fifty by hundred')).toEqual([150, 100]);
    expect(nums('ek sau pachaas by sau')).toEqual([150, 100]);
    expect(nums('dedh sau bai nabbe')).toEqual([150, 90]);
    expect(nums('BP 150/100')).toEqual([150, 100]);
    expect(nums('one hundred and forty over ninety')).toEqual([140, 90]);
    expect(nums('chaar point paanch kilo')).toEqual([4.5]);
    expect(nums('noora aivattu by nooru')).toEqual([150, 100]);
    expect(nums('nuta yabhai by vanda')).toEqual([150, 100]);
    expect(nums('सात महीने बीपी १५० बाय १००')).toEqual([7, 150, 100]);
  });
  it('ignores ambiguous words outside numeric context', () => {
    expect(nums('pati ke saath aayi')).toEqual([]);
    expect(nums('do baar ulti hui')).toEqual([]);
    expect(nums('ek sau saath by sau')).toEqual([160, 100]);
  });
});

describe('extraction — headline example', () => {
  const t = 'Lakshmi, saat mahine ki pregnant, BP 150 by 100, pair mein sujan, iron ki goli li';
  const r = extract(t, ctx);
  it('extracts every field with verbatim evidence', () => {
    expect(get(r, 'gestational_month')[0].value).toBe(7);
    expect(get(r, 'bp')[0].value).toEqual({ systolic: 150, diastolic: 100 });
    expect(get(r, 'bp')[0].evidence_span).toBe('BP 150 by 100');
    expect(get(r, 'symptom').map((f) => f.value)).toEqual(['swelling_feet']);
    expect(get(r, 'medicine').map((f) => f.value)).toEqual(['iron_folic_acid']);
    for (const f of r.fields) expect(t.includes(f.evidence_span)).toBe(true);
  });
  it('resolves the duplicate Lakshmi from pregnancy context', () => {
    expect(r.name.status).toBe('resolved');
    expect(r.name.resolvedBy).toBe('context');
    expect(get(r, 'name')[0].value).toBe('BEN-UP-0001');
    expect(r.masked).toContain('[BEN-UP-0001]');
    expect(r.masked).not.toMatch(/lakshmi/i);
  });
  it('is amber by deterministic rules', () => {
    const risk = evaluateRisk(riskInputFromFields('ANC', r.fields), cfg);
    expect(risk.level).toBe('amber');
    expect(risk.matched.map((m) => m.rule_id)).toContain('ANC-A1');
  });
});

describe('extraction — safety behaviours', () => {
  it('longest phrase wins: khoon ki kami is anaemia, not bleeding', () => {
    const r = extract('Sunita, BP 132 by 84, chakkar aa rahe hain, khoon ki kami', ctx);
    expect(get(r, 'symptom').map((f) => f.value).sort()).toEqual(['anemia', 'dizziness']);
    expect(missingMandatory(r.fields, 'ANC', cfg)).toEqual(['gestational_month']);
  });
  it('red: raised BP with severe headache and blurred vision', () => {
    const r = extract('Sunita, aath mahine, BP 165 by 112, tez sar dard aur aankhon ke aage dhundhla dikh raha hai', ctx);
    const risk = evaluateRisk(riskInputFromFields('ANC', r.fields), cfg);
    expect(risk.level).toBe('red');
    expect(get(r, 'symptom').map((f) => f.value).sort()).toEqual(['blurred_vision', 'severe_headache']);
  });
  it('low-confidence danger word triggers a yes/no check', () => {
    const r = extract('Lakshmi Devi saat mahine, BP 138 by 88, thoda bleedin hua kal raat', ctx);
    expect(r.dangerChecks.map((d) => d.lexId)).toEqual(['bleeding']);
    expect(get(r, 'name')[0].value).toBe('BEN-UP-0001');
    expect(r.name.resolvedBy).toBe('name');
  });
  it('negation: "khoon nahi aaya" is recorded as denied, not as bleeding', () => {
    const r = extract('Pooja, chaar mahine, BP 110 by 70, khoon nahi aaya', ctx);
    const b = get(r, 'symptom').find((f) => f.value === 'bleeding');
    expect(b?.negated).toBe(true);
    expect(evaluateRisk(riskInputFromFields('ANC', r.fields), cfg).level).toBe('green');
  });
  it('rejects implausible BP', () => {
    const r = extract('Pooja, chaar mahine, BP 300 by 20', ctx);
    expect(get(r, 'bp')).toHaveLength(0);
    expect(r.rejected[0].reason).toBe('implausible');
  });
  it('treats <3 words as noise', () => {
    expect(extract('haan haan', ctx).noise).toBe(true);
    expect(extract('umm theek', ctx).noise).toBe(true);
  });
  it('fuzzy name in 0.60–0.89 asks for clarification', () => {
    const r = extract('Sunaina, saat mahine, BP 120 by 80', ctx);
    expect(r.name.status).toBe('clarify');
    expect(r.name.candidates[0].ben.name).toBe('Sunita Verma');
  });
  it('immunisation visit for Lakshmi Bai with weight', () => {
    const r = extract('Lakshmi Bai ke bachche ka wajan 4 point 5 kilo, pentavalent aur polio ka teeka laga', ctx);
    expect(get(r, 'name')[0].value).toBe('BEN-UP-0002');
    expect(get(r, 'weight_kg')[0].value).toBe(4.5);
    expect(get(r, 'vaccine').map((v) => v.value)).toContain('pentavalent');
  });
  it('NCD emergency', () => {
    const r = extract('Kamla Devi, BP 186 by 114, seene mein dard aur saans phool rahi hai', ctx);
    expect(evaluateRisk(riskInputFromFields('NCD', r.fields), cfg).level).toBe('red');
  });
  it('evidence gate rejects fabricated spans', () => {
    const t = 'Lakshmi BP 150 by 100';
    expect(validateEvidence(t, { field: 'bp', value: { systolic: 150, diastolic: 100 }, evidence_span: 'BP 150/100', confidence: 0.9, source: 'llm' }, cfg).ok).toBe(false);
    expect(validateEvidence(t, { field: 'bp', value: { systolic: 160, diastolic: 100 }, evidence_span: 'BP 150 by 100', confidence: 0.9, source: 'llm' }, cfg).ok).toBe(false);
    expect(validateEvidence(t, { field: 'bp', value: { systolic: 150, diastolic: 100 }, evidence_span: 'BP 150 by 100', confidence: 0.9, source: 'llm' }, cfg).ok).toBe(true);
  });
});

describe('regional lexicons', () => {
  it('Kannada', () => {
    const r = extract('Lakshmi, elu tingala garbhini, BP 150 by 100, kaalu ootha, iron maatre', { ...ctx, lang: 'kn', roster: cfg.beneficiaries.filter((b) => b.district_id === 'mysuru') });
    expect(get(r, 'gestational_month')[0].value).toBe(7);
    expect(get(r, 'symptom')[0].value).toBe('swelling_feet');
    expect(get(r, 'name')[0].value).toBe('BEN-KA-0001');
  });
  it('Telugu', () => {
    const r = extract('Swapna, enimidi nelalu, BP 170 by 112, chala tala noppi, kallu masakabaradam', { ...ctx, lang: 'te', roster: cfg.beneficiaries.filter((b) => b.district_id === 'hyderabad') });
    expect(get(r, 'gestational_month')[0].value).toBe(8);
    expect(evaluateRisk(riskInputFromFields('ANC', r.fields), cfg).level).toBe('red');
  });
  it('Marathi', () => {
    const r = extract('Lakshmi, saat mahine garbhavati, BP 150 by 100, payala sooj, lohachi goli', { ...ctx, lang: 'mr', roster: cfg.beneficiaries.filter((b) => b.district_id === 'nagpur') });
    expect(get(r, 'symptom')[0].value).toBe('swelling_feet');
    expect(get(r, 'medicine')[0].value).toBe('iron_folic_acid');
  });
  it('English spoken numbers', () => {
    const r = extract('Lakshmi, seven months pregnant, BP one fifty by hundred, foot swelling, took iron tablets', { ...ctx, lang: 'en' });
    expect(get(r, 'bp')[0].value).toEqual({ systolic: 150, diastolic: 100 });
    expect(get(r, 'gestational_month')[0].value).toBe(7);
  });
});

describe('closed grammar + intents', () => {
  it('confirmations', () => {
    expect(parseConfirmation('Haan', cfg).kind).toBe('yes');
    expect(parseConfirmation('Avunu', cfg).kind).toBe('yes');
    expect(parseConfirmation('hoy', cfg).kind).toBe('yes');
    expect(parseConfirmation('haan ji sahi hai', cfg).kind).toBe('yes');
    expect(parseConfirmation('No, 140 by 90', cfg)).toEqual({ kind: 'no', rest: '140 by 90' });
    expect(parseConfirmation('nahi nahi', cfg)).toEqual({ kind: 'no', rest: '' });
  });
  it('correction replaces only BP', () => {
    const r = extract('Lakshmi, saat mahine ki pregnant, BP 150 by 100, pair mein sujan', ctx);
    const c = extract('140 by 90', { ...ctx, mode: 'correction' });
    const merged = mergeFields(r.fields, c.fields);
    expect(merged.changed).toEqual(['bp']);
    expect(merged.fields.find((f) => f.field === 'bp')!.value).toEqual({ systolic: 140, diastolic: 90 });
    expect(merged.fields.find((f) => f.field === 'gestational_month')!.value).toBe(7);
  });
  it('intents', () => {
    expect(detectIntent('Find Lakshmi', cfg)).toEqual({ kind: 'find', query: 'Lakshmi' });
    expect(detectIntent('Who needs review?', cfg).kind).toBe('review');
    expect(detectIntent('What is due tomorrow?', cfg).kind).toBe('due');
    expect(detectIntent('kal kya due hai', cfg).kind).toBe('due');
    expect(detectIntent('Record new visit', cfg).kind).toBe('new_visit');
    expect(detectIntent('Lakshmi Devi saat mahine, BP 138 by 88, thoda bleedin hua kal raat', cfg).kind).toBe('visit');
  });
  it('find returns both Lakshmis', () => {
    const c = matchNames(expandTokens(tokenize('Lakshmi')), roster, cfg, new Set());
    expect(c.filter((x) => x.score > 0.87).map((x) => x.ben.ben_id).sort()).toEqual(['BEN-UP-0001', 'BEN-UP-0002']);
  });
  it('disambiguation choices', () => {
    const opts = [{ keywords: ['Ramnagar', 'pregnancy', '4821', 'Lakshmi Devi'] }, { keywords: ['Devanhalli', 'immunisation', '9104', 'Lakshmi Bai'] }];
    expect(parseChoice('Ramnagar wali', opts, cfg)).toBe(0);
    expect(parseChoice('9104', opts, cfg)).toBe(1);
    expect(parseChoice('doosri', opts, cfg)).toBe(1);
    expect(parseChoice('immunisation', opts, cfg)).toBe(1);
    expect(parseChoice('pehli', opts, cfg)).toBe(0);
  });
});

describe('config', () => {
  it('shipped config is valid', () => {
    expect(validateConfig(cfg)).toEqual([]);
  });
  it('catches amber ≥ red', () => {
    const bad = JSON.parse(JSON.stringify(cfg));
    bad.thresholds.anc_amber_bp.systolic = 170;
    expect(validateConfig(bad).length).toBeGreaterThan(0);
  });
  it('threshold edit changes outcome (140 → 155)', () => {
    const edited = JSON.parse(JSON.stringify(cfg));
    edited.thresholds.anc_amber_bp.systolic = 155;
    edited.thresholds.anc_amber_bp.diastolic = 105;
    const input = { program: 'ANC' as const, bp: { systolic: 150, diastolic: 100 }, symptoms: [] };
    expect(evaluateRisk(input, cfg).level).toBe('amber');
    expect(evaluateRisk(input, edited).level).toBe('green');
  });
});

describe('ranking', () => {
  it('exact single word beats fuzzy two-word phrase', () => {
    const r = extract('Sunita ko chakar aate hain aur pairo me sujan hai, saat mahine, BP 128 by 82', ctx);
    expect(r.clarifications).toHaveLength(0);
    expect(get(r, 'symptom').map((f) => f.value).sort()).toEqual(['dizziness', 'swelling_feet']);
  });
});
