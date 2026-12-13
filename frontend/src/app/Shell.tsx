import {
  BellRing, ChevronDown, Download, ChartColumn, ClipboardCheck, CloudOff, Info, Languages, Layers, LayoutDashboard, LogOut, Map as MapIcon, MessageCircle, Mic, Moon, RefreshCw, Send, Settings, ShieldCheck, Sun, UsersRound, Volume2, VolumeX, CalendarCheck,
} from 'lucide-react';
import { Suspense, lazy, useEffect, useRef, useState, type ReactNode } from 'react';
import { BrandMark, TeamCredit, Wordmark } from '../components/shell/Brand';
import { cx } from '../components/ui';
import type { Lang } from '../types';
import { startLive, stopLive } from './events';
import { L } from './i18n';
import { flush, go, setSpeakNotices, setTheme, signOut, useLocale, useStore, type Route } from './store';
import { langByCode } from './languages';
import { useInstall } from './install';
import { Modal, Spinner, Toasts } from './ui/kit';
import { Today } from './screens/Today';
import { LocationChip } from './ui/LocationLanguage';

const RecordVisit = lazy(() => import('./screens/RecordVisit'));
const People = lazy(() => import('./screens/People'));
const Person = lazy(() => import('./screens/Person'));
const Referrals = lazy(() => import('./screens/Referrals'));
const ReferralDetail = lazy(() => import('./screens/ReferralDetail'));
const MapScreen = lazy(() => import('./screens/MapScreen'));
const Knowledge = lazy(() => import('./screens/Knowledge'));
const AnmDashboard = lazy(() => import('./screens/AnmDashboard'));
const Review = lazy(() => import('./screens/Review'));
const Workers = lazy(() => import('./screens/Workers'));
const Admin = lazy(() => import('./screens/Admin'));
const Reports = lazy(() => import('./screens/Reports'));
const SettingsScreen = lazy(() => import('./screens/Settings'));
const VoiceCommand = lazy(() => import('./screens/VoiceCommand'));
const Programme = lazy(() => import('./screens/Programme'));
const Records = lazy(() => import('./screens/Records'));
const Alerts = lazy(() => import('./screens/Alerts'));

type Nav = { id: Route; icon: typeof Mic; label: (l: Lang) => string; kids?: boolean };
const en = (s: string) => () => s;
const PROGS = [['ANC', 'Pregnancy (ANC)'], ['PNC_IMM', 'Immunisation (PNC)'], ['NCD', 'BP screening (NCD)'], ['FAMILY', 'Family survey']] as const;
/** One entry per feature. Speak a task, Record visit, Records, Families, Reminders and Settings live inside Today, Programmes and the profile menu. */
const NAV: Record<'asha' | 'anm' | 'admin', Nav[]> = {
  asha: [
    { id: 'today', icon: CalendarCheck, label: (l) => L(l, 'today') },
    { id: 'programme', icon: Layers, label: en('Programmes'), kids: true },
    { id: 'map', icon: MapIcon, label: (l) => L(l, 'map') },
    { id: 'referrals', icon: Send, label: (l) => L(l, 'referrals') },
    { id: 'vaani', icon: MessageCircle, label: en('Ask Vaani') },
    { id: 'reports', icon: ChartColumn, label: (l) => L(l, 'reports') },
  ],
  anm: [
    { id: 'anm', icon: LayoutDashboard, label: en('Dashboard') },
    { id: 'alerts', icon: BellRing, label: en('Alerts') },
    { id: 'review', icon: ClipboardCheck, label: en('Flagged visits') },
    { id: 'programme', icon: Layers, label: en('Programmes'), kids: true },
    { id: 'referrals', icon: Send, label: en('Referrals') },
    { id: 'workers', icon: UsersRound, label: en('ASHA workers') },
    { id: 'map', icon: MapIcon, label: en('Map') },
    { id: 'vaani', icon: MessageCircle, label: en('Ask Vaani') },
    { id: 'reports', icon: ChartColumn, label: en('Reports') },
  ],
  admin: [
    { id: 'admin', icon: ShieldCheck, label: en('Administration') },
    { id: 'anm', icon: LayoutDashboard, label: en('Dashboard') },
    { id: 'workers', icon: UsersRound, label: en('Workers') },
    { id: 'alerts', icon: BellRing, label: en('Alerts') },
    { id: 'programme', icon: Layers, label: en('Programmes'), kids: true },
    { id: 'referrals', icon: Send, label: en('Referrals') },
    { id: 'map', icon: MapIcon, label: en('Map') },
    { id: 'vaani', icon: MessageCircle, label: en('Ask Vaani') },
    { id: 'reports', icon: ChartColumn, label: en('Reports') },
  ],
};
const MOBILE: Record<'asha' | 'anm' | 'admin', Route[]> = {
  // Map is a primary tool in the field (accurate location, facilities, routes) — it gets a bottom tab on phones.
  // Programmes stay reachable through the four programme cards on Today.
  asha: ['today', 'map', 'command', 'referrals', 'vaani'],
  anm: ['anm', 'alerts', 'review', 'programme', 'vaani'],
  admin: ['admin', 'anm', 'programme', 'referrals', 'reports'],
};

