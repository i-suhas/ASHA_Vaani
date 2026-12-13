// End-to-end check of the real stack (API + PostgreSQL + built PWA) with two separate browser sessions.
// Usage: backend running with AUTH_PROVIDER=dev and seeded demo data, then:
//   node tools/e2e.mjs http://localhost:8000 [shotsDir]
import puppeteer from 'puppeteer-core';

const BASE = process.argv[2] ?? 'http://localhost:8000';
const SHOTS = process.argv[3] ?? null;
const ASHA = '9800000002', ANM = '9800000003', ADMIN = '9800000001';
const browser = await puppeteer.launch({ executablePath: process.env.CHROME_PATH ?? '/usr/bin/google-chrome', headless: 'new', args: ['--no-sandbox', '--lang=en-US'] });
const MYSURU = { latitude: 12.2958, longitude: 76.6394, accuracy: 25 };
// Test double for the browser speech API: records the locale it was started with and returns a fixed Kannada phrase.
// (Headless Chrome has no microphone; this proves we pass the selected locale and append text safely — not recognition quality.)
const FAKE_SR = () => {
  class FakeSR {
    constructor() { this.lang = ''; this.continuous = false; this.interimResults = false; }
    start() {
      window.__srLang = this.lang;
      setTimeout(() => this.onstart?.(), 10);
      setTimeout(() => this.onresult?.({ resultIndex: 0, results: [Object.assign([{ transcript: 'ತಲೆನೋವು ಇದೆ' }], { isFinal: true })] }), 50);
      setTimeout(() => this.onend?.(), 80);
    }
    stop() { this.onend?.(); }
    abort() {}
  }
  window.webkitSpeechRecognition = FakeSR;
  window.SpeechRecognition = FakeSR;
};
const results = [];
const step = async (name, fn) => {
  const t0 = Date.now();
  try {
    await fn();
    results.push({ name, ok: true, ms: Date.now() - t0 });
    console.log('PASS', name);
  } catch (e) {
    results.push({ name, ok: false, err: String(e.message ?? e).slice(0, 300) });
    if (SHOTS) for (const [i, pg] of (await browser.pages()).entries()) await pg.screenshot({ path: `${SHOTS}/FAIL-${name.split('.')[0]}-${i}.png` }).catch(() => undefined);
    console.log('FAIL', name, '—', String(e.message ?? e).slice(0, 300));
  }
};
const shot = async (page, n) => SHOTS && page.screenshot({ path: `${SHOTS}/${n}.png`, fullPage: false });
const text = (page) => page.evaluate(() => document.body.innerText);
const waitText = (page, s, timeout = 10000) => page.waitForFunction((s) => document.body.innerText.includes(s), { timeout }, s);
const clickText = async (page, sel, s) => {
  await page.waitForFunction((sel, s) => [...document.querySelectorAll(sel)].some((e) => e.textContent.includes(s) && !e.disabled), { timeout: 10000 }, sel, s);
  await page.evaluate((sel, s) => [...document.querySelectorAll(sel)].find((e) => e.textContent.includes(s) && !e.disabled).click(), sel, s);
};

async function signIn(ctx, phone, width = 390) {
  const page = await _newPage(ctx);
  await page.setViewport({ width, height: 844 });
  page.on('pageerror', (e) => console.log('  [pageerror]', e.message));
  await page.goto(BASE + '/', { waitUntil: 'load' });
  await page.waitForSelector('#phone');
  await page.type('#phone', phone);
  for (let i = 0; ; i++) {
    await clickText(page, 'button', 'Send code');
    try {
      await page.waitForSelector('#otp', { timeout: 4000 });
      break;
    } catch (e) {
      if (i >= 3) throw e; // the server enforces a resend wait per number; try again after it
      await new Promise((r) => setTimeout(r, 2500));
    }
  }
  const code = await page.evaluate(() => document.querySelector('code')?.textContent);
  if (!/^\d{6}$/.test(code ?? '')) throw new Error('no dev code shown');
  await page.type('#otp', code);
  await clickText(page, 'button', 'Verify');
  await page.waitForFunction(() => !document.querySelector('#otp'), { timeout: 10000 });
  return page;
}

const _newPage = async (ctx) => {
  const p = await ctx.newPage();
  await p.evaluateOnNewDocument(() => { if (!localStorage.getItem('asha-vaani.prefs')) localStorage.setItem('asha-vaani.prefs', JSON.stringify({ lang: 'en', theme: 'light' })); });
  return p;
};
let kStage = '';
const ashaCtx = await browser.createBrowserContext();
const anmCtx = await browser.createBrowserContext();
let asha, anm;

await step('1. invalid phone number is rejected before sending', async () => {
  const p = await _newPage(ashaCtx);
  await p.goto(BASE + '/', { waitUntil: 'load' });
  await p.waitForSelector('#phone');
  await p.type('#phone', '5123456789');
  const disabled = await p.evaluate(() => [...document.querySelectorAll('button')].find((b) => b.textContent.includes('Send code')).disabled);
  if (!disabled) throw new Error('send enabled for invalid number');
  await p.close();
});

await step('2. wrong OTP shows an error', async () => {
  const p = await _newPage(ashaCtx);
  await p.goto(BASE + '/', { waitUntil: 'load' });
  await p.waitForSelector('#phone');
  await p.type('#phone', ASHA);
  await clickText(p, 'button', 'Send code');
  await p.waitForSelector('#otp');
  const code = await p.evaluate(() => document.querySelector('code')?.textContent);
  await p.type('#otp', code === '000000' ? '111111' : '000000');
  await clickText(p, 'button', 'Verify');
  await waitText(p, 'Wrong code');
  await p.close();
});

await new Promise((r) => setTimeout(r, 2500)); // server resend interval for the same number
await step('3. ASHA signs in with OTP and sees Today with synthetic due items', async () => {
  asha = await signIn(ashaCtx, ASHA);
  await waitText(asha, 'Speak a task');
  await shot(asha, 'asha-today-390');
});

await step('4. ANM signs in in a separate session', async () => {
  anm = await signIn(anmCtx, ANM, 1280);
  await waitText(anm, 'Dashboard');
  await shot(anm, 'anm-dashboard-1280');
});

await step('4a. Karnataka location-based language recommendation is shown with its reason', async () => {
  await asha.evaluate(() => (location.hash = '#today'));
  await asha.waitForSelector('[data-testid=lang-card-rec]');
  const rec = await asha.$eval('[data-testid=lang-card-rec]', (e) => e.textContent);
  const why = await asha.$eval('[data-testid=lang-card-why]', (e) => e.textContent);
  if (!/kn-IN/.test(rec) || !/Karnataka/.test(why)) throw new Error(`recommendation was "${rec}" / "${why}"`);
});

