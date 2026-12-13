import { BookOpen, ClipboardList, Baby, HeartPulse, Stethoscope, ChevronRight, Volume2, Languages, LocateFixed, Map as MapIcon, MessageCircle, Mic, Send, ChartColumn, CalendarClock, MapPin } from 'lucide-react';
import { useEffect, useState } from 'react';
import { get, post } from '../api';
import { LocationError, say } from '../device';
import { formatDate } from '../languages';
import { L } from '../i18n';
import { displayLocale, go, languageAdvice, refreshNotices, setLocale, toast, useLocale, useStore } from '../store';
import { ago, Card, Empty, fmtDate, Modal, Notice } from '../ui/kit';
import { TeamCredit } from '../../components/shell/Brand';
import { detectPlace, LanguagePanel, LocationPanel, placeLabel } from '../ui/LocationLanguage';
import { TodayRouteMap } from '../ui/MiniMap';

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
}

/** Home, in the order the finale spec fixes: welcome, Speak a task, programmes, due + messages, language & location, more, credit. */
export function Today() {
  const { user, lang, appointments, notices, fromCache, dataAt, online } = useStore();
  const [all, setAll] = useState(false);
  const today = new Date().toISOString().slice(0, 10);
  const due = appointments.filter((a) => a.due_date <= today).sort((a, b) => a.due_date.localeCompare(b.due_date));
  const overdue = due.filter((a) => a.due_date < today).length;
  const upcoming = appointments.filter((a) => a.due_date > today).slice(0, 5);
  const unread = notices.filter((n) => !n.read);
  const area = (user?.villages ?? []).map((v) => v.name).join(', ') || 'No service area assigned';
  const shown = all ? due : due.slice(0, 5);
  async function openNotice(n: (typeof notices)[number]) {
    await post('/api/notifications/read', { ids: [n.id] }).catch(() => undefined);
    void refreshNotices();
    if (n.ref_type === 'referral' && n.ref_id) go('referral', n.ref_id);
    else if (n.ref_type === 'visit') go(user?.role === 'anm' ? 'review' : 'people');
  }
  const playDay = () =>
    void say(due.length === 0 ? 'Nothing is due today.' : `${due.length} tasks today, ${overdue} overdue. ` + due.slice(0, 8).map((a) => `${a.patient_name ?? ''}: ${a.title}${a.due_date < today ? ', overdue' : ''}`).join('. '), lang);

  return (
    <div className="page space-y-4" data-testid="home">
      {fromCache && !online && <Notice tone="warn">{L(lang, 'offline_note')} ({ago(dataAt)})</Notice>}

      {/* 1. Welcome */}
      <section className="rounded-2xl bg-brand p-4 text-paper sm:p-5" data-testid="welcome">
        <p className="text-cap opacity-90">{formatDate(new Date(), displayLocale(), { weekday: 'long', day: 'numeric', month: 'long' })}</p>
        <h1 className="text-[1.6rem] font-bold leading-tight">{greeting()}, {user?.name ?? 'there'}</h1>
        <p className="text-cap opacity-90" data-testid="service-area"><MapPin size={14} className="mr-1 inline" aria-hidden />{area} · {due.length} {due.length === 1 ? 'task' : 'tasks'} planned</p>
      </section>

      {/* 2. One Speak a task button */}
      <button onClick={() => go('command')} className="tap flex w-full items-center gap-4 rounded-2xl bg-[#1f9d55] p-4 text-left text-white shadow-lift" data-testid="speak-task">
        <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-full bg-white/20"><Mic size={28} /></span>
        <span className="min-w-0">
          <span className="block text-lead font-bold">Speak a task</span>
          <span className="block text-cap opacity-95">One sentence can record a visit, set a follow-up and ask who is due.</span>
        </span>
        <ChevronRight className="ml-auto shrink-0" />
      </button>

      {/* 3. Programmes */}
      <ProgrammeCards />

      {/* 4 + 5. Due and messages: side by side on desktop, stacked on mobile */}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Due today & overdue" aside={<span className="flex items-center gap-1">
          <button className="btn-ghost !min-h-[34px] !px-2" aria-label="Read today's plan aloud" title="Read today's plan aloud" onClick={playDay} data-testid="play-day"><Volume2 size={16} /></button>
          <span className="pill bg-wash">{due.length}</span></span>}>
          {due.length === 0 ? <Empty>{L(lang, 'nothing_due')}</Empty> : (
            <ul className="divide-y divide-rule" data-testid="due-list">
              {shown.map((a) => (
                <li key={a.id}>
                  <button className="flex w-full items-center gap-3 py-2.5 text-left" onClick={() => go('person', a.patient_id)}>
                    <span className="min-w-0 flex-1">
                      <span className="block font-bold">{a.patient_name ?? 'Person'}</span>
                      <span className="block text-cap text-ink-mute">{a.title}</span>
                    </span>
                    <span className={a.due_date < today ? 'pill bg-danger-pale text-danger' : 'pill bg-wash'}>{a.due_date < today ? `${L(lang, 'overdue')} · ${fmtDate(a.due_date)}` : fmtDate(a.due_date)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {due.length > 5 && <button className="btn-ghost mt-2" onClick={() => setAll(!all)} data-testid="due-all">{all ? 'Show fewer' : `View complete list (${due.length})`}</button>}
          {upcoming.length > 0 && <p className="mt-3 text-cap text-ink-mute">Next: {upcoming.map((a) => `${a.patient_name ?? ''} (${fmtDate(a.due_date)})`).join(', ')}</p>}
        </Card>

        <Card title="Today's route map" aside={<MapIcon size={18} className="text-brand" aria-hidden />}>
        <TodayRouteMap />
      </Card>
      <Card title={L(lang, 'messages')} aside={<span className="pill bg-wash">{unread.length}</span>}>
          {unread.length === 0 ? <Empty>{L(lang, 'no_messages')}</Empty> : (
            <ul className="divide-y divide-rule">
              {unread.slice(0, 8).map((n) => (
                <li key={n.id}>
                  <button className="w-full py-2.5 text-left" onClick={() => openNotice(n)}>
                    <span className="block font-bold">{n.title}</span>
                    {n.body && <span className="line-clamp-2 block text-cap text-ink-soft">{n.body}</span>}
                    <span className="block text-[0.8125rem] text-ink-mute">{ago(n.created_at)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      {/* 6. Language & location (compact) */}
      <Card title="Language & location"><LocationLanguageCard /></Card>

      {/* 7. More services */}
      <Card title="More services">
        <div className="grid grid-cols-2 gap-2 md:grid-cols-5" data-testid="more-services">
          <button className="chip-btn" onClick={() => go('map')}><MapIcon size={20} className="text-teal-deep" />{L(lang, 'map')}</button>
          <button className="chip-btn" onClick={() => go('referrals')}><Send size={20} className="text-teal-deep" />{L(lang, 'referrals')}</button>
          <button className="chip-btn" onClick={() => go('vaani')}><MessageCircle size={20} className="text-teal-deep" />Ask Vaani & Guide</button>
          <button className="chip-btn" onClick={() => go('reports')}><ChartColumn size={20} className="text-teal-deep" />{L(lang, 'reports')}</button>
          <button className="chip-btn" onClick={() => go('command', 'tomorrow')}><CalendarClock size={20} className="text-teal-deep" />Reminders & follow-ups</button>
        </div>
      </Card>

      {/* 8. Credit */}
      <TeamCredit className="pb-2 text-center" />
    </div>
  );
}

/** Compact: assigned service area vs current GPS, permission state, manual choice, and the language suggestion. Nothing changes without a tap. */
export function LocationLanguageCard() {
  const user = useStore((s) => s.user);
  const place = useStore((s) => s.place);
  const explicit = useStore((s) => s.locale);
  const locale = useLocale();
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const [perm, setPerm] = useState<string>('unknown');
  useEffect(() => {
    navigator.permissions?.query({ name: 'geolocation' as PermissionName }).then((p) => {
      setPerm(p.state);
      p.onchange = () => setPerm(p.state);
    }, () => setPerm('unknown'));
  }, []);
  const adv = languageAdvice();
  const rec = languageAdvice(true).recommended;
  async function gps() {
    setBusy(true);
    try {
      await detectPlace();
    } catch (e) {
      toast(e instanceof LocationError ? e.message : (e as Error).message, 'warn', 7000);
    } finally {
      setBusy(false);
    }
  }
  const permLabel = perm === 'granted' ? 'GPS allowed' : perm === 'denied' ? 'GPS blocked in browser settings' : perm === 'prompt' ? 'GPS will ask permission' : 'GPS permission unknown';
  return (
    <div className="grid gap-3 md:grid-cols-3" data-testid="lang-card">
      <div className="rounded-xl bg-wash p-3">
        <p className="text-cap text-ink-mute">Assigned service area</p>
        <p className="font-bold">{(user?.villages ?? []).map((v) => v.name).join(', ') || '—'}</p>
      </div>
      <div className="rounded-xl bg-wash p-3">
        <p className="text-cap text-ink-mute">Current location · <span data-testid="gps-perm">{permLabel}</span></p>
        <p className="font-bold" data-testid="lang-card-place">{place ? `${[place.village, place.district, place.state].filter(Boolean).join(', ')}${place.approximate ? ' (approximate)' : ''}${place.source !== 'gps' && place.source !== 'nominatim' && place.source !== 'offline gazetteer' ? ' · chosen manually' : ' · from GPS'}` : 'Not read yet'}</p>
        <button className="btn-ghost mt-1 !min-h-[36px]" onClick={gps} disabled={busy}><LocateFixed size={16} /> {busy ? 'Reading GPS…' : place ? 'Update' : 'Use my location'}</button>
      </div>
      <div className="rounded-xl bg-wash p-3">
        <p className="text-cap text-ink-mute"><Languages size={14} className="mr-1 inline" />Language: <b>{adv.recommended.native}</b> {explicit ? '(your choice)' : '(automatic)'}</p>
        <p className="text-[0.8125rem] text-ink-mute" data-testid="lang-card-why">Suggested: <b data-testid="lang-card-rec">{rec.native} ({rec.name}, {rec.locale})</b> · {rec.reason}</p>
        <div className="mt-1 flex flex-wrap gap-2">
          {explicit !== rec.locale && <button className="btn-accent !min-h-[36px]" onClick={() => setLocale(rec.locale)} data-testid="lang-card-accept">Use {rec.native}</button>}
          <button className="btn-ghost !min-h-[36px]" onClick={() => setOpen(true)} data-testid="lang-card-change"><BookOpen size={16} className="hidden" />Choose manually</button>
        </div>
      </div>
      <Modal open={open} onClose={() => setOpen(false)} title={`Location and language · ${placeLabel(place)}`} wide>
        <LocationPanel />
        <hr className="my-4 border-rule" />
        <LanguagePanel onDone={() => setOpen(false)} />
      </Modal>
      <span className="hidden">{locale}</span>
    </div>
  );
}

const CARDS = [
  { id: 'ANC', label: 'Pregnancy (ANC)', icon: Stethoscope },
  { id: 'PNC_IMM', label: 'Immunisation (PNC)', icon: Baby },
  { id: 'NCD', label: 'BP Screening (NCD)', icon: HeartPulse },
  { id: 'FAMILY', label: 'Family Survey', icon: ClipboardList },
] as const;

/** Four programme cards. Every number comes from the database (/api/programmes/summary); nothing is hard-coded. */
export function ProgrammeCards() {
  const [sum, setSum] = useState<Record<string, Record<string, number>> | null>(null);
  const [err, setErr] = useState(false);
  const online = useStore((s) => s.online);
  useEffect(() => {
    get<{ programmes: Record<string, Record<string, number>> }>('/api/programmes/summary').then((r) => setSum(r.programmes), () => setErr(true));
  }, [online]);
  return (
    <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4" data-testid="programme-cards">
      {CARDS.map((c) => {
        const n = sum?.[c.id];
        const sub = !n ? (err ? 'counts need connection' : '…') : c.id === 'FAMILY'
          ? `${n.not_surveyed ?? 0} not surveyed`
          : [n.overdue && `${n.overdue} overdue`, n.due_today && `${n.due_today} due today`, n.pending_review && `${n.pending_review} to review`, n.incomplete && `${n.incomplete} incomplete`].filter(Boolean).join(' · ') || 'nothing due';
        return (
          <button key={c.id} className="card flex min-h-[112px] min-w-0 flex-col items-start gap-1 break-words p-3 text-left hover:border-teal sm:p-4" onClick={() => go('programme', c.id)} data-testid={`prog-card-${c.id}`}>
            <c.icon size={24} className="text-teal-deep" aria-hidden />
            <span className="w-full text-lead font-bold leading-tight [overflow-wrap:anywhere]">{c.label}</span>
            <span className="text-hero font-bold leading-none" aria-label="enrolled">{n ? n.enrolled : '—'}</span>
            <span className="w-full text-cap text-ink-mute [overflow-wrap:anywhere]">{sub}</span>
          </button>
        );
      })}
    </div>
  );
}
