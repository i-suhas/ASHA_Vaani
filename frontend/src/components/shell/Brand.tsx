import { cx } from '../ui';

/** ASHA Vaani mark: a speech bubble carrying a voice waveform. Original artwork for Team_VoiceCode. */
export function BrandMark({ size = 36, className }: { size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" className={className} aria-hidden>
      <rect x="2" y="2" width="44" height="38" rx="12" fill="rgb(var(--brand))" />
      <path d="M14 40 L14 47 L22 40 Z" fill="rgb(var(--brand))" />
      {[11, 17, 23, 29, 35].map((x, i) => {
        const h = [8, 16, 22, 14, 8][i];
        return <rect key={x} x={x - 1.6} y={21 - h / 2} width="3.2" height={h} rx="1.6" fill={i === 2 ? 'rgb(var(--accent))' : 'rgb(var(--paper))'} />;
      })}
    </svg>
  );
}

export function Wordmark({ className, sub = true }: { className?: string; sub?: boolean }) {
  return (
    <span className={cx('flex items-center gap-2.5', className)}>
      <BrandMark />
      <span className="leading-none">
        <span className="block text-[1.25rem] font-bold tracking-tight text-brand">ASHA Vaani</span>
        {sub && <span className="mt-0.5 block text-[0.75rem] font-bold text-ink-mute">Care Begins with a Voice.</span>}
      </span>
    </span>
  );
}

export function TeamCredit({ className }: { className?: string }) {
  return (
    <p className={cx('text-cap text-ink-mute', className)}>
      Built with purpose by <span className="font-bold text-ink-soft">Team_VoiceCode</span> · Technology for accessible rural healthcare
    </p>
  );
}