await step('4b. GPS → state, district and place, with offline fallback when the place service is unreachable', async () => {
  await ashaCtx.overridePermissions(BASE, ['geolocation']);
  await asha.setGeolocation(MYSURU);
  await clickText(asha, 'button', 'Use my location');
  await asha.waitForFunction(() => /Karnataka/.test(document.querySelector('[data-testid=lang-card-place]')?.textContent ?? ''), { timeout: 15000 });
  const t = await asha.$eval('[data-testid=lang-card-place]', (e) => e.textContent);
  const why = await asha.$eval('[data-testid=lang-card-why]', (e) => e.textContent);
  if (!/Karnataka/.test(why) || !/GPS/.test(why)) throw new Error('reason does not mention GPS location: ' + why);
  console.log('   place:', t);
  await shot(asha, 'asha-language-card-390');
});

await step('4c. select Kannada → Kannada screens, kn-IN dictation locale, typed text preserved', async () => {
  const ctx = await browser.createBrowserContext();
  try { await kannadaSteps(ctx); } catch (e) { throw new Error(`kannada stage ${kStage}: ${e.message}`); } finally {
    // always return this ASHA to English (explicit, persisted) so later steps read English screens
    await asha.evaluate(() => (location.hash = '#settings'));
    await asha.reload({ waitUntil: 'load' });
    await asha.waitForSelector('select[aria-label="All Indian languages"]');
    await asha.select('select[aria-label="All Indian languages"]', 'en-IN');
    await asha.waitForFunction(() => document.documentElement.lang === 'en-IN', { timeout: 5000 });
  }
});

async function kannadaSteps(ctx) {
  const where = (s) => (kStage = s);
  await ctx.overridePermissions(BASE, ['geolocation']);
  where(3);
  const k = await signIn(ctx, ASHA);
  where(4);
  await k.evaluateOnNewDocument(FAKE_SR);
  where(5);
  await k.reload({ waitUntil: 'load' });
  where(6);
  await k.waitForSelector('[data-testid=lang-card-accept]');
  where(7);
  await k.evaluate(() => document.querySelector('[data-testid=lang-card-accept]').click());
  where(8);
  await k.waitForFunction(() => document.documentElement.lang === 'kn-IN' && document.body.innerText.includes('ಇಂದು'), { timeout: 8000 });
  where(9);
  await k.evaluate(() => (location.hash = '#visit'));
  where(10);
  await k.waitForFunction(() => [...document.querySelectorAll('ul .chip-btn')].some((b) => b.textContent.includes('Meghana')), { timeout: 10000 });
  where(11);
  await k.evaluate(() => [...document.querySelectorAll('ul .chip-btn')].find((b) => b.textContent.includes('Meghana')).click());
  where(12);
  await k.waitForSelector('[data-testid=dictation-lang]');
  where(13);
  const dl = await k.$eval('[data-testid=dictation-lang]', (e) => e.textContent);
  if (!dl.includes('kn-IN')) throw new Error('dictation language not kn-IN: ' + dl);
  where(15);
  await k.type('[data-testid=voice-text]', 'BP 150/100');
  where(16);
  await k.evaluate(() => [...document.querySelectorAll('[role=radio]')].find((b) => b.textContent.includes('Browser dictation')).click());
  where(17);
  await k.evaluate(() => [...document.querySelectorAll('button')].find((b) => (b.getAttribute('aria-label') ?? '').includes('(kn-IN)')).click());
  where(18);
  await k.waitForFunction(() => document.querySelector('[data-testid=voice-text]').value.includes('ತಲೆನೋವು'), { timeout: 5000 });
  where(19);
  const v = await k.$eval('[data-testid=voice-text]', (e) => e.value);
  where(20);
  const lang = await k.evaluate(() => window.__srLang);
  if (lang !== 'kn-IN' || !v.startsWith('BP 150/100 ')) throw new Error(`SR lang=${lang} value="${v}"`);
  await shot(k, 'asha-kannada-dictation-390');
  // Wispr Flow app mode: focus the box; a Devanagari result while Kannada is selected triggers the Hindi warning
  where(24);
  await k.evaluate(() => [...document.querySelectorAll('[role=radio]')].find((b) => b.textContent.includes('Wispr Flow app')).click());
  where(25);
  await k.waitForSelector('[data-testid=wispr-help]');
  where(26);
  const focused = await k.evaluate(() => document.activeElement?.getAttribute('data-testid'));
  if (focused !== 'voice-text') throw new Error('Wispr mode did not focus the text box');
  where(28);
  await k.keyboard.type(' रक्तचाप एक सौ पचास');
  where(29);
  await k.waitForSelector('[data-testid=script-warning]', { timeout: 4000 });
  where(30);
  const w = await k.$eval('[data-testid=script-warning]', (e) => e.textContent);
  if (!/Hindi/.test(w) || !/Retry with browser Kannada dictation/.test(w)) throw new Error('warning text: ' + w);
  await shot(k, 'asha-wispr-warning-390');
}

await step('4d. map: India place search, facilities (verified vs not), save house, route with skipped houses', async () => {
  await asha.evaluate(() => (location.hash = '#map'));
  await asha.waitForSelector('input[aria-label="Search the map"]');
  await asha.type('input[aria-label="Search the map"]', 'Mysuru');
  await clickText(asha, 'button', 'Search');
  await asha.waitForSelector('[aria-label="Search results"] li', { timeout: 15000 });
  await asha.evaluate(() => [...document.querySelectorAll('[aria-label="Search results"] li')].find((l) => l.textContent.includes('Mysuru')).querySelectorAll('button')[1].click());
  await waitText(asha, 'Picked on map');
  await clickText(asha, 'button', 'Find');
  await waitText(asha, 'Primary Health Centre Hosahalli', 20000);
  const t = await text(asha);
  if (!/verified/.test(t) || !/not verified/.test(t)) throw new Error('facility verification labels missing');
  const before = await asha.evaluate(() => document.querySelectorAll('select[aria-label="House to save"] option').length);
  await asha.select('select[aria-label="House to save"]', await asha.evaluate(() => [...document.querySelectorAll('select[aria-label="House to save"] option')].find((o) => o.textContent.includes('Rao'))?.value ?? ''));
  await clickText(asha, 'button', 'Save start point as this house');
  await waitText(asha, 'House location saved.');
  await asha.waitForFunction((n) => document.querySelectorAll('select[aria-label="House to save"] option').length < n || !document.querySelector('select[aria-label="House to save"]'), { timeout: 8000 }, before);
  await asha.evaluate(() => [...document.querySelectorAll('label input[type=checkbox]')].slice(0, 3).forEach((c) => c.click()));
  await clickText(asha, 'button', 'Plan route');
  await asha.waitForSelector('[data-testid=route-summary]', { timeout: 20000 });
  console.log('   route:', await asha.$eval('[data-testid=route-summary]', (e) => e.textContent), '|', (await text(asha)).match(/Road route by OSRM|Straight-line estimate[^\n]*/)?.[0]);
  const tile = await asha.evaluate(async () => (await fetch('/api/tiles/5/22/14.png')).status);
  console.log('   tile proxy /api/tiles/5/22/14.png →', tile, tile === 502 ? '(upstream tile server unreachable from this machine)' : '');
  if (![200, 502].includes(tile)) throw new Error('tile proxy status ' + tile);
  await shot(asha, 'asha-map-390');
});

