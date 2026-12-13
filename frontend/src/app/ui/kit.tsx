import { AlertTriangle, CheckCircle2, Info, Loader2, X } from 'lucide-react';
import { useEffect, useRef, type ReactNode } from 'react';
import { cx } from '../../components/ui';
import type { RuleMatch } from '../api';
import { STATUS_LABEL } from '../i18n';
import { useStore } from '../store';

export function Page({ title, sub, actions, children }: { title: string; sub?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  return (
    <div className="page">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <h1 className="h1">{title}</h1>
          {sub && <div className="mt-1 text-cap text-ink-mute">{sub}</div>}
        </div>
        {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
      </div>
      {children}
    </div>
  );
}

export function Card({ children, className, title, aside }: { children: ReactNode; className?: string; title?: string; aside?: ReactNode }) {
  return (
    <section className={cx('card p-4', className)}>
      {title && (
        <div className="mb-3 flex items-center justify-between gap-2">
          <h2 className="h2">{title}</h2>
          {aside}
        </div>
      )}
      {children}
    </section>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="rounded-xl border border-dashed border-rule p-4 text-center text-ink-mute">{children}</p>;
}

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-2 text-ink-mute" role="status">
      <Loader2 className="animate-spin" size={18} aria-hidden />
      {label}
    </span>
  );
}

export function Notice({ tone = 'info', children, className }: { tone?: 'info' | 'warn' | 'error' | 'ok'; children: ReactNode; className?: string }) {
  const Icon = tone === 'ok' ? CheckCircle2 : tone === 'info' ? Info : AlertTriangle;
  const cls = tone === 'error' ? 'border-danger/40 bg-danger-pale text-danger' : tone === 'warn' ? 'border-amber/40 bg-amber-pale text-ink' : tone === 'ok' ? 'border-ok/40 bg-ok-pale text-ink' : 'border-rule bg-wash text-ink';
  return (
    <div className={cx('flex items-start gap-2 rounded-xl border p-3 text-cap', cls, className)} role={tone === 'error' ? 'alert' : undefined}>
      <Icon size={18} className="mt-0.5 shrink-0" aria-hidden />
      <div className="min-w-0">{children}</div>
    </div>
  );
}

const RISK = { green: 'bg-ok-pale text-ok', amber: 'bg-amber-pale text-amber', red: 'bg-danger-pale text-danger' } as const;
export function RiskPill({ level }: { level: 'green' | 'amber' | 'red' }) {
  return (
    <span className={cx('pill', RISK[level])}>
      <span className={cx('h-2 w-2 rounded-full', level === 'green' ? 'bg-ok' : level === 'amber' ? 'bg-amber' : 'bg-danger')} aria-hidden />
      {level === 'green' ? 'Routine' : level === 'amber' ? 'Review' : 'Urgent'}
    </span>
  );
}

export function StatusPill({ status }: { status: string }) {
  const tone = status === 'resolved' ? 'bg-ok-pale text-ok' : status === 'cancelled' ? 'bg-wash text-ink-mute' : status === 'sent' || status === 'created' ? 'bg-amber-pale text-amber' : 'bg-teal-pale text-brand';
  return <span className={cx('pill', tone)}>{STATUS_LABEL[status] ?? status}</span>;
}

/** Shows every rule that fired: the observation, the rule's reason and the guideline it comes from. */
export function RuleExplain({ matches }: { matches: RuleMatch[] }) {
  if (!matches.length) return null;
  return (
    <ul className="space-y-2">
      {matches.map((m) => (
        <li key={m.rule_id} className={cx('rounded-xl border p-3', m.level === 'red' ? 'border-danger/40 bg-danger-pale' : 'border-amber/40 bg-amber-pale')}>
          <div className="font-bold">{m.reason}</div>
          <div className="mt-1 text-cap">
            <span className="font-bold">Observed:</span> {m.observation.join(', ') || '—'}
          </div>
          <div className="text-cap">
            <span className="font-bold">Rule:</span> <code>{m.rule_id}</code>
          </div>
          {m.why && <div className="text-cap"><span className="font-bold">Why it matters:</span> {m.why}</div>}
          {m.source && (
            <div className="text-cap text-ink-soft">
              <span className="font-bold">Source:</span> {m.source.title}
              {m.source.section ? ` — ${m.source.section}` : ''} ({m.source.publisher})
            </div>
          )}
          {m.next_step && <div className="mt-1 text-cap"><span className="font-bold">What to do next:</span> {m.next_step}</div>}
          {(m.recommend || m.level) && (
            <div className="mt-1"><span className={cx('pill text-[0.8125rem]', (m.recommend ?? (m.level === 'red' ? 'referral' : 'anm_review')) === 'referral' ? 'bg-danger text-white' : 'bg-amber text-white')}>
              {(m.recommend ?? (m.level === 'red' ? 'referral' : 'anm_review')) === 'referral' ? 'Referral recommended' : 'ANM review recommended'}
            </span></div>
          )}
        </li>
      ))}
    </ul>
  );
}

export function Modal({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const k = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    document.addEventListener('keydown', k);
    ref.current?.querySelector<HTMLElement>('input,textarea,select,button')?.focus();
    return () => document.removeEventListener('keydown', k);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 p-0 sm:items-center sm:p-4" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={ref} role="dialog" aria-modal aria-label={title} className={cx('max-h-[92vh] w-full overflow-y-auto rounded-t-2xl bg-paper p-4 shadow-lift sm:rounded-2xl', wide ? 'sm:max-w-2xl' : 'sm:max-w-lg')}>
        <div className="mb-3 flex items-center justify-between gap-2">
          <h2 className="h2">{title}</h2>
          <button className="btn-ghost !min-h-[40px] !px-2" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block">
      <span className="field-label">{label}</span>
      <div className="mt-1">{children}</div>
      {hint && <span className="mt-1 block text-[0.8125rem] text-ink-mute">{hint}</span>}
    </label>
  );
}

export function Toasts() {
  const toasts = useStore((s) => s.toasts);
  return (
    <div className="pointer-events-none fixed inset-x-0 top-[64px] z-[60] flex flex-col items-center gap-2 px-3 lg:bottom-6 lg:top-auto" aria-live="polite">
      {toasts.map((t) => (
        <div
          key={t.id}
          className={cx(
            'pointer-events-auto max-w-md rounded-xl px-4 py-3 text-cap font-bold shadow-lift',
            t.tone === 'error' ? 'bg-danger text-white' : t.tone === 'warn' ? 'bg-amber text-white' : t.tone === 'ok' ? 'bg-ok text-white' : 'bg-brand text-paper',
          )}
        >
          {t.text}
        </div>
      ))}
    </div>
  );
}

export function ago(iso: string | null | undefined): string {
  if (!iso) return '';
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (m < 1) return 'just now';
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  if (h < 48) return `${h} h ago`;
  return `${Math.round(h / 24)} days ago`;
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return '';
  return new Date(iso.length === 10 ? iso + 'T00:00:00' : iso).toLocaleDateString(safeLocale(), { day: 'numeric', month: 'short', year: 'numeric' });
}

/** Dates follow the chosen locale (set on <html lang>), falling back to en-IN when the browser lacks that locale. */
function safeLocale(): string {
  const l = document.documentElement.lang || 'en-IN';
  try {
    return Intl.DateTimeFormat.supportedLocalesOf([l]).length ? l : 'en-IN';
  } catch {
    return 'en-IN';
  }
}
