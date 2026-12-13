/* ASHA Vaani service worker — offline app shell.
 * Strategy: navigation requests are network-first with the cached shell as fallback;
 * same-origin static assets are cache-first and cached on first use.
 * Registered only in production builds (see src/main.tsx).
 */
const CACHE = 'asha-vaani-shell-v5';
const TILES = 'asha-vaani-tiles-v1';
const MAX_TILES = 800;
const SHELL = ['./', './index.html', './manifest.webmanifest', './icons/icon.svg', './icons/icon-192.png', './icons/icon-512.png', './icons/maskable-512.png', './icons/apple-touch-icon-180.png'];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((c) =>
        c.addAll(SHELL).then(() =>
          fetch('./precache.json')
            .then((r) => (r.ok ? r.json() : []))
            .then((files) => c.addAll(files))
            .catch(() => undefined),
        ),
      )
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE && k !== TILES).map((k) => caches.delete(k)))).then(() => self.clients.claim()),
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  // Map tiles the user has already viewed stay available offline (cache-first, capped). No bulk prefetching.
  if (/(^|\.)tile\.openstreetmap\.org$/.test(url.hostname) || (url.origin === self.location.origin && url.pathname.startsWith('/api/tiles/'))) {
    event.respondWith(
      caches.open(TILES).then((c) =>
        c.match(req).then(
          (hit) =>
            hit ||
            fetch(req).then((res) => {
              if (res.ok || res.type === 'opaque') {
                c.put(req, res.clone());
                c.keys().then((k) => k.length > MAX_TILES && Promise.all(k.slice(0, k.length - MAX_TILES).map((x) => c.delete(x))));
              }
              return res;
            }),
        ),
      ),
    );
    return;
  }
  if (url.origin !== self.location.origin) return; // never cache API calls to LLM / STT providers
  if (url.pathname.startsWith('/api/')) return; // backend responses are never cached

  if (req.mode === 'navigate') {
    event.respondWith(
      fetch(req)
        .then((res) => {
          const copy = res.clone();
          caches.open(CACHE).then((c) => c.put('./index.html', copy));
          return res;
        })
        .catch(() => caches.match('./index.html')),
    );
    return;
  }

  event.respondWith(
    caches.match(req).then(
      (hit) =>
        hit ||
        fetch(req).then((res) => {
          if (res.ok) {
            const copy = res.clone();
            caches.open(CACHE).then((c) => c.put(req, copy));
          }
          return res;
        }),
    ),
  );
});