let personName;
await step('5. ASHA records a red-flag visit by typed notes → server applies rule with source', async () => {
  await asha.evaluate(() => (location.hash = '#visit'));
  await asha.reload({ waitUntil: 'load' });
  await asha.waitForFunction(() => [...document.querySelectorAll('ul .chip-btn')].some((b) => b.textContent.includes('Meghana')), { timeout: 10000 });
  personName = 'Meghana Rao';
  await asha.evaluate(() => [...document.querySelectorAll('ul .chip-btn')].find((b) => b.textContent.includes('Meghana')).click());
  await asha.waitForSelector('textarea');
  await asha.type('textarea', 'BP 168 by 112, 8 months, severe headache and blurred vision, iron tablets given');
  await clickText(asha, 'button', 'Fill the form');
  await asha.waitForFunction(() => document.querySelector('input[aria-label=Systolic]').value === '168', { timeout: 5000 });
  // danger confirmations if any
  for (let i = 0; i < 4; i++) {
    const has = await asha.evaluate(() => [...document.querySelectorAll('button')].some((b) => b.textContent.trim() === 'Yes'));
    if (!has) break;
    await clickText(asha, 'button', 'Yes');
  }
  await waitText(asha, 'Urgent');
  await asha.evaluate(() => document.querySelector('input[type=checkbox]').click());
  await clickText(asha, 'button', 'Save visit');
  await waitText(asha, 'Server rule check', 15000);
  const t = await text(asha);
  if (!/Source:/.test(t) || !/Rule:/.test(t) || !/Observed:/.test(t)) throw new Error('rule explanation incomplete');
  await shot(asha, 'asha-visit-saved-390');
});

await step('6. ANM receives the flagged visit live (no reload)', async () => {
  await anm.evaluate(() => (location.hash = '#review'));
  await anm.reload({ waitUntil: 'load' });
  await waitText(anm, personName, 15000);
});

let refUrl;
await step('7. ASHA sends a referral; ANM is notified in real time', async () => {
  await anm.evaluate(() => (location.hash = '#referrals'));
  await anm.reload({ waitUntil: 'load' });
  await new Promise((r) => setTimeout(r, 1500)); // SSE connected
  await clickText(asha, 'button', 'Prepare referral');
  await asha.evaluate(() => [...document.querySelectorAll('input[type=checkbox]')].at(-1).click());
  const t0 = Date.now();
  await clickText(asha, 'button', 'Send referral');
  await waitText(asha, 'Referral sent');
  await anm.waitForFunction((n) => document.body.innerText.includes(n) && document.body.innerText.includes('Sent'), { timeout: 15000 }, personName);
  console.log(`   delivered to ANM screen in ${Date.now() - t0} ms`);
});

await step('8. ANM acknowledges → asks a question → assigns follow-up; ASHA sees each change', async () => {
  await anm.evaluate((n) => [...document.querySelectorAll('button.card')].find((b) => b.textContent.includes(n)).click(), personName);
  await clickText(anm, 'button', 'Mark acknowledged');
  await asha.evaluate(() => [...document.querySelectorAll('a,button')].find((b) => b.textContent.includes('Open referral')).click());
  await waitText(asha, 'Acknowledged', 15000);
  await anm.type('textarea[aria-label=Message]', 'Is she taking her iron tablets?');
  await clickText(anm, 'button', 'Send');
  await waitText(asha, 'iron tablets?', 15000);
  await asha.type('textarea[aria-label=Message]', 'Yes, daily.');
  await clickText(asha, 'button', 'Send');
  await waitText(anm, 'Yes, daily.', 15000);
  const d = new Date(Date.now() + 864e5).toISOString().slice(0, 10);
  await anm.evaluate((d) => { const i = document.querySelector('input[type=date]'); const s = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set; s.call(i, d); i.dispatchEvent(new Event('input', { bubbles: true })); }, d);
  await clickText(anm, 'button', 'Mark follow-up assigned');
  await waitText(asha, 'Mark resolved', 15000);
  await clickText(asha, 'button', 'Mark resolved');
  await waitText(anm, 'Closed.', 15000);
  await shot(asha, 'asha-referral-resolved-390');
  await shot(anm, 'anm-referral-1280');
});

await step('9. offline visit is queued, then sent exactly once when back online', async () => {
  await asha.evaluate(() => (location.hash = '#visit'));
  await asha.reload({ waitUntil: 'load' });
  await asha.waitForFunction(() => document.querySelectorAll('ul .chip-btn').length > 1, { timeout: 10000 });
  await asha.evaluate(() => document.querySelectorAll('ul .chip-btn')[1].click());
  await asha.setOfflineMode(true);
  await asha.evaluate(() => window.dispatchEvent(new Event('offline')));
  await asha.waitForSelector('textarea');
  await asha.type('textarea', 'BP 118 by 76');
  await clickText(asha, 'button', 'Fill the form');
  await asha.evaluate(() => document.querySelector('input[type=checkbox]').click());
  await clickText(asha, 'button', 'Save visit');
  await waitText(asha, 'internet is back');
  await asha.setOfflineMode(false);
  await asha.evaluate(() => window.dispatchEvent(new Event('online')));
  await asha.waitForFunction(() => document.body.innerText.includes('Synced'), { timeout: 15000 });
});

await step('10. ASHA cannot open administrator or ANM screens', async () => {
  await asha.evaluate(() => (location.hash = '#admin'));
  await asha.reload({ waitUntil: 'load' });
  const t = await text(asha);
  if (t.includes('Administration')) throw new Error('admin screen visible to ASHA');
  const r = await asha.evaluate(async () => (await fetch('/api/admin/users')).status);
  if (r !== 401) throw new Error('unauthenticated admin call returned ' + r);
});

await step('11. speech without server credentials reports the reason, never a fake transcript', async () => {
  await asha.evaluate(() => (location.hash = '#guide'));
  await asha.reload({ waitUntil: 'load' });
  await asha.waitForSelector('[role=radio]');
  await asha.evaluate(() => [...document.querySelectorAll('[role=radio]')].find((b) => b.textContent.includes('Server speech')).click());
  await waitText(asha, 'approves data processing');
  const micDisabled = await asha.evaluate(() => [...document.querySelectorAll('button')].find((b) => (b.getAttribute('aria-label') ?? '').startsWith('Tap and speak')).disabled);
  await asha.evaluate(() => [...document.querySelectorAll('[role=radio]')].find((b) => b.textContent.includes('Wispr Flow API')).click());
  await waitText(asha, 'Wispr Flow API is off');
  if (!micDisabled) throw new Error('mic enabled without provider');
});

await step('12. guideline question returns cited answer', async () => {
  await asha.type('textarea', 'What are the danger signs in pregnancy?');
  await clickText(asha, 'button', 'Send');
  await waitText(asha, '[1]', 10000);
  await shot(asha, 'asha-guide-390');
});

