export type Lang = 'hi' | 'en' | 'kn' | 'mr' | 'te';
export type ProgramId = 'ANC' | 'PNC_IMM' | 'NCD';
export type RiskLevel = 'green' | 'amber' | 'red';
export type ProviderId = 'wispr-flow' | 'web-speech' | 'whisper-api';
export type FieldName =
  | 'name'
  | 'gestational_month'
  | 'bp'
  | 'symptom'
  | 'medicine'
  | 'vaccine'
  | 'weight_kg'
  | 'hb'
  | 'status';

export type FieldSource = 'local' | 'llm' | 'voice_correction' | 'tap_edit' | 'slot' | 'seed';

/** Every extracted field carries the exact words it came from. */
export interface ExtractedField {
  field: FieldName;
  value: any; // name → ben_id, bp → {systolic, diastolic}, symptom → lexicon id, numbers → number
  evidence_span: string;
  confidence: number;
  source: FieldSource;
  negated?: boolean;
  display?: string;
}

export interface LexiconEntry {
  id: string;
  category: 'symptom' | 'medicine' | 'vaccine' | 'status';
  danger: boolean;
  label: Record<Lang, string>;
  terms: Partial<Record<Lang, string[]>>;
}

export interface District {
  id: string;
  district: string;
  state: string;
  state_code: string;
  label: string;
  language: Lang;
  lat: number;
  lng: number;
  sub_centre: string;
  phc: string;
  asha_id: string;
  anm: { name: string; phone_masked: string };
}

export interface SeedVisit {
  days_ago: number;
  hour: number;
  program?: ProgramId;
  gestational_month?: number;
  bp?: string;
  weight_kg?: number;
  symptoms: string[];
  medicines: string[];
  vaccines?: string[];
  note?: string;
  anm?: { action: AnmActionKind; hours_after: number; note?: string };
}

export interface Beneficiary {
  ben_id: string;
  district_id: string;
  name: string;
  aliases: string[];
  age: number;
  program: ProgramId;
  village: string;
  rch_id: string;
  gestational_month_at_seed?: number;
  child?: { label: string; age_days: number };
  history?: SeedVisit[];
  next_due?: { type: string; due_in_days: number }[];
}

export type Condition =
  | { any: Condition[] }
  | { all: Condition[] }
  | { not: Condition }
  | { bp_at_least: string }
  | { symptom_any: string[] }
  | { gestational_month_at_least: number };

export interface RiskRule {
  id: string;
  when: Condition;
  reason: string;
}

export interface ProgramRules {
  red: RiskRule[];
  amber: RiskRule[];
  actions: Record<RiskLevel, string>;
}

export interface DeploymentConfig {
  schema_version: number;
  config_version: string;
  deployment: { name: string; programme: string; note: string };
  districts: District[];
  languages: Record<Lang, { label: string; short: string; bcp47: string }>;
  extraction: {
    auto_accept: number;
    clarify_min: number;
    danger_confirm_min: number;
    danger_confirm_max: number;
    min_words: number;
    silence_ms: number;
    bp: { systolic_min: number; systolic_max: number; diastolic_min: number; diastolic_max: number };
    gestational_month: { min: number; max: number };
    weight_kg: { min: number; max: number };
    hb: { min: number; max: number };
  };
  programs: Record<ProgramId, { mandatory_fields: FieldName[] }>;
  thresholds: Record<string, { systolic: number; diastolic: number }>;
  risk_rules: Record<ProgramId, ProgramRules>;
  escalation: { red_hours: number; amber_hours: number };
  schedule_types: Record<string, Record<Lang, string>>;
  lexicon: LexiconEntry[];
  number_words: Record<Lang, Record<string, number>>;
  ambiguous_number_words: string[];
  units: Record<string, string[]>;
  negators: { after: string[]; before: string[] };
  stopwords: string[];
  grammar: Record<'yes' | 'no' | 'first' | 'second' | 'third' | 'none', string[]>;
  intents: Record<'find' | 'review' | 'due' | 'new_visit', string[]>;
  beneficiaries: Beneficiary[];
}

export interface RiskMatch {
  rule_id: string;
  level: RiskLevel;
  reason: string;
}

export interface RiskResult {
  level: RiskLevel;
  matched: RiskMatch[];
  action_key: string;
  escalation_hours: number | null;
  config_version: string;
}

export interface Correction {
  field: FieldName;
  from: string;
  to: string;
  via: 'voice' | 'tap';
  at: string;
}

/** Immutable visit record. Never mutated after save; corrections create a new version. */
export interface Visit {
  visit_uuid: string;
  idempotency_key: string;
  version: number;
  supersedes?: string;
  ben_id: string;
  district_id: string;
  program: ProgramId;
  created_at: string;
  fields: ExtractedField[];
  transcript_masked: string;
  risk: RiskResult;
  corrections: Correction[];
  config_version: string;
  asha_id: string;
  content_hash: string;
  note?: string;
  seeded?: boolean;
  raw_audio_purged: boolean;
}

export type AnmActionKind = 'visit_today' | 'refer_phc' | 'note';

export interface AnmAction {
  id: string;
  visit_uuid: string;
  ben_id: string;
  action: AnmActionKind;
  note?: string;
  at: string;
}

export interface AshaNotification {
  id: string;
  ben_id: string;
  visit_uuid: string;
  action: AnmActionKind;
  note?: string;
  at: string;
  read: boolean;
}

export interface OutboxItem {
  idempotency_key: string;
  visit_uuid: string;
  queued_at: string;
  attempts: number;
}

export interface AuditEntry {
  id?: number;
  at: string;
  event: string;
  ben_id?: string;
  visit_uuid?: string;
  detail?: string;
}

export interface ConfigVersion {
  id?: number;
  config_version: string;
  applied_at: string;
  note: string;
  json: string;
}

export interface Settings {
  provider: ProviderId;
  autoSubmit: boolean;
  muted: boolean;
  llmProvider: 'none' | 'openai' | 'anthropic';
  llmApiKey: string;
  llmModel: string;
  whisperApiKey: string;
  whisperModel: string;
}
