// Lists elements wider than the viewport at a given width. Usage: node tools/overflow-debug.mjs BASE PHONE route1,route2 [width]
import puppeteer from 'puppeteer-core';
const [BASE, PHONE, ROUTES, W = '320'] = process.argv.slice(2);
const b = await puppeteer.launch({ executablePath: process.env.CHROME_PATH ?? '/usr/bin/google-chrome', headless: 'new', args: ['--no-sandbox'] });
const p = await b.newPage();
await p.evaluateOnNewDocument(() => localStorage.setItem('asha-vaani.prefs', JSON.stringify({ lang: 'en', theme: 'light' })));
await p.setViewport({ width: +W, height: 800 });
await p.goto(BASE, { waitUntil: 'load' });
await p.waitForSelector('#phone'); await p.type('#phone', PHONE);
await p.evaluate(() => [...document.querySelectorAll('button')].find((x) => x.textContent.includes('Send code')).click());
await p.waitForSelector('#otp'); const code = await p.evaluate(() => document.querySelector('code').textContent); await p.type('#otp', code);
await p.evaluate(() => [...document.querySelectorAll('button')].find((x) => x.textContent.includes('Verify')).click());
await p.waitForFunction(() => !document.querySelector('#otp'));
for (const r of ROUTES.split(',')) {
  await p.evaluate((r) => (location.hash = '#' + r), r); await new Promise((x) => setTimeout(x, 800));
  const o = await p.evaluate(() => {
    const W = window.innerWidth; const out = [];
    for (const e of document.querySelectorAll('body *')) { const rc = e.getBoundingClientRect(); if (rc.right > W + 1 && rc.width > 0) out.push(`${e.tagName}.${(e.className || '').toString().slice(0, 60)} right=${Math.round(rc.right)} "${(e.textContent || '').slice(0, 40)}"`); }
    return [document.documentElement.scrollWidth - W, out.slice(0, 8)];
  });
  console.log(r, o[0], '\n  ' + o[1].join('\n  '));
}
await b.close();
