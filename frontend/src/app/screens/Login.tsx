import { ArrowRight, Eye, EyeOff, Globe, KeyRound, Mic, Phone } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { TeamCredit, Wordmark } from '../../components/shell/Brand';
import { ApiError, auth, get, post, type User } from '../api';
import { LANGS } from '../i18n';
import { afterSignIn, setLang, toast, useStore } from '../store';
import type { Lang } from '../../types';
import { Notice, Spinner } from '../ui/kit';

interface AuthConfig {
  provider: 'firebase' | 'twilio' | 'dev';
  dev_mode: boolean;
  demo_logins: { login_id: string; label: string; role: RoleId }[] | null;
  resend_seconds: number;
  otp_ttl_seconds: number;
  country_codes: { code: string; label: string }[];
  firebase: { apiKey: string; authDomain: string; projectId: string; appId: string } | null;
}

type RoleId = 'asha' | 'anm' | 'admin';
const ROLES: { id: RoleId; label: string }[] = [{ id: 'asha', label: 'ASHA worker' }, { id: 'anm', label: 'ANM' }, { id: 'admin', label: 'Supervisor' }];
/** Seeded synthetic demo users. Shown only when the server says it runs in development sign-in mode. */
const DEMO: { phone: string; role: RoleId; label: string }[] = [
  { phone: '9800000002', role: 'asha', label: 'Savitri (ASHA, demo)' },
  { phone: '9800000003', role: 'anm', label: 'Nirmala (ANM, demo)' },
  { phone: '9800000001', role: 'admin', label: 'Block admin (demo)' },
];

const T = {
  en: { phone: 'Mobile number', send: 'Send code', code: '6-digit code from SMS', verify: 'Verify and sign in', resend: 'Send a new code', wait: 'New code in {s} s', change: 'Change number', sent: 'Code sent to {p}', filled: 'Code filled for you — tap “Verify and sign in”.', userid: 'User ID', pin: 'PIN', hint: 'Demo PIN: ASHA 1111 · ANM 2222 · Supervisor 3333', cont: 'Continue' },
  hi: { phone: 'मोबाइल नंबर', send: 'कोड भेजें', code: 'SMS वाला 6 अंकों का कोड', verify: 'जाँचें और साइन इन करें', resend: 'नया कोड भेजें', wait: '{s} सेकंड में नया कोड', change: 'नंबर बदलें', sent: '{p} पर कोड भेजा गया', filled: 'कोड भर दिया गया है — “जाँचें और साइन इन करें” दबाएँ।', userid: 'यूज़र आईडी', pin: 'पिन', hint: 'डेमो पिन: ASHA 1111 · ANM 2222 · Supervisor 3333', cont: 'आगे बढ़ें' },
  kn: { phone: 'ಮೊಬೈಲ್ ಸಂಖ್ಯೆ', send: 'ಕೋಡ್ ಕಳುಹಿಸಿ', code: 'SMS ನ 6 ಅಂಕಿಯ ಕೋಡ್', verify: 'ಪರಿಶೀಲಿಸಿ ಮತ್ತು ಸೈನ್ ಇನ್', resend: 'ಹೊಸ ಕೋಡ್ ಕಳುಹಿಸಿ', wait: '{s} ಸೆಕೆಂಡಿನಲ್ಲಿ ಹೊಸ ಕೋಡ್', change: 'ಸಂಖ್ಯೆ ಬದಲಿಸಿ', sent: '{p} ಗೆ ಕೋಡ್ ಕಳುಹಿಸಲಾಗಿದೆ', filled: 'ಕೋಡ್ ತುಂಬಿಸಲಾಗಿದೆ — “ಪರಿಶೀಲಿಸಿ ಮತ್ತು ಸೈನ್ ಇನ್” ಒತ್ತಿ.', userid: 'ಬಳಕೆದಾರ ಐಡಿ', pin: 'ಪಿನ್', hint: 'ಡೆಮೊ ಪಿನ್: ASHA 1111 · ANM 2222 · Supervisor 3333', cont: 'ಮುಂದುವರಿಸಿ' },
  te: { phone: 'మొబైల్ నంబర్', send: 'కోడ్ పంపండి', code: 'SMS లోని 6 అంకెల కోడ్', verify: 'ధృవీకరించి సైన్ ఇన్', resend: 'కొత్త కోడ్ పంపండి', wait: '{s} సెకన్లలో కొత్త కోడ్', change: 'నంబర్ మార్చండి', sent: '{p} కి కోడ్ పంపబడింది', filled: 'కోడ్ నింపబడింది — “ధృవీకరించి సైన్ ఇన్” నొక్కండి.', userid: 'యూజర్ ఐడీ', pin: 'పిన్', hint: 'డెమో పిన్: ASHA 1111 · ANM 2222 · Supervisor 3333', cont: 'కొనసాగించు' },
  mr: { phone: 'मोबाइल नंबर', send: 'कोड पाठवा', code: 'SMS मधील 6 अंकी कोड', verify: 'तपासा आणि साइन इन करा', resend: 'नवीन कोड पाठवा', wait: '{s} सेकंदात नवीन कोड', change: 'नंबर बदला', sent: '{p} वर कोड पाठवला', filled: 'कोड भरला आहे — “तपासा आणि साइन इन करा” दाबा.', userid: 'वापरकर्ता आयडी', pin: 'पिन', hint: 'डेमो पिन: ASHA 1111 · ANM 2222 · Supervisor 3333', cont: 'सुरू ठेवा' },
};