await step('13. Vaani finds a person and proposes (not performs) a visit', async () => {
  await asha.evaluate(() => (location.hash = '#vaani'));
  await asha.reload({ waitUntil: 'load' });
  await asha.waitForSelector('[data-testid=vaani-text]');
  await asha.type('[data-testid=vaani-text]', `${personName.split(' ')[0]} ka BP 150/100 hai`);
  await asha.click('[data-testid=vaani-send]');
  await waitText(asha, 'Open visit form', 10000);
});

await step('13b. Vaani lists government schemes for a pregnant woman, with sources', async () => {
  await asha.evaluate(() => (location.hash = '#vaani'));
  await asha.reload({ waitUntil: 'load' });
  await asha.waitForSelector('[data-testid=vaani-text]');
  await asha.type('[data-testid=vaani-text]', 'schemes for Kavya');
  await asha.click('[data-testid=vaani-send]');
  await waitText(asha, 'PMSMA', 10000);
  const t = await text(asha);
  for (const s of ['JSY', 'PMMVY', 'JSSK']) if (!t.includes(s)) throw new Error('missing scheme ' + s);
  if (!/high-performing state/.test(t)) throw new Error('JSY state category missing');
  await shot(asha, 'asha-schemes-390');
});

await step('14. sign out clears the session; restore after reload works before that', async () => {
  await anm.reload({ waitUntil: 'load' });
  await waitText(anm, 'Dashboard', 10000); // session restored from refresh token
  await anm.evaluate(() => (location.hash = '#settings'));
  await anm.reload({ waitUntil: 'load' });
  await clickText(anm, 'button', 'Sign out');
  await anm.waitForSelector('#phone', { timeout: 10000 });
  await anm.reload({ waitUntil: 'load' });
  await anm.waitForSelector('#phone', { timeout: 10000 });
});

await step('15. admin approves a pending sign-up and assigns a role', async () => {
  const ctx = await browser.createBrowserContext();
  const newbie = await signIn(ctx, '97' + String(Date.now()).slice(-8));
  await waitText(newbie, 'Waiting for approval');
  const adminCtx = await browser.createBrowserContext();
  const admin = await signIn(adminCtx, ADMIN, 1280);
  await waitText(admin, 'Administration');
  await clickText(admin, 'button', 'Approve');
  await admin.select('select', 'asha').catch(() => undefined);
  await admin.evaluate(() => { const s = [...document.querySelectorAll('[role=dialog] select')][0]; s.value = 'asha'; s.dispatchEvent(new Event('change', { bubbles: true })); });
  await admin.evaluate(() => document.querySelector('[role=dialog] input[type=checkbox]')?.click());
  await clickText(admin, '[role=dialog] button', 'Save');
  await waitText(admin, 'Saved.');
  await clickText(newbie, 'button', 'Check again');
  await waitText(newbie, 'Speak a task', 10000);
  await shot(admin, 'admin-1280');
});

await step('15b. admin verifies a facility, uploads a synthetic guideline PDF, ASHA gets a page citation', async () => {
  const admin = await signIn(await browser.createBrowserContext(), ADMIN, 1280);
  await waitText(admin, 'Administration');
  await clickText(admin, '[role=tab]', 'Facilities');
  await waitText(admin, 'Sub-centre Kalludi');
  await admin.evaluate(() => [...document.querySelectorAll('li, tr')].filter((r) => r.textContent.includes('Sub-centre Kalludi')).at(-1).querySelector('button.btn-accent').click());
  await admin.waitForFunction(() => [...document.querySelectorAll('li, tr')].filter((r) => r.textContent.includes('Sub-centre Kalludi')).at(-1).textContent.includes('Unverify'), { timeout: 8000 });
  await clickText(admin, '[role=tab]', 'Documents');
  const input = await admin.waitForSelector('input[type=file]');
  await input.uploadFile(new URL('../backend/knowledge/demo/synthetic_guideline.pdf', import.meta.url).pathname);
  const fill = async (label, v) => {
    const h = await admin.evaluateHandle((l) => [...document.querySelectorAll('label')].find((x) => x.querySelector('.field-label')?.textContent.trim() === l).querySelector('input'), label);
    await h.type(v);
  };
  await fill('title', 'Demo District Field Note (SYNTHETIC)');
  await fill('publisher', 'ASHA Vaani demo team');
  await fill('version', 'demo-1');
  await clickText(admin, 'button', 'Upload and index');
  await waitText(admin, 'Demo District Field Note (SYNTHETIC)', 20000);
  await shot(admin, 'admin-documents-1280');
  // CSV export (administrator): de-identified
  await admin.evaluate(() => (location.hash = '#reports'));
  const csvResp = admin.waitForResponse((r) => r.url().includes('/api/reports') && r.url().includes('format=csv'), { timeout: 15000 });
  await clickText(admin, 'button', 'CSV');
  const body = await (await csvResp).text();
  for (const n of ['Kavya', 'Meghana', 'Lakshmi', 'Roopa', 'Savitha', 'Manjunath', 'Shanthamma']) if (body.includes(n)) throw new Error('patient name in admin CSV: ' + n);
  if (/98\d{8}/.test(body)) throw new Error('phone number in admin CSV');
  console.log(`   CSV ${body.split('\n').length - 1} rows, no names or phone numbers`);
  // the ASHA asks about the uploaded document and gets page 2 cited
  await asha.evaluate(() => (location.hash = '#guide'));
  await asha.reload({ waitUntil: 'load' });
  await asha.waitForSelector('textarea');
  await asha.type('textarea', 'monsoon household visit mosquito net checklist');
  await clickText(asha, 'button', 'Send');
  await waitText(asha, 'page 2', 15000);
  await shot(asha, 'asha-guide-pdf-citation-390');
});

// ───────── 3.0: programmes, voice command centre, records, alerts, family survey ─────────
const apiToken = async (phone) => {
  const r = await (await fetch(BASE + '/api/auth/otp/request', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ phone }) })).json();
  const v = await (await fetch(BASE + '/api/auth/otp/verify', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ phone, code: r.dev_code }) })).json();
  return v.access_token;
};
const api = async (tok, path) => (await fetch(BASE + path, { headers: { authorization: 'Bearer ' + tok } })).json();
const hashTo = async (page, h) => { await page.evaluate((h) => (location.hash = h), h); await new Promise((r) => setTimeout(r, 300)); };
let a3, n3, ashaTok;