/** Real connection + outbox state. Never says "Synced" while something is only queued. */
function SyncChip() {
  const { online, serverReachable, outbox, syncing, syncError } = useStore();
  const queued = outbox.filter((o) => o.status === 'queued').length;
  const stuck = outbox.filter((o) => o.status === 'rejected' || o.status === 'conflict').length;
  const off = !online || !serverReachable;
  return (
    <button
      onClick={() => (stuck ? go('settings') : flush())}
      data-testid="sync-chip"
      className={cx('pill min-h-[36px] border', stuck ? 'border-danger/40 bg-danger-pale text-danger' : off ? 'border-amber/40 bg-amber-pale text-ink' : queued ? 'border-rule bg-paper text-ink-soft' : 'border-[#1f9d55]/40 bg-[#e8f6ee] text-[#17683a]')}
      title={syncError ? `Last send failed: ${syncError}. Will retry.` : 'Connection and sync status'}
    >
      {off ? <CloudOff size={15} aria-hidden /> : syncing ? <RefreshCw size={15} className="animate-spin" aria-hidden /> : <span className="h-2 w-2 rounded-full bg-current" aria-hidden />}
      <span className="hidden sm:inline">{stuck ? `${stuck} need attention` : off ? `Offline${queued ? ` · ${queued} waiting` : ''}` : queued ? `Online · ${queued} to send${syncError ? ' · retrying' : ''}` : 'Online · Synced'}</span>
      <span className="sm:hidden">{stuck ? `${stuck}!` : off ? `Offline${queued ? ` ${queued}` : ''}` : queued ? `${queued}↑` : 'Synced'}</span>
    </button>
  );
}

function LangChip() {
  const locale = useLocale();
  const explicit = useStore((s) => s.locale);
  const l = langByCode(locale.split('-')[0]);
  return <span className="pill hidden min-h-[36px] border border-rule bg-paper text-ink-soft md:inline-flex" title={explicit ? 'Language you chose' : 'Automatic language'} data-testid="lang-chip">
    <Languages size={15} aria-hidden />{l?.native ?? locale}{!explicit && <span className="text-ink-mute">· auto</span>}
  </span>;
}

const ROLE_NAME: Record<string, string> = { asha: 'ASHA', anm: 'ANM', admin: 'Supervisor' };

