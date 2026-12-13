import type { ReactNode } from 'react';
import { t } from '../i18n';
import type { Lang, ProgramId, RiskLevel } from '../types';

export function cx(...c: (string | false | null | undefined)[]) {
  return c.filter(Boolean).join(' ');
}

export const RISK_STYLES: Record<RiskLevel, { bar: string; soft: string; text: string; dot: string }> = {
  green: { bar: 'bg-ok', soft: 'bg-ok-pale', text: 'text-ok', dot: 'bg-ok' },
  amber: { bar: 'bg-amber', soft: 'bg-amber-pale', text: 'text-amber', dot: 'bg-amber' },
  red: { bar: 'bg-danger', soft: 'bg-danger-pale', text: 'text-danger', dot: 'bg-danger' },
};

export function RiskBadge({ level, lang, size = 'sm' }: { level: RiskLevel; lang: Lang; size?: 'sm' | 'md' }) {
  const s = RISK_STYLES[level];
  return (
    <span className={cx('inline-flex items-center gap-1.5 rounded-full font-bold', s.soft, s.text, size === 'sm' ? 'px-2.5 py-0.5 text-cap' : 'px-3 py-1 text-body')}>
      <span className={cx('h-2.5 w-2.5 rounded-full', s.dot)} aria-hidden />
      {t(lang, `level_${level}` as any)}
    </span>
  );
}

export function ProgramBadge({ program, lang }: { program: ProgramId; lang: Lang }) {
  const tone = program === 'ANC' ? 'border-ink text-ink' : program === 'PNC_IMM' ? 'border-ink-soft text-ink-soft' : 'border-ink-mute text-ink-mute';
  return <span className={cx('inline-flex items-center rounded-full border-2 px-2.5 py-0.5 text-cap font-bold', tone)}>{t(lang, `prog_${program}` as any)}</span>;
}

export function Segmented<T extends string>({ value, options, onChange, label }: { value: T; options: { id: T; label: ReactNode }[]; onChange: (v: T) => void; label: string }) {
  return (
    <div role="tablist" aria-label={label} className="flex rounded-2xl border border-rule bg-paper p-1">
      {options.map((o) => (
        <button
          key={o.id}
          role="tab"
          aria-selected={value === o.id}
          onClick={() => onChange(o.id)}
          className={cx('min-h-[44px] flex-1 rounded-xl px-2 text-cap font-bold transition-colors', value === o.id ? 'bg-brand text-paper' : 'text-ink')}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Toggle({ checked, onChange, label, sub }: { checked: boolean; onChange: (v: boolean) => void; label: string; sub?: string }) {
  return (
    <button role="switch" aria-checked={checked} onClick={() => onChange(!checked)} className="tap flex w-full items-center justify-between gap-4 rounded-2xl border-2 border-rule bg-paper px-4 py-3 text-left">
      <span>
        <span className="block font-bold">{label}</span>
        {sub && <span className="block text-cap text-ink-mute">{sub}</span>}
      </span>
      <span className={cx('relative h-8 w-14 shrink-0 rounded-full border border-rule transition-colors', checked ? 'bg-ink' : 'bg-paper')}>
        <span className={cx('absolute top-0.5 h-6 w-6 rounded-full transition-all', checked ? 'left-[26px] bg-turmeric' : 'left-0.5 bg-ink')} />
      </span>
    </button>
  );
}

export function Section({ title, children, aside }: { title: string; children: ReactNode; aside?: ReactNode }) {
  return (
    <section className="mt-6">
      <div className="mb-2 flex items-baseline justify-between gap-2">
        <h2 className="text-lead font-bold">{title}</h2>
        {aside}
      </div>
      {children}
    </section>
  );
}

export function timeAgo(iso: string, now = Date.now()): string {
  const m = Math.round((now - new Date(iso).getTime()) / 60000);
  if (m < 1) return 'just now';
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} h ago`;
  const d = Math.round(h / 24);
  return `${d} d ago`;
}

export function fmtCountdown(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  return `${h}:${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}`;
}
