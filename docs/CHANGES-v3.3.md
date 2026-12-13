# ASHA Vaani 3.3: free maps, mobile-first, installable

Built on 3.2 without rebuilding. Sign-in, backend, database, branding and the voice workflows are unchanged.
Results come from the build machine on 2026-12-13 (headless Chrome, PostgreSQL 16).

## Results

| Suite | Result |
|---|---|
| Backend pytest | **165 passed** |
| Frontend vitest | **38 passed** |
| Typecheck + production build | clean |
| Browser end-to-end, fresh DB | **41/41 passed** (39 from 3.2 + 2 new: map like a maps app, installable app) |

About the test count:
- Removed: the 7 Google Maps adapter tests, because Google Maps is gone.
- Added: 5 OpenStreetMap tests.
- Changed: one assertion was made stricter. Offline, the village must now be *unknown*; before, it was filled with the nearest town's name.

## What changed

**Maps: Google Maps removed. Everything is free OpenStreetMap, with no API key.**
- **Address lookup (Nominatim, street level):** street and house number, locality or neighbourhood, village or town, district, state and PIN code, when OpenStreetMap has them.
- **Nearby (Overpass):** named streets within about 400 m, and villages and localities within about 4 km, sorted by distance.
- **Service area:** the worker's assigned villages are shown separately from the database. Current GPS, service area and beneficiary locations never overwrite each other.
- **Routes:** OSRM. Tiles: OpenStreetMap through the same-origin proxy, cached.
- **Removed:** `GOOGLE_MAPS_API_KEY` is gone from config, `.env.example` and the Render blueprints.
- **Setup:** set `OSM_USER_AGENT` to your app name and contact, as the Nominatim usage policy asks. The public servers are fine for a demo. For real scale, host your own Nominatim and OSRM.

**Map screen that works like a familiar maps app.** I read your note "make it similar and accurate" as: behave like Google Maps, using OpenStreetMap.
- The map fills the phone screen.
- A floating search bar (village, street, PIN, facility) sits at the top of the map, with a results dropdown.
- A round "my location" button takes a fresh high-accuracy GPS fix. It shows a blue dot with an accuracy circle.
- A place card shows the street, locality, village, district, state, PIN code, the accuracy (±m) and the source.
  - **Use as my location** saves it as the current location.
  - **Nearby health centres** searches around that point.
- Pick on map → tap a point → the same card appears. This is how a worker corrects the location by hand.
- On phones, zoom is by pinch: the +/− buttons were hidden because they sat under the search bar.

**Location honesty.** Offline, or when OpenStreetMap is unreachable, the street and village are shown as *unknown*. Only the real coordinates and a district or state hint are shown, labelled approximate. Denied permission and weak GPS (over 150 m) show clear messages. These checks are carried over from 3.2.

**Installable app (Android and iOS).**
- Manifest:
  - standalone display
  - teal theme
  - separate "any" and "maskable" icons
  - shortcuts to Speak a task and Map
- iOS: home-screen meta tags and a 180 px icon.
- **Install app** in the profile menu: on Android or Chrome it opens the install prompt; on iPhone it shows "Share → Add to Home Screen".
- The service worker (cache v5) keeps the app shell, every screen and the map tiles you have viewed for offline use.
- The offline download now skips the Firebase SDK, which is only needed online. This saves about 250 kB on slow connections.

**Mobile and low-end phones.**
- Inputs are 16 px, so iOS no longer zooms in when you tap a field.
- Motion is reduced when the phone asks for it.
- Toasts stay clear of the microphone and Send button (carried over from 3.2).
- The existing no-horizontal-scroll test passes at all 8 widths from 320 to 1920 px, for every screen and every role.
- The main bundle is 89 kB gzipped; each screen loads on demand.

## Files

- **Removed:** `backend/app/services/google_maps.py`, `backend/tests/test_google_maps.py`
- **New:**
  - `backend/tests/test_osm_location.py`
  - `src/app/install.ts`
  - `public/icons/maskable-512.png`, `public/icons/apple-touch-icon-180.png`
  - `docs/CHANGES-v3.3.md`
- **Changed:**
  - Backend: `app/services/geo.py`, `app/routers/geo.py`, `app/config.py`, `app/main.py`
  - Frontend: `src/app/screens/MapScreen.tsx`, `src/app/ui/LocationLanguage.tsx`, `src/app/Shell.tsx`, `src/main.tsx`, `src/index.css`
  - PWA and build: `index.html`, `public/manifest.webmanifest`, `public/sw.js`, `vite.config.ts`
  - Config: `backend/.env.example`, `render*.yaml`
  - Tests: `tools/e2e.mjs`, `backend/tests/test_languages_geo.py`

## Verified / partially verified / not verified

**Verified (automated, headless Chrome):**
- The map's search bar, my-location button, place card and "Use as my location".
- The manifest, the service worker and the app shell loading offline.
- No horizontal scroll at 8 widths.
- GPS denied and weak-GPS messages.
- OpenStreetMap address and nearby parsing (against recorded OpenStreetMap answers).
- All 3.2 voice flows.

**Partially verified:**
- Live OpenStreetMap, Nominatim, Overpass and OSRM: these hosts are blocked from the build machine. Only the recorded responses and the offline fallback were exercised.
- GPS: tested with a simulated position in the browser.

**Not verified (needs a real phone):**
- Real GPS accuracy outdoors.
- Installing on Android and iPhone.
- Microphone, speech and silence detection.
- Speed on a low-end phone over 2G/3G.

## Phone test checklist (10 minutes, before stage)

Use the HTTPS deploy URL: GPS, the microphone and install all need HTTPS.

1. **Android Chrome:** open the URL → sign in → profile menu → **Install app**. The app icon appears on the home screen and opens full screen.
2. **iPhone Safari:** Share → **Add to Home Screen** → open it from the icon.
3. **GPS:**
   - Go outdoors → Map → round location button → allow.
   - The blue dot is on you and the card shows ±m under 50.
   - Check that the street, village and PIN code are right.
   - If one is wrong: Pick on map → tap the right spot → **Use as my location**.
4. **Denied:** block location in the browser settings → tap the button again. You should see a clear message and no place.
5. **Voice:**
   - Speak a task → allow the mic → say *"Lakshmi follow-up Monday"* → tap Hosahalli → say *"Save all"*.
   - You hear "Saved" once and no more questions.
6. **Registration:** Programmes → BP screening → Add new → say a full sentence → say *"yes"*. It saves once.
7. **Offline:**
   - Turn on aeroplane mode → reopen the app. It opens and the map tiles you already viewed show.
   - Record a visit → it shows "waiting".
   - Turn aeroplane mode off → it shows "Synced".
8. **Layout:** rotate the phone and scroll every screen. Nothing should overlap or scroll sideways.