function ProfileMenu() {
  const user = useStore((s) => s.user);
  const theme = useStore((s) => s.theme);
  const inst = useInstall();
  const [iosHelp, setIosHelp] = useState(false);
  const [open, setOpen] = useState(false);
  const [about, setAbout] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const down = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    document.addEventListener('mousedown', down);
    document.addEventListener('keydown', key);
    return () => { document.removeEventListener('mousedown', down); document.removeEventListener('keydown', key); };
  }, [open]);
  const role = ROLE_NAME[user?.role ?? ''] ?? '—';
  const initial = (user?.name ?? '?').trim().charAt(0).toUpperCase();
  return (
    <div className="relative" ref={box}>
      <button className="flex min-h-[40px] items-center gap-2 rounded-full border border-rule bg-paper py-1 pl-1 pr-2" onClick={() => setOpen(!open)} aria-haspopup="menu" aria-expanded={open} data-testid="profile-btn">
        <span className="flex h-8 w-8 items-center justify-center rounded-full bg-brand font-bold text-paper">{initial}</span>
        <span className="hidden text-left leading-tight sm:block">
          <span className="block text-cap font-bold">{user?.name ?? user?.phone_masked}</span>
          <span className="block text-[0.72rem] text-ink-mute">{role}</span>
        </span>
        <ChevronDown size={15} aria-hidden className="hidden text-ink-mute sm:block" />
      </button>
      {open && (
        <div role="menu" className="absolute right-0 top-[48px] z-40 w-[270px] rounded-2xl border border-rule bg-paper p-3 shadow-lift" data-testid="profile-menu">
          <p className="font-bold">{user?.name ?? '—'}</p>
          <p className="text-cap text-ink-mute">Worker ID: <span className="font-mono">{user?.id.slice(0, 8).toUpperCase()}</span></p>
          <p className="text-cap text-ink-mute">Role: {role} · {user?.phone_masked}</p>
          <p className="text-cap text-ink-mute">Service area: {(user?.villages ?? []).map((v) => v.name).join(', ') || '—'}</p>
          <hr className="my-2 border-rule" />
          <button role="menuitem" className="flex min-h-[40px] w-full items-center gap-2 rounded-lg px-2 text-left font-bold hover:bg-wash" onClick={() => (setOpen(false), go('settings'))} data-testid="menu-settings"><Settings size={17} />Settings</button>
          <button role="menuitem" className="flex min-h-[40px] w-full items-center gap-2 rounded-lg px-2 text-left font-bold hover:bg-wash sm:hidden" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}>{theme === 'dark' ? <Sun size={17} /> : <Moon size={17} />}{theme === 'dark' ? 'Light mode' : 'Dark mode'}</button>
          {!inst.installed && (inst.canPrompt || inst.ios) && (
            <button role="menuitem" className="flex min-h-[40px] w-full items-center gap-2 rounded-lg px-2 text-left font-bold text-brand hover:bg-wash" data-testid="menu-install"
              onClick={async () => { if (inst.canPrompt) { setOpen(false); await inst.prompt(); } else setIosHelp(true); }}><Download size={17} />Install app</button>
          )}
          {iosHelp && <p className="px-2 pb-1 text-cap text-ink-soft">On iPhone: tap Share <span aria-hidden>⎋</span> in Safari, then “Add to Home Screen”.</p>}
          <button role="menuitem" className="flex min-h-[40px] w-full items-center gap-2 rounded-lg px-2 text-left font-bold hover:bg-wash" onClick={() => (setOpen(false), setAbout(true))}><Info size={17} />About</button>
          <button role="menuitem" className="flex min-h-[40px] w-full items-center gap-2 rounded-lg px-2 text-left font-bold text-danger hover:bg-wash" onClick={() => (setOpen(false), void signOut())} data-testid="menu-signout"><LogOut size={17} />Sign out</button>
        </div>
      )}
      <Modal open={about} onClose={() => setAbout(false)} title="About ASHA Vaani">
        <p><b>ASHA Vaani</b> · Care Begins with a Voice.</p>
        <p className="mt-2 text-cap text-ink-soft">A voice-first assistant that helps ASHA workers record visits, follow-ups and referrals with less paperwork. This build uses synthetic demo data only. Danger-sign checks are rule-based and always confirmed by the worker; it does not diagnose or prescribe.</p>
        <TeamCredit className="mt-3" />
      </Modal>
    </div>
  );
}