export function Login() {
  const lang = useStore((s) => s.lang);
  const tx = T[lang];
  const [cfg, setCfg] = useState<AuthConfig | null>(null);
  const [cfgErr, setCfgErr] = useState<string | null>(null);
  const [cc, setCc] = useState('+91');
  const [phone, setPhone] = useState('');
  const [step, setStep] = useState<'phone' | 'code'>('phone');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [devCode, setDevCode] = useState<string | null>(null);
  const [resendAt, setResendAt] = useState(0);
  const [now, setNow] = useState(Date.now());
  const [role, setRole] = useState<RoleId>('asha');
  const [show, setShow] = useState(false);
  const [demoId, setDemoId] = useState('');
  const [pin, setPin] = useState('');
  const wide = typeof window !== 'undefined' && window.innerWidth >= 1024;
  const fb = useRef<{ confirm?: (code: string) => Promise<any>; verifier?: any; auth?: any } | null>(null);

  useEffect(() => {
    get<AuthConfig>('/api/auth/config').then(setCfg, (e) => setCfgErr(e instanceof ApiError && e.offline ? 'Cannot reach the ASHA Vaani server. Check the internet connection.' : String(e.message ?? e)));
    const t = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(t);
  }, []);

  const demoMode = !!(cfg?.dev_mode && cfg.demo_logins && cfg.demo_logins.length);
  // Demo accounts come from the server config (login IDs like ASHA-LKO-017); fall back to the seeded phones.
  const choices = cfg?.demo_logins?.length ? cfg.demo_logins : DEMO.map((d) => ({ login_id: d.phone, label: d.label, role: d.role }));
  const PIN_BY_ROLE: Record<RoleId, string> = { asha: '1111', anm: '2222', admin: '3333' };

  function pickRole(id: RoleId) {
    setRole(id);
    const c = choices.find((x) => x.role === id) ?? choices[0];
    setDemoId(c?.login_id ?? '');
    setPin(PIN_BY_ROLE[id] ?? ''); // the demo PIN is filled in for one-tap Continue; a real deployment never shows this screen
  }

  useEffect(() => {
    if (cfg && !demoId) pickRole(role);
  }, [cfg]); // eslint-disable-line react-hooks/exhaustive-deps

  const valid = cc === '+91' ? /^[6-9]\d{9}$/.test(phone) : /^\d{7,12}$/.test(phone);
  const wait = Math.max(0, Math.ceil((resendAt - now) / 1000));

  async function sendCode() {
    if (!cfg) return;
    setErr(null);
    setBusy(true);
    try {
      if (cfg.provider === 'firebase') {
        if (!cfg.firebase?.apiKey || !cfg.firebase.projectId) throw new Error('Firebase is selected on the server but its web configuration is missing (FIREBASE_WEB_API_KEY / FIREBASE_PROJECT_ID).');
        const { initializeApp, getApps } = await import('firebase/app');
        const { getAuth, RecaptchaVerifier, signInWithPhoneNumber } = await import('firebase/auth');
        const app = getApps()[0] ?? initializeApp(cfg.firebase);
        const a = getAuth(app);
        a.languageCode = lang;
        setCode('');
        fb.current?.verifier?.clear?.();
        const verifier = new RecaptchaVerifier(a, 'recaptcha-box', { size: 'invisible' });
        const res = await signInWithPhoneNumber(a, `${cc}${phone}`, verifier);
        fb.current = { confirm: (c) => res.confirm(c), verifier, auth: a };
      } else {
        const r = await post<{ dev_code?: string; resend_in: number }>('/api/auth/otp/request', { country_code: cc, phone });
        setDevCode(r.dev_code ?? null);
        // Demo accounts (development sign-in): the code is filled in automatically so sign-in is one tap.
        // A real number still needs the code from SMS, and every code is verified on the server.
        setCode(r.dev_code ?? '');
      }
      setResendAt(Date.now() + (cfg.resend_seconds || 30) * 1000);
      setStep('code');
    } catch (e: any) {
      setErr(firebaseMsg(e) ?? e.message ?? String(e));
    } finally {
      setBusy(false);
    }
  }

  async function verify() {
    if (!cfg) return;
    setErr(null);
    setBusy(true);
    try {
      let body: any;
      if (cfg.provider === 'firebase') {
        const cred = await fb.current!.confirm!(code);
        body = { firebase_id_token: await cred.user.getIdToken() };
      } else body = { country_code: cc, phone, code };
      const r = await post<{ access_token: string; refresh_token: string; user: User }>('/api/auth/otp/verify', body);
      auth.set(r);
      if (cfg.provider === 'firebase') await fb.current?.auth?.signOut?.().catch(() => undefined); // our own session takes over
      if (r.user.role && r.user.role !== role) toast(`This account is registered as ${r.user.role.toUpperCase()}. You are signed in with that role.`, 'warn', 6000);
      await afterSignIn(r.user);
    } catch (e: any) {
      setErr(firebaseMsg(e) ?? e.message ?? String(e));
    } finally {
      setBusy(false);
    }
  }

  /** Demo sign-in: fixed demo ID + shared role PIN (demo environment only — the server refuses it in production). */
  async function demoLogin(e: React.FormEvent) {
    e.preventDefault();
    if (!demoId || pin.length < 4) return;
    setErr(null);
    setBusy(true);
    try {
      const r = await post<{ access_token: string; refresh_token: string; user: User }>('/api/auth/demo/login', { login_id: demoId, pin });
      auth.set(r);
      if (r.user.role && r.user.role !== role) toast(`This account is registered as ${r.user.role.toUpperCase()}. You are signed in with that role.`, 'warn', 6000);
      await afterSignIn(r.user);
    } catch (e: any) {
      setErr(e.message ?? String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-h-full bg-wash">
      <div className="mx-auto flex max-w-6xl items-center justify-between px-4 pt-4 sm:px-6">
        <Wordmark />
        <label className="flex items-center gap-2 text-cap">
          <Globe size={16} aria-hidden className="text-ink-mute" />
          <span className="sr-only">Language</span>
          <select className="input !min-h-[38px] !w-auto !py-1" value={lang} onChange={(e) => setLang(e.target.value as Lang, false)} aria-label="Language" data-testid="login-lang">
            {LANGS.map((l) => <option key={l.id} value={l.id}>{l.label}</option>)}
          </select>
        </label>
      </div>
      <div className="mx-auto grid max-w-6xl gap-6 px-4 py-6 sm:px-6 lg:grid-cols-[1.1fr_1fr] lg:items-center lg:py-12">
        {/* Right on desktop, first on mobile: the sign-in card */}
        <div className="card order-1 w-full p-5 sm:p-6 lg:order-2" data-testid="signin-card">
          <h2 className="text-[1.5rem] font-bold">Sign in</h2>
          {cfg?.dev_mode && <p className="text-cap text-ink-mute">Demo accounts with synthetic data</p>}
          <div className="mt-4 grid grid-cols-3 gap-1 rounded-xl bg-wash p-1" role="radiogroup" aria-label="Role">
            {ROLES.map((r) => (
              <button key={r.id} type="button" role="radio" aria-checked={role === r.id} onClick={() => pickRole(r.id)} data-testid={`role-${r.id}`}
                className={`min-h-[40px] rounded-lg px-2 text-cap font-bold ${role === r.id ? 'bg-paper text-brand shadow' : 'text-ink-soft'}`}>{r.label}</button>
            ))}
          </div>
          <p className="mt-1 text-[0.75rem] text-ink-mute">Your access comes from the server account, not from this choice.</p>
          {cfgErr && <Notice tone="error" className="mt-4">{cfgErr}</Notice>}
          {!cfg && !cfgErr && <div className="mt-6"><Spinner label="Connecting…" /></div>}
          {cfg && step === 'phone' && demoMode && (
            <form className="mt-4 space-y-3" onSubmit={demoLogin}>
              <label className="field-label" htmlFor="demo">{tx.userid}</label>
              <select id="demo" className="input" value={demoId} data-testid="demo-account"
                onChange={(e) => { const d = choices.find((x) => x.login_id === e.target.value); setDemoId(e.target.value); if (d) setRole(d.role); }}>
                {choices.filter((d) => d.role === role).map((d) => <option key={d.login_id} value={d.login_id}>{d.login_id} — {d.label}</option>)}
              </select>
              <label className="field-label" htmlFor="pin">{tx.pin}</label>
              <input id="pin" data-testid="demo-pin" className="input text-lead tracking-[0.4em]" inputMode="numeric" autoComplete="off" maxLength={8} value={pin}
                onChange={(e) => setPin(e.target.value.replace(/\D/g, ''))} placeholder="••••" />
              <p className="flex items-center gap-1.5 text-[0.8125rem] text-ink-mute" data-testid="demo-pin-hint">
                <KeyRound size={14} className="shrink-0" aria-hidden /> {tx.hint}
              </p>
              <button className="btn-primary w-full" disabled={pin.length < 4 || busy} data-testid="login-continue-button">
                {busy ? 'Signing in…' : <>{tx.cont} <ArrowRight size={18} /></>}
              </button>
            </form>
          )}
          {cfg && step === 'phone' && !demoMode && (
            <form className="mt-4 space-y-3" onSubmit={(e) => (e.preventDefault(), valid && sendCode())}>
              <label className="field-label" htmlFor="phone">{cfg.dev_mode ? 'User ID (mobile number)' : tx.phone}</label>
              <div className="flex gap-2">
                <select className="input !w-auto" value={cc} onChange={(e) => setCc(e.target.value)} aria-label="Country code">
                  {cfg.country_codes.map((c) => <option key={c.code} value={c.code}>{c.code}</option>)}
                </select>
                <input id="phone" data-testid="login-phone-input" className="input text-lead tracking-wider" inputMode="numeric" autoComplete="tel-national" maxLength={12} value={phone}
                  onChange={(e) => setPhone(e.target.value.replace(/\D/g, ''))} placeholder="98XXXXXXXX" />
              </div>
              {phone.length >= 10 && !valid && <p className="text-cap text-danger">Enter a 10-digit mobile number starting with 6, 7, 8 or 9.</p>}
              <button className="btn-primary w-full" disabled={!valid || busy} data-testid="login-send-button">
                <Phone size={18} /> {busy ? 'Sending…' : tx.send}
              </button>
            </form>
          )}
          {cfg && step === 'code' && (
            <form className="mt-4 space-y-3" onSubmit={(e) => (e.preventDefault(), code.length === 6 && verify())}>
              <p className="text-cap text-ink-mute">{tx.sent.replace('{p}', `${cc} ${phone.slice(0, 2)}••••••${phone.slice(-2)}`)}</p>
              {devCode && (
                <Notice tone="warn">
                  <b>Development sign-in (not for real use):</b> no SMS is sent; this one-time code is only for this number. Code: <code className="text-lead font-bold">{devCode}</code>
                </Notice>
              )}
              <label className="field-label" htmlFor="otp">{tx.code}</label>
              <div className="relative">
                <input id="otp" data-testid="login-otp-input" className="input pr-12 text-center text-title tracking-[0.4em]" type={show ? 'text' : 'password'} inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code}
                  onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))} autoFocus />
                <button type="button" className="absolute right-2 top-1/2 -translate-y-1/2 p-2 text-ink-mute" onClick={() => setShow(!show)} aria-label={show ? 'Hide code' : 'Show code'}>
                  {show ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </div>
              {devCode && code === devCode && <p className="text-cap font-bold text-ok" data-testid="otp-autofilled">{tx.filled}</p>}
              <button className="btn-primary w-full" disabled={code.length !== 6 || busy} data-testid="login-verify-button">
                <KeyRound size={18} /> {busy ? 'Signing in…' : `${tx.verify} · Continue`}
              </button>
              <div className="flex justify-between text-cap">
                <button type="button" className="font-bold text-brand underline" onClick={() => setStep('phone')} data-testid="login-change-number">{tx.change}</button>
                <button type="button" className="font-bold text-brand underline disabled:text-ink-mute disabled:no-underline" disabled={wait > 0 || busy} onClick={sendCode} data-testid="login-resend-button">
                  {wait > 0 ? tx.wait.replace('{s}', String(wait)) : tx.resend}
                </button>
              </div>
            </form>
          )}
          {err && <Notice tone="error" className="mt-3">{err}</Notice>}
          <div id="recaptcha-box" />
          {!demoMode && (
            <p className="mt-5 text-[0.8125rem] text-ink-mute">
              New numbers wait for an administrator to assign a role and villages. Your number is stored encrypted.
            </p>
          )}
        </div>

        {/* Left on desktop: the story */}
        <div className="order-2 lg:order-1">
          <h1 className="text-[2.2rem] font-bold leading-tight text-ink sm:text-[2.8rem]">Care Begins<br />with a <span className="text-brand">Voice.</span></h1>
          <p className="mt-3 max-w-xl text-lead text-ink-soft">Say the visit the way you would tell your ANM. ASHA Vaani turns it into a record, a follow-up and, when the rules say so, a referral. Less paperwork, more care.</p>
          <details className="mt-5 lg:open" open={wide}>
            <summary className="cursor-pointer text-cap font-bold text-brand lg:hidden">See how a spoken visit becomes a record</summary>
            <div className="mt-3 rounded-2xl bg-brand p-5 text-paper shadow-lift" data-testid="login-demo">
              <p className="text-[0.75rem] font-bold uppercase tracking-wide opacity-80">Example · synthetic · rule-based reading</p>
              <div className="mt-3 flex items-start gap-3">
                <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-white/20"><Mic size={22} /></span>
                <p className="text-lead font-bold">“Sunita, eight months, BP 165 by 112, severe headache.”</p>
              </div>
              <div className="mt-4 flex flex-wrap gap-2 text-cap font-bold">
                <span className="rounded-full bg-white/20 px-3 py-1">Name · Sunita</span>
                <span className="rounded-full bg-white/20 px-3 py-1">Month 8</span>
                <span className="rounded-full bg-white/20 px-3 py-1">BP 165/112</span>
                <span className="rounded-full bg-white/20 px-3 py-1">Severe headache</span>
                <span className="rounded-full bg-danger px-3 py-1 text-white">Rule ANC-R1 · Refer today</span>
              </div>
              <p className="mt-3 text-[0.75rem] opacity-80">Illustration only. In the app, the danger-sign rules run on the server and the worker confirms before anything is saved.</p>
            </div>
          </details>
        </div>
      </div>
      <TeamCredit className="pb-6 text-center" />
    </div>
  );
}