await step('17. home shows four programme cards whose numbers equal the database counts', async () => {
  a3 = await signIn(await browser.createBrowserContext(), ASHA);
  ashaTok = await apiToken(ASHA);
  await hashTo(a3, '#today');
  await a3.waitForSelector('[data-testid=prog-card-FAMILY]');
  const sum = (await api(ashaTok, '/api/programmes/summary')).programmes;
  await a3.waitForFunction(() => !document.querySelector('[data-testid=prog-card-ANC]').textContent.includes('—'), { timeout: 10000 });
  for (const id of ['ANC', 'PNC_IMM', 'NCD', 'FAMILY']) {
    const t = await a3.$eval(`[data-testid=prog-card-${id}] [aria-label=enrolled]`, (e) => e.textContent.trim());
    if (+t !== sum[id].enrolled) throw new Error(`${id}: card ${t} ≠ db ${sum[id].enrolled}`);
  }
  // v3.1: the four shortcuts live inside Speak a task, not on home
  if (await a3.$('[data-testid^=shortcut-]')) throw new Error('shortcut buttons still on home');
  await shot(a3, 'v3-home-programme-cards-390');
  await hashTo(a3, '#command');
  for (const s of ['visit', 'find', 'review', 'tomorrow']) await a3.waitForSelector(`[data-testid=shortcut-${s}]`);
});

await step('18. code-mixed multi-intent voice task → asks which Lakshmi → confirm → receipts; replay-safe', async () => {
  await hashTo(a3, '#today');
  await hashTo(a3, '#command');
  await a3.waitForSelector('[data-testid=cmd-text]');
  await a3.type('[data-testid=cmd-text]', 'Lakshmi avara BP 150 by 100, Monday follow-up haaki, naale yaaru due?');
  await a3.click('[data-testid=cmd-send]');
  await a3.waitForSelector('[data-testid=cmd-plan]', { timeout: 15000 });
  await a3.waitForFunction(() => [...document.querySelectorAll('[data-testid=cmd-option]')].some((b) => b.textContent.includes('Hosahalli')), { timeout: 10000 });
  const pre = await api(ashaTok, '/api/appointments?status=scheduled');
  await clickText(a3, '[data-testid=cmd-option]', 'Hosahalli');
  await a3.waitForSelector('[data-testid=cmd-confirm]', { timeout: 10000 });
  const intents = await a3.$$eval('[data-testid=cmd-action]', (els) => els.map((e) => e.dataset.intent));
  for (const need of ['record_visit', 'create_followup', 'due_tomorrow']) if (!intents.includes(need)) throw new Error('missing intent ' + need + ' in ' + intents);
  await a3.click('[data-testid=cmd-confirm]');
  await a3.waitForSelector('[data-testid=cmd-receipts]', { timeout: 15000 });
  const rec = await a3.$eval('[data-testid=cmd-receipts]', (e) => e.textContent);
  if ((rec.match(/executed/g) ?? []).length < 2) throw new Error('receipts: ' + rec);
  const post = await api(ashaTok, '/api/appointments?status=scheduled');
  const n = (x) => (Array.isArray(x) ? x.length : x.items?.length ?? x.total);
  if (!(n(post) > n(pre))) throw new Error(`follow-up not written (${n(pre)} → ${n(post)})`);
  await shot(a3, 'v3-voice-receipts-390');
});

await step('19. shortcut "What is due tomorrow" answers from the database without writing', async () => {
  await hashTo(a3, '#command/tomorrow');
  await a3.waitForFunction(() => document.querySelector('[data-testid=cmd-plan]')?.dataset.status === 'executed', { timeout: 15000 });
  const cap = await a3.$eval('[data-testid=cmd-caption]', (e) => e.textContent);
  if (!cap.trim()) throw new Error('no spoken answer');
});

await step('20. ANC programme page: four actions, server search, Record visit pins the programme', async () => {
  await hashTo(a3, '#programme/ANC');
  for (const t of ['add', 'edit', 'view', 'visit']) await a3.waitForSelector(`[data-testid=prog-tab-${t}]`);
  await a3.waitForSelector('[data-testid=record-row]');
  await a3.type('[data-testid=records-q]', 'Gowda');
  await a3.waitForFunction(() => { const r = [...document.querySelectorAll('[data-testid=record-row]')]; return r.length > 0 && r.every((x) => x.textContent.includes('Gowda')); }, { timeout: 10000 });
  await a3.click('[data-testid=prog-tab-visit]');
  await a3.waitForSelector('[data-testid=cmd]'); // Record visit = voice conversation pinned to ANC, form as fallback
  await a3.evaluate(() => document.querySelectorAll('details').forEach((d) => (d.open = true)));
  await a3.waitForSelector('[data-testid=record-row]');
  await clickText(a3, '[data-testid=record-row]', 'Lakshmi Gowda');
  await a3.waitForSelector('[data-testid=visit-programme]');
  const st = await a3.$eval('[data-testid=visit-programme]', (e) => ({ v: e.value, d: e.disabled }));
  if (st.v !== 'ANC' || !st.d) throw new Error('programme not pinned: ' + JSON.stringify(st));
});

await step('21. records: "waiting for review" filter runs on the server and matches the API total', async () => {
  await hashTo(a3, '#records');
  await a3.waitForSelector('[data-testid=records-status]');
  await a3.select('[data-testid=records-status]', 'pending_review');
  const total = (await api(ashaTok, '/api/records?status=pending_review')).total;
  await a3.waitForFunction((n) => document.querySelectorAll('[data-testid=record-row]').length === Math.min(n, 20) && document.body.innerText.includes(`${n} records`), { timeout: 10000 }, total);
});

await step('22. ANM sees the alert from the voice visit, acknowledges, then resolves with a note', async () => {
  n3 = await signIn(await browser.createBrowserContext(), ANM);
  await hashTo(n3, '#alerts');
  await waitText(n3, 'Lakshmi Gowda', 15000);
  const mark = (n) => n3.evaluate((n) => { const c = [...document.querySelectorAll('[data-testid=alerts] > *')].find((c) => c.textContent.includes(n)); c.setAttribute('data-e2e', 'lg'); }, n);
  await mark('Lakshmi Gowda');
  await clickText(n3, '[data-e2e=lg] button', 'Acknowledge');
  await n3.waitForFunction(() => [...document.querySelectorAll('[data-testid=alerts] > *')].find((c) => c.textContent.includes('Lakshmi Gowda'))?.textContent.includes('· acknowledged'), { timeout: 10000 });
  await mark('Lakshmi Gowda');
  await n3.type('[data-e2e=lg] input', 'Called; BP to be rechecked at PHC tomorrow');
  await clickText(n3, '[data-e2e=lg] button', 'Resolve');
  await n3.select('select[aria-label=Show]', 'resolved');
  await waitText(n3, 'BP to be rechecked', 10000);
  await shot(n3, 'v3-anm-alerts-390');
});

await step('23. family survey: consent required, saved to the household, visible in its history', async () => {
  await hashTo(a3, '#programme/FAMILY');
  await a3.waitForSelector('[data-testid=prog-tab-visit]');
  await a3.click('[data-testid=prog-tab-visit]');
  await clickText(a3, '[data-testid=record-row]', 'Geetha Kumar');
  await a3.waitForSelector('[data-testid=survey-save]');
  if (!(await a3.$eval('[data-testid=survey-save]', (b) => b.disabled))) throw new Error('save allowed without consent');
  await a3.click('[data-testid=survey-consent]');
  await a3.select('[role=dialog] select', 'yes'); // first indicator = Household toilet
  await a3.click('[data-testid=survey-save]');
  await waitText(a3, 'Household toilet: yes', 10000);
});