export function Shell() {
  const { user, route, param, lang, theme, notices, speakNotices } = useStore();
  const [progOpen, setProgOpen] = useState(true);
  const role = (user?.role ?? 'asha') as 'asha' | 'anm' | 'admin';
  const unread = notices.filter((n) => !n.read).length;
  useEffect(() => {
    startLive();
    return stopLive;
  }, []);

  const nav = NAV[role];
  const screen: Record<Route, ReactNode> = {
    today: <Today />, visit: <RecordVisit key={param ?? ""} />, people: <People />, person: <Person id={param} />, referrals: <Referrals />, referral: <ReferralDetail id={param} />,
    map: <MapScreen />, guide: <Knowledge tab="guide" />, vaani: <Knowledge tab="ask" />, anm: <AnmDashboard />, review: <Review />, workers: <Workers />, admin: <Admin />, reports: <Reports />,
    settings: <SettingsScreen />, command: <VoiceCommand key={param ?? ''} preset={param} />, programme: <Programme key={param ?? ''} param={param} />, records: <Records />, alerts: <Alerts />,
  };
  const active = (id: Route) => id === route || (id === 'people' && route === 'person') || (id === 'referrals' && route === 'referral') || (id === 'vaani' && route === 'guide') || (id === 'today' && route === 'command');

  return (
    <div className="flex min-h-full">
      <aside className="sticky top-0 hidden h-screen w-[232px] shrink-0 flex-col border-r border-rule bg-paper lg:flex">
        <div className="px-4 py-4"><Wordmark /></div>
        <nav className="scroll-thin flex-1 overflow-y-auto px-2" aria-label="Main">
          {nav.map((n) => (
            <div key={n.id}>
              <button onClick={() => (n.kids ? setProgOpen(!progOpen) : go(n.id))} aria-current={!n.kids && active(n.id) ? 'page' : undefined} aria-expanded={n.kids ? progOpen : undefined} data-testid={`nav-${n.id}`}
                className={cx('mb-0.5 flex min-h-[44px] w-full items-center gap-3 rounded-xl px-3 text-left font-bold', active(n.id) ? 'bg-teal-pale text-brand' : 'text-ink-soft hover:bg-wash')}>
                <n.icon size={19} aria-hidden />
                <span className="truncate">{n.label(lang)}</span>
                {n.kids && <ChevronDown size={16} className={cx('ml-auto transition-transform', progOpen && 'rotate-180')} aria-hidden />}
                {n.id === (role === 'asha' ? 'today' : role === 'anm' ? 'anm' : 'admin') && unread > 0 && <span className="ml-auto rounded-full bg-danger px-2 text-[0.75rem] text-white">{unread}</span>}
              </button>
              {n.kids && progOpen && PROGS.map(([pid, label]) => (
                <button key={pid} onClick={() => go('programme', pid)} data-testid={`nav-prog-${pid}`} aria-current={route === 'programme' && (param ?? 'ANC').split('~')[0] === pid ? 'page' : undefined}
                  className={cx('mb-0.5 flex min-h-[38px] w-full items-center rounded-lg pl-11 pr-3 text-left text-cap font-bold', route === 'programme' && (param ?? 'ANC').split('~')[0] === pid ? 'text-brand' : 'text-ink-mute hover:bg-wash')}>{label}</button>
              ))}
            </div>
          ))}
        </nav>
        <div className="border-t border-rule p-3"><TeamCredit className="!text-[0.75rem]" /></div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 border-b border-rule bg-paper/95 backdrop-blur">
          <div className="flex h-[58px] items-center gap-1.5 px-2 sm:gap-2 sm:px-3 md:px-5">
            <button className="lg:hidden" onClick={() => go(nav[0].id)} aria-label="ASHA Vaani home"><BrandMark size={32} /></button>
            <span className="hidden truncate font-bold text-brand sm:inline lg:hidden">ASHA Vaani</span>
            <div className="ml-auto flex min-w-0 items-center gap-1.5">
              <LocationChip />
              <LangChip />
              <SyncChip />
              <button className="btn-ghost hidden !min-h-[36px] !px-2 sm:inline-flex" onClick={() => setSpeakNotices(!speakNotices)} aria-label={speakNotices ? 'Mute spoken alerts' : 'Speak alerts aloud'} title={speakNotices ? 'Spoken alerts on' : 'Spoken alerts off'}>
                {speakNotices ? <Volume2 size={17} /> : <VolumeX size={17} />}
              </button>
              <button className="btn-ghost hidden !min-h-[36px] !px-2 sm:inline-flex" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')} aria-label="Switch colour theme">
                {theme === 'dark' ? <Sun size={17} /> : <Moon size={17} />}
              </button>
              <ProfileMenu />
            </div>
          </div>
        </header>
        <main className="flex-1">
          <Suspense fallback={<div className="page"><Spinner label="Loading…" /></div>}>{screen[route]}</Suspense>
        </main>
        <footer className="hidden px-6 pb-4 lg:block"><TeamCredit /></footer>
        <nav className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-rule bg-paper pb-[env(safe-area-inset-bottom)] lg:hidden" aria-label="Main">
          {MOBILE[role].map((id) => {
            const n = nav.find((x) => x.id === id) ?? { id, icon: Mic, label: en('Speak') };
            return (
              <button key={id} onClick={() => (id === 'programme' ? go('programme', 'ANC') : go(id))} data-testid={`mnav-${id}`} aria-current={active(id) ? 'page' : undefined}
                className={cx('relative flex min-h-[60px] flex-col items-center justify-center gap-0.5 px-1 text-[0.72rem] font-bold leading-tight', active(id) ? 'text-brand' : 'text-ink-mute')}>
                <n.icon size={21} aria-hidden />
                <span className="line-clamp-1 max-w-full">{n.label(lang)}</span>
                {id === nav[0].id && unread > 0 && <span className="absolute right-[22%] top-1.5 h-2.5 w-2.5 rounded-full bg-danger" aria-label={`${unread} unread`} />}
              </button>
            );
          })}
        </nav>
        <div className="h-[64px] lg:hidden" />
      </div>
      <Toasts />
    </div>
  );
}
