import { describe, expect, it } from 'vitest';
import { LANGUAGES, POPULAR, REGIONS, canonicalLocale, describeLocale, formatDate, recommend, scriptMismatch, uiLangFor, validLocale } from './languages';

describe('India language catalogue', () => {
  it('has 23 languages and all 28 states + 8 UTs', () => {
    expect(LANGUAGES).toHaveLength(23);
    expect(REGIONS.filter((r) => r.type === 'state')).toHaveLength(28);
    expect(REGIONS.filter((r) => r.type === 'ut')).toHaveLength(8);
    expect(POPULAR[0]).toBe('hi');
  });
});

describe('recommend()', () => {
  it('Karnataka GPS → Kannada first, with reason and several regional options', () => {
    const r = recommend({ place: { state: 'Karnataka', district: 'Mysuru', village: 'Hosahalli', source: 'gps' }, browser: ['en-US'] });
    expect(r.recommended.locale).toBe('kn-IN');
    expect(r.recommended.reason).toMatch(/Mysuru district, Karnataka/);
    expect(r.recommended.reason).toMatch(/GPS/);
    expect(r.options.filter((o) => o.source === 'location').length).toBeGreaterThan(3);
  });
  it('order: explicit > location > village > browser > popular > English', () => {
    const r = recommend({ explicit: 'ta-IN', place: { state: 'Karnataka', district: null, village: null, source: 'search' }, villageState: 'Odisha', browser: ['gu-IN'] });
    const src = r.options.map((o) => o.source);
    expect(src[0]).toBe('explicit');
    expect(src.indexOf('location')).toBeLessThan(src.indexOf('village'));
    expect(src.indexOf('village')).toBeLessThan(src.indexOf('browser'));
    expect(src.indexOf('browser')).toBeLessThan(src.indexOf('popular'));
    expect(r.options.some((o) => o.code === 'en')).toBe(true);
  });
  it('district overrides and ISO codes', () => {
    expect(recommend({ place: { state: 'West Bengal', district: 'Darjeeling', village: null, source: 'gps' } }).recommended.code).toBe('ne');
    expect(recommend({ place: { state: null, state_iso: 'IN-TN', district: null, village: null, source: 'gps' } }).recommended.code).toBe('ta');
  });
  it('falls back to browser then popular then English', () => {
    expect(recommend({ browser: ['mr-IN'] }).recommended.locale).toBe('mr-IN');
    expect(recommend({}).recommended.code).toBe('hi');
  });
  it('custom locales are validated', () => {
    expect(validLocale('kn-IN')).toBe(true);
    expect(validLocale('sat-Olck-IN')).toBe(true);
    expect(validLocale('no such thing!')).toBe(false);
    expect(canonicalLocale('kn_in')).toBe('kn-IN');
    expect(recommend({ explicit: 'fr-CA' }).recommended.locale).toBe('fr-CA');
  });
});

describe('screen translations are honest', () => {
  it('Kannada has screens, Tamil falls back to English', () => {
    expect(uiLangFor('kn-IN')).toBe('kn');
    expect(uiLangFor('ta-IN')).toBe('en');
    expect(uiLangFor('xx-YY')).toBe('en');
    expect(describeLocale('kn-IN')).toMatch(/Kannada/);
  });
});

describe('dictation script check', () => {
  it('warns when Kannada is chosen but Devanagari (Hindi) is produced', () => {
    expect(scriptMismatch('रक्तचाप एक सौ चालीस', 'kn-IN')).toEqual({ expected: 'Kannada', found: 'Devanagari (Hindi/Marathi)' });
  });
  it('accepts Kannada, numbers and English words', () => {
    expect(scriptMismatch('ಬಿಪಿ 140/90, ತಲೆನೋವು', 'kn-IN')).toBeNull();
    expect(scriptMismatch('BP 140/90 IFA given', 'kn-IN')).toBeNull();
    expect(scriptMismatch('रक्तचाप', 'hi-IN')).toBeNull();
  });
});

describe('dates follow the locale', () => {
  it('formats with the selected locale', () => {
    const d = new Date('2026-12-10T10:00:00Z');
    expect(formatDate(d, 'en-IN')).toMatch(/2026/);
    expect(formatDate(d, 'not-a-locale-!!')).toMatch(/2026/);
  });
});