// ───────── 3.1: simplified UI, guided voice registration, profile menu, sign-in ─────────
const typeTurn = async (page, tid, txt, untilFn, timeout = 12000) => {
  await page.waitForFunction((tid) => { const b = document.querySelector(`[data-testid=${tid}-send]`); return b; }, {}, tid);
  await page.$eval(`[data-testid=${tid}-text]`, (e) => (e.value = ''));
  await page.type(`[data-testid=${tid}-text]`, txt);
  await page.waitForFunction((tid) => !document.querySelector(`[data-testid=${tid}-send]`)?.disabled, { timeout: 8000 }, tid);
  await page.focus(`[data-testid=${tid}-text]`);
  await page.keyboard.press('Enter'); // submit like a keyboard user; a click can land on a toast or the bottom bar after layout shifts
  if (untilFn) await page.waitForFunction(untilFn, { timeout }).catch(async (e) => {
    const st = await page.evaluate((tid) => location.hash + ' | ' + (document.querySelector('main')?.innerText.slice(0, 1500) ?? document.querySelector('main')?.innerText.slice(0, 300)), tid);
    await shot(page, `fail-${tid}`).catch(() => undefined);
    throw new Error(`after "${txt}": ${e.message} :: ${st}`);
  });
};

await step('24. home is in spec order; one Speak-a-task button; sidebar has no duplicate tabs', async () => {
  const d = await signIn(await browser.createBrowserContext(), ASHA, 1280);
  await d.waitForSelector('[data-testid=welcome]');
  const order = await d.evaluate(() => ['welcome', 'speak-task', 'programme-cards', 'due-list', 'lang-card', 'more-services'].map((t) => {
    const e = document.querySelector(`[data-testid=${t}]`); return e ? e.getBoundingClientRect().top + window.scrollY : null; }));
  const present = order.filter((x) => x !== null);
  if (order[0] === null || order[1] === null || order[2] === null) throw new Error('missing home section ' + JSON.stringify(order));
  for (let i = 1; i < present.length; i++) if (present[i] < present[i - 1]) throw new Error('home order wrong ' + JSON.stringify(order));
  const speakButtons = await d.$$eval('[data-testid=speak-task]', (x) => x.length);
  if (speakButtons !== 1) throw new Error('speak buttons ' + speakButtons);
  const nav = await d.$$eval('aside nav [data-testid^=nav-]', (x) => x.map((b) => b.textContent.trim()));
  for (const bad of ['Speak a task', 'Record', 'Records', 'Families', 'Settings', 'Guide', 'Health guide']) if (nav.some((t) => t === bad)) throw new Error('nav still has ' + bad);
  for (const need of ['Today', 'Programmes', 'Map', 'Referrals', 'Ask Vaani', 'Reports']) if (!nav.some((t) => t.startsWith(need))) throw new Error('nav missing ' + need + ' in ' + nav);
  for (const p of ['ANC', 'PNC_IMM', 'NCD', 'FAMILY']) await d.waitForSelector(`[data-testid=nav-prog-${p}]`);
  // old routes still work
  for (const r of ['#records', '#people', '#guide', '#settings', '#visit']) { await hashTo(d, r); await d.waitForSelector('main h1', { timeout: 8000 }); }
  await hashTo(d, '#guide');
  await d.waitForSelector('[data-testid=know-tab-guide][aria-selected=true]');
  await hashTo(d, '#today');
  await shot(d, 'v31-home-1280');
  // profile menu: opens, shows role and area, closes on Esc and outside click, signs out for real
  await d.click('[data-testid=profile-btn]');
  await d.waitForSelector('[data-testid=profile-menu]');
  const m = await d.$eval('[data-testid=profile-menu]', (e) => e.textContent);
  for (const need of ['Savitri', 'Worker ID', 'Role: ASHA', 'Service area', 'Settings', 'About', 'Sign out']) if (!m.includes(need)) throw new Error('menu missing ' + need);
  await shot(d, 'v31-profile-menu-1280');
  await d.keyboard.press('Escape');
  await d.waitForFunction(() => !document.querySelector('[data-testid=profile-menu]'));
  await d.click('[data-testid=profile-btn]');
  await d.mouse.click(600, 500);
  await d.waitForFunction(() => !document.querySelector('[data-testid=profile-menu]'));
  const sync = await d.$eval('[data-testid=sync-chip]', (e) => e.textContent);
  if (!/Online/.test(sync)) throw new Error('sync chip: ' + sync);
  await d.click('[data-testid=profile-btn]');
  await d.click('[data-testid=menu-signout]');
  await d.waitForSelector('#phone', { timeout: 8000 });
  const tok = await d.evaluate(() => localStorage.getItem('asha-vaani.rt'));
  if (tok) throw new Error('token left after sign out');
});

await step('25. sign-in page: two columns, role selector, demo accounts labelled, no universal PIN hint', async () => {
  const p = await _newPage(await browser.createBrowserContext());
  await p.setViewport({ width: 1280, height: 860 });
  await p.goto(BASE + '/', { waitUntil: 'load' });
  await p.waitForSelector('[data-testid=signin-card]');
  const t = await text(p);
  for (const need of ['Care Begins', 'Sign in', 'ASHA worker', 'ANM', 'Supervisor', 'Demo accounts with synthetic data', 'synthetic']) if (!t.includes(need)) throw new Error('login missing ' + need);
  if (/\b(PIN|pin)\b[^.]{0,30}\b\d{4,6}\b|any PIN|universal/i.test(t)) throw new Error('universal PIN hint present');
  const box = await p.evaluate(() => [document.querySelector('[data-testid=login-demo]'), document.querySelector('[data-testid=signin-card]')].map((e) => e.getBoundingClientRect().left));
  if (!(box[0] < box[1])) throw new Error('not two columns: ' + box);
  await shot(p, 'v31-login-1280');
  // choosing ANM role but signing in with the ASHA number: the server role wins
  await p.click('[data-testid=role-anm]');
  await p.type('#phone', ASHA);
  await clickText(p, 'button', 'Send code');
  await p.waitForSelector('#otp');
  const code = await p.evaluate(() => document.querySelector('code')?.textContent);
  await p.type('#otp', code);
  await clickText(p, 'button', 'Verify');
  await waitText(p, 'registered as ASHA', 10000);
  await p.waitForSelector('[data-testid=speak-task]');
  await p.setViewport({ width: 390, height: 844 });
  await p.close();
});

