/** Ask Vaani and the Health Guide, merged into one knowledge section. Both keep their own behaviour; this is the single entry point. */
import { BookOpen, MessageCircle } from 'lucide-react';
import { lazy, Suspense } from 'react';
import { go } from '../store';
import { cx } from '../../components/ui';
import { Spinner } from '../ui/kit';

const Vaani = lazy(() => import('./Vaani'));
const Guide = lazy(() => import('./Guide'));

export default function Knowledge({ tab }: { tab: 'ask' | 'guide' }) {
  return (
    <div>
      <div className="page !pb-0">
        <div className="inline-flex gap-1 rounded-xl bg-wash p-1" role="tablist" aria-label="Ask Vaani and guidelines">
          {([['ask', 'Ask Vaani', MessageCircle, 'vaani'], ['guide', 'Health guidelines', BookOpen, 'guide']] as const).map(([id, label, Icon, route]) => (
            <button key={id} role="tab" aria-selected={tab === id} onClick={() => go(route)} data-testid={`know-tab-${id}`}
              className={cx('flex min-h-[40px] items-center gap-2 rounded-lg px-3 font-bold', tab === id ? 'bg-paper text-brand shadow' : 'text-ink-soft')}>
              <Icon size={17} aria-hidden />{label}
            </button>
          ))}
        </div>
      </div>
      <Suspense fallback={<div className="page"><Spinner label="Loading…" /></div>}>{tab === 'ask' ? <Vaani /> : <Guide />}</Suspense>
    </div>
  );
}