function firebaseMsg(e: any): string | null {
  const c: string | undefined = e?.code;
  if (!c?.startsWith('auth/')) return null;
  return (
    {
      'auth/invalid-verification-code': 'Wrong code. Check the SMS and try again.',
      'auth/code-expired': 'The code has expired. Send a new one.',
      'auth/too-many-requests': 'Too many attempts. Please wait and try again later.',
      'auth/invalid-phone-number': 'This phone number is not valid.',
      'auth/quota-exceeded': 'SMS quota reached for this project. Try again later.',
      'auth/captcha-check-failed': 'Security check failed. Reload the page and try again.',
      'auth/network-request-failed': 'No internet connection.',
    }[c] ?? `Sign-in failed (${c}).`
  );
}

export function Pending() {
  const user = useStore((s) => s.user)!;
  return (
    <div className="flex min-h-full flex-col items-center justify-center bg-wash px-4">
      <div className="card w-full max-w-md p-6">
        <Wordmark />
        <h1 className="h2 mt-6">Waiting for approval</h1>
        <p className="mt-2">
          Signed in as {user.phone_masked}. An administrator must assign your role and villages before you can see records. Ask your ANM or block administrator to approve
          this number.
        </p>
        <div className="mt-4 flex gap-2">
          <button className="btn-primary" onClick={async () => afterSignIn(await get<User>('/api/auth/me'))}>Check again</button>
          <button className="btn-ghost" onClick={() => import('../store').then((m) => m.signOut())}>Sign out</button>
        </div>
      </div>
      <TeamCredit className="mt-6 text-center" />
    </div>
  );
}