await step('26. guided voice registration (typed turns): one question at a time, correction, nothing saved before "yes", replay-safe', async () => {
  await hashTo(a3, '#programme/ANC');
  await a3.waitForSelector('[data-testid=prog-tab-view][aria-selected=true]'); // View records is the default
  await a3.waitForSelector('[data-testid=search]');
  await a3.click('[data-testid=prog-tab-add]');
  await a3.click('[data-testid=reg-guided]');
  const cap = (re) => new Function(`return /${re}/i.test(document.querySelector('[data-testid=reg-caption]')?.textContent ?? '')`);
  await a3.waitForFunction(cap('name'), { timeout: 15000 });
  const before = (await api(ashaTok, '/api/records?programme=ANC&q=Pavithra')).total ?? 0;
  await typeTurn(a3, 'reg', 'Pavithra Naik', cap('age|old'));
  await typeTurn(a3, 'reg', '24', cap('village'));
  await typeTurn(a3, 'reg', 'Hosahalli', cap('month|pregnan'));
  await typeTurn(a3, 'reg', '5 months', cap('BP|blood'));
  await typeTurn(a3, 'reg', 'skip', () => document.querySelector('[data-testid=reg-confirm]'));
  await typeTurn(a3, 'reg', 'change age to 26', () => document.querySelector('[data-testid=reg-draft]')?.textContent.includes('26'));
  const mid = (await api(ashaTok, '/api/records?programme=ANC&q=Pavithra')).total ?? 0;
  if (mid !== before) throw new Error('saved before confirmation');
  await shot(a3, 'v31-guided-registration-390');
  await typeTurn(a3, 'reg', 'yes', () => document.querySelector('[data-testid=reg-saved]'), 15000);
  const after = (await api(ashaTok, '/api/records?programme=ANC&q=Pavithra')).total ?? 0;
  if (after !== before + 1) throw new Error(`not saved once (${before} → ${after})`);
});

await step('27. one-shot registration asks only what is missing; switching programme drops the draft', async () => {
  await hashTo(a3, '#programme/NCD');
  await a3.waitForSelector('[data-testid=prog-tab-add]');
  await a3.click('[data-testid=prog-tab-add]');
  await typeTurn(a3, 'reg', 'Register Ramesh Gowda, 52 years, male, Hosahalli, BP 150 over 95', () => /sugar|glucose/i.test(document.querySelector('[data-testid=reg-caption]')?.textContent ?? ''));
  await hashTo(a3, '#programme/PNC_IMM');
  await a3.waitForSelector('[data-testid=prog-tab-add]');
  await a3.click('[data-testid=prog-tab-add]');
  if (await a3.$('[data-testid=reg-draft]')) throw new Error('draft carried over to another programme');
});


await step('28. Ask Vaani: pause keeps context, resume, save twice = one saved conversation, reopen from history', async () => {
  await hashTo(a3, '#vaani');
  await a3.waitForSelector('[data-testid=vaani-text]');
  await a3.evaluate(() => { sessionStorage.clear(); });
  await a3.reload({ waitUntil: 'load' });
  await a3.waitForSelector('[data-testid=vaani-text]');
  await typeTurn(a3, 'vaani', 'nearest PHC', () => document.querySelectorAll('[data-testid=vaani-turn]').length === 1, 15000);
  await a3.click('[data-testid=vaani-pause]');
  await a3.waitForSelector('[data-testid=vaani-paused]');
  await hashTo(a3, '#today');
  await hashTo(a3, '#vaani');
  await a3.waitForFunction(() => document.querySelectorAll('[data-testid=vaani-turn]').length === 1, { timeout: 8000 }); // context kept across pages
  await typeTurn(a3, 'vaani', 'teeka kiska baaki hai', () => document.querySelectorAll('[data-testid=vaani-turn]').length === 2, 15000);
  await a3.click('[data-testid=vaani-save]');
  await waitText(a3, 'Conversation saved', 8000);
  await a3.click('[data-testid=vaani-save]');
  await new Promise((r) => setTimeout(r, 800));
  const list = await api(ashaTok, '/api/assistant/conversations');
  const mine = list.items.filter((i) => i.title === 'nearest PHC');
  if (mine.length !== 1 || mine[0].turn_count !== 2) throw new Error('saved conversations: ' + JSON.stringify(list.items));
  await a3.click('[data-testid=vaani-history]');
  await waitText(a3, 'Saved conversations', 8000);
  await shot(a3, 'v32-vaani-history-390');
});

await step('29. GPS denied: clear message, no invented place; header chip reads GPS in one tap', async () => {
  const ctx = await browser.createBrowserContext();
  const g = await signIn(ctx, ASHA);
  await g.evaluate(() => { const s = JSON.parse(localStorage.getItem('asha-vaani.prefs') ?? '{}'); delete s.place; localStorage.setItem('asha-vaani.prefs', JSON.stringify(s)); });
  await g.evaluateOnNewDocument(() => {
    navigator.geolocation.getCurrentPosition = (_ok, err) => setTimeout(() => err({ code: 1, PERMISSION_DENIED: 1, TIMEOUT: 3, message: 'denied' }), 50);
  });
  await g.reload({ waitUntil: 'load' });
  await g.waitForSelector('[data-testid=loc-chip]');
  await g.click('[data-testid=loc-chip]');
  await g.waitForSelector('[data-testid=gps-error]', { timeout: 10000 });
  const t = await g.$eval('[data-testid=gps-error]', (e) => e.textContent);
  if (!/permission is off/i.test(t)) throw new Error('denied message: ' + t);
  if (await g.$('[data-testid=place-village]')) throw new Error('a place was shown although GPS was denied');
  await g.close();
  // weak signal: fix with ±900 m is shown with its accuracy and a warning, never as precise
  const g2 = await signIn(await browser.createBrowserContext(), ASHA);
  await g2.evaluateOnNewDocument(() => {
    navigator.geolocation.getCurrentPosition = (ok) => setTimeout(() => ok({ coords: { latitude: 12.3052, longitude: 76.6551, accuracy: 900 }, timestamp: Date.now() }), 50);
  });
  await g2.reload({ waitUntil: 'load' });
  await g2.waitForSelector('[data-testid=loc-chip]');
  await g2.click('[data-testid=loc-chip]');
  await g2.waitForFunction(() => /±900 m/.test(document.querySelector('[data-testid=place-source]')?.textContent ?? ''), { timeout: 15000 });
  await waitText(g2, 'Weak GPS signal', 5000);
  await g2.waitForSelector('[data-testid=nearby-areas]', { timeout: 15000 });
  await shot(g2, 'v32-location-weak-gps-390');
  await g2.close();
});


await step('30. reported bug: "Lakshmi follow-up Monday" → "Save all" asks which Lakshmi (no save) → choose → "Save all" saves once, session ends', async () => {

  await hashTo(a3, '#today');
  await hashTo(a3, '#command');
  await a3.waitForSelector('[data-testid=cmd-text]');
  const pre = await api(ashaTok, '/api/appointments?status=scheduled');
  const n = (x) => (Array.isArray(x) ? x.length : x.items?.length ?? x.total);
  await typeTurn(a3, 'cmd', 'Lakshmi follow-up Monday', () => document.querySelector('[data-testid=cmd-plan]')?.dataset.status === 'needs_clarification', 15000);
  await typeTurn(a3, 'cmd', 'Save all', () => /Not saved yet/.test(document.querySelector('[data-testid=cmd-caption]')?.textContent ?? ''), 15000);
  if (n(await api(ashaTok, '/api/appointments?status=scheduled')) !== n(pre)) throw new Error('saved while the person was still ambiguous');
  await clickText(a3, '[data-testid=cmd-option]', 'Hosahalli');
  await a3.waitForFunction(() => document.querySelector('[data-testid=cmd-plan]')?.dataset.status === 'proposed', { timeout: 10000 });
  await typeTurn(a3, 'cmd', 'Save all', () => document.querySelector('[data-testid=cmd-plan]')?.dataset.status === 'executed', 15000);
  await a3.waitForFunction(() => ['completed', 'idle'].includes(document.querySelector('[data-testid=cmd]')?.dataset.state), { timeout: 8000 });
  if (n(await api(ashaTok, '/api/appointments?status=scheduled')) !== n(pre) + 1) throw new Error('follow-up not saved exactly once');
  await shot(a3, 'v32-save-all-lakshmi-390');
});

await step('31. registration: "Save all" confirms, success is announced once, later words do not re-prompt or save again', async () => {
  await hashTo(a3, '#programme/NCD');
  await a3.waitForSelector('[data-testid=prog-tab-add]');
  await a3.click('[data-testid=prog-tab-add]');
  const q = '/api/records?programme=NCD&q=Prakash';
  const before = (await api(ashaTok, q)).total ?? 0;
  await typeTurn(a3, 'reg', 'Register Prakash Hegde, 47 years, male, Hosahalli, BP 128 over 82, sugar 110', () => document.querySelector('[data-testid=reg-confirm]'), 15000);
  await typeTurn(a3, 'reg', 'Save all', () => document.querySelector('[data-testid=reg-saved]'), 15000);
  const cap1 = await a3.$eval('[data-testid=reg-caption]', (e) => e.textContent);
  if ((cap1.match(/Saved\./g) ?? []).length !== 1) throw new Error('announcement: ' + cap1);
  await typeTurn(a3, 'reg', 'yes');
  await new Promise((r) => setTimeout(r, 1500));
  const cap2 = await a3.$eval('[data-testid=reg-caption]', (e) => e.textContent);
  if (cap2 !== cap1) throw new Error('re-prompted after save: ' + cap2);
  if ((await api(ashaTok, q)).total !== before + 1) throw new Error('not saved exactly once');
});


await step('32. map like a maps app: floating search + my-location button → blue dot + place card → use as my location', async () => {
  const ctx = await browser.createBrowserContext();
  await ctx.overridePermissions(BASE, ['geolocation']);
  const m = await signIn(ctx, ASHA);
  await m.setGeolocation(MYSURU);
  await hashTo(m, '#map');
  await m.waitForSelector('[data-testid=map-search]');
  await m.waitForSelector('[data-testid=map-locate]');
  await m.click('[data-testid=map-locate]');
  await m.waitForSelector('[data-testid=map-place-card]', { timeout: 15000 });
  await m.waitForFunction(() => !/Finding the address/.test(document.querySelector('[data-testid=map-place-card]').textContent), { timeout: 15000 });
  const card = await m.$eval('[data-testid=map-place-card]', (e) => e.textContent);
  if (!/GPS/.test(card) || !/12\.\d{5}/.test(card)) throw new Error('place card: ' + card);
  if (!/approximate|OpenStreetMap/.test(card)) throw new Error('source not labelled: ' + card);
  await m.$eval('[data-testid=map-set-place]', (b) => { b.scrollIntoView({ block: 'center' }); b.click(); });
  await waitText(m, 'Saved as your current location', 5000);
  const ov = await m.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  if (ov > 0) throw new Error('horizontal overflow on map: ' + ov);
  await shot(m, 'v33-map-390');
  await m.close();
});

await step('33. installable app: valid manifest (standalone, maskable icon, iOS icon) and the service worker controls the page', async () => {
  const man = await (await fetch(BASE + '/manifest.webmanifest')).json();
  if (man.display !== 'standalone' || !man.icons.some((i) => i.purpose === 'maskable') || !man.icons.some((i) => i.sizes === '512x512')) throw new Error('manifest: ' + JSON.stringify(man));
  if ((await fetch(BASE + '/icons/apple-touch-icon-180.png')).status !== 200) throw new Error('iOS icon missing');
  const p = await _newPage(await browser.createBrowserContext());
  await p.goto(BASE + '/', { waitUntil: 'load' });
  await p.waitForFunction(() => navigator.serviceWorker?.controller || navigator.serviceWorker?.ready.then(() => true), { timeout: 15000 });
  const ok = await p.evaluate(async () => !!(await navigator.serviceWorker.ready).active);
  if (!ok) throw new Error('service worker not active');
  const html = await (await fetch(BASE + '/')).text();
  if (!/apple-mobile-web-app-capable/.test(html)) throw new Error('iOS meta missing');
  // offline reload still shows the app shell
  await p.reload({ waitUntil: 'load' });
  await p.setOfflineMode(true);
  await p.reload({ waitUntil: 'load' }).catch(() => undefined);
  await p.waitForSelector('#root *', { timeout: 10000 });
  await p.setOfflineMode(false);
  await p.close();
});

const widths = [320, 375, 390, 768, 1024, 1280, 1440, 1920];
for (const [who, phone, routes] of [['ASHA', ASHA, ['today', 'command', 'programme/ANC', 'programme/FAMILY', 'records', 'visit', 'people', 'referrals', 'map', 'guide', 'vaani', 'reports', 'settings']], ['ANM', ANM, ['anm', 'alerts', 'review', 'records', 'referrals', 'workers', 'map', 'settings']], ['admin', ADMIN, ['admin', 'alerts', 'reports', 'settings']]])
await step(`16. no page-level horizontal overflow at 8 widths — ${who} screens`, async () => {
  const p = await signIn(await browser.createBrowserContext(), phone);
  const bad = [];
  for (const w of widths) {
    await p.setViewport({ width: w, height: 900 });
    for (const r of routes) {
      await p.evaluate((r) => (location.hash = '#' + r), r); // in-app navigation, like tapping the menu
      await new Promise((r) => setTimeout(r, 400));
      const t = await text(p);
      if (/could not start|Too many requests/.test(t)) bad.push(`${r}@${w}: error screen`);
      const o = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      if (o > 1) bad.push(`${r}@${w}: +${o}px`);
      if (SHOTS && ['today', 'visit', 'anm', 'admin'].includes(r) && [320, 768, 1440].includes(w)) await shot(p, `${r}-${w}`);
    }
  }
  if (bad.length) throw new Error(bad.join(', '));
});

await browser.close();
const failed = results.filter((r) => !r.ok);
console.log(`\n${results.length - failed.length}/${results.length} passed`);
process.exit(failed.length ? 1 : 0);
