# ASHA Vaani 3.2: real-world reliability and bug fixes

Built directly on 3.1: same backend, sign-in, database, theme, navigation and programme flows. No component was duplicated;
the existing voice session controller (`src/app/voice/session.ts`) was repaired, not replaced.
All numbers below come from runs on the build machine on 2026-12-13 (PostgreSQL 16 + pgvector + PostGIS, headless Chrome).

## Results

| Suite | Result |
|---|---|
| Backend pytest | **167 passed** (127 in 3.1 + 40 new) |
| Frontend vitest | **38 passed** |
| Typecheck + production build | clean |
| Alembic | new migration `0004`; `alembic check`: no pending changes |
| Browser end-to-end, fresh DB | **39/39 passed** (35 from 3.1 + 4 new: steps 28–31) — [e2e-results.txt](e2e-results.txt) |
| Voice benchmark (typed synthetic text) | dev 125/125, held-out 33/40 (82.5 %), **0 false writes** (unchanged) |

No existing assertion was weakened. Two test mechanics changed: Ask Vaani tests now use the shared voice panel's text box
(the old textarea is gone), and typed voice turns are submitted with Enter instead of a mouse click (see "Found while testing").

## Voice confirmation fixes (items 12–20)

**Root cause of the Lakshmi Gowda bug:** the confirmation grammar did not know "save", "save all", "confirm", "okay save it".
"Save all" came back as *unknown* (HTTP 422), the screen treated it as a new request, re-planned "Lakshmi … . Save all" and asked
again, which repeated forever. Fixed in `parse_confirmation` (planner.py): whole-utterance confirm/cancel phrases are checked first.
- **Yes:** yes, save, save all, confirm, okay save it, go ahead, done; haan / theek hai save karo / हाँ सेव करो (Hindi); ಹೌದು / ಸರಿ / ಉಳಿಸಿ (Kannada); சரி (Tamil); అవును / సరే (Telugu).
- **No:** no, cancel, don't save; nahi, ಬೇಡ, रद्द, and others. Any refusal word wins, and "no" never saves.
- **Corrections:** "no, BP 130 by 90" and "yes BP 140/90" are still treated as corrections and read back again.
- **"Save all" while a question is open** (for example "which Lakshmi?") is never taken as an answer or a name. Vaani says
  "Not saved yet" and repeats the question. In guided registration, "Save all" given as the *name* answer is refused the same way.
- **Repeated prompts after saving** had two causes: a late speech-recognition result from a closed mic was still processed, and
  a tap and a spoken "yes" could both commit. Fixed as follows:
  - The session now carries a generation counter, so stale capture or turn callbacks are dropped.
  - Only one turn is processed at a time.
  - `end()` closes the mic when you tap a button.
  - Registration commits once, announces "Saved. …" once and ends the session; later words are ignored.
  - Plan confirm is single-flight: one request even if you tap and speak together.
- **Idempotency and transactions** are unchanged. Offline, nothing claims "saved": registration says "No connection. Nothing
  was saved". The visit outbox still shows "N waiting" until the server confirms.
- **A correction plus "save"** ("change age to 32 and save it") applies the change and reads it back once more before saving,
  for clinical safety.

## GPS and maps (items 4–11)

- **Google Maps Platform, server-side only** (`backend/app/services/google_maps.py`), used when `GOOGLE_MAPS_API_KEY` is set:
  - Geocoding API: reverse lookup (street, locality, village, taluk, district, state, PIN code) and place search.
  - Directions API: road route with optimised stop order.
  - Map Tiles API: tiles through the existing same-origin proxy, with "Map data © Google" attribution.
  - If Google fails, the app falls back to OpenStreetMap, then to a clearly marked offline estimate.
  - `GET /api/geo/status` tells the app which provider is in use.
- **One tap on the header location chip** opens the panel and takes a fresh high-accuracy GPS fix (20 s timeout, no reuse of
  old fixes; a fix from the last 10 minutes is reused). It shows:
  - the accuracy (±m)
  - where the name came from (Google or OpenStreetMap) and its time
  - the full address fields when the provider has them
- **Weak GPS** (more than 150 m) is shown in red with a warning to move to open sky or correct the place on the Map.
- **Manual correction:** Map → Pick on map → **Set as my current location**. This changes only the current location, never the
  service area or any house.
- **Around you** (`GET /api/geo/nearby-areas`) lists nearby streets and localities from the live provider, plus the worker's
  assigned villages with their distance from the database. These stay separate from current GPS and from beneficiary
  locations, and nothing overwrites another.
- **Offline:** coordinates are shown as real, but no village name is invented ("Offline: place name unknown"). The last place
  and the last "around you" list are kept on the device and marked "saved earlier (not live)". Houses, appointments and
  visit lists were already cached offline.
- **Denied permission and timeouts** show a plain message and no place (tested). "Hardcoded operational locations": the
  map's start view comes from saved houses, then the village, then the last place, then an all-India view. The built-in
  town list is used only as a labelled offline fallback.

## Ask Vaani (items 21–22)

- Runs on the shared voice session and panel: speak or type, mute, replay, cancel.
- **Pause** keeps the conversation (even when you switch pages) and stops the mic and speech. **Resume** opens the mic.
  **Stop** ends listening. **Save conversation** stores it in your account; saving again updates the same one.
  **History** lists and reopens saved conversations, and you can delete them. **New** starts a fresh conversation.
- Storage: new table `assistant_conversations` (migration `0004`, genuinely needed for user-specific history). Each
  conversation is private to its owner (others get 404) and the turns are encrypted at rest with the existing field key.

## UI (items 23–24)

- Toasts on mobile moved to the top, so they no longer cover the voice input and send button.
- The Ask Vaani voice panel is compact, with a scrollable caption.
- Clearer status labels: "Could not finish (see the message below)" and "Stopped. Nothing more will be saved."
- No new tabs or duplicate buttons.

## Found while testing

- On mobile, after a layout shift a toast could sit over the Send button, so a click went to the toast. That is why toasts
  moved to the top. The tests now submit with Enter, as a keyboard user would.

## Files

**New:**
- `backend/app/services/google_maps.py`
- `backend/migrations/versions/0004_assistant_conversations.py`
- Tests: `backend/tests/test_voice_confirmation.py` (32), `test_google_maps.py` (7), `test_conversations.py` (1)
- `docs/CHANGES-v3.2.md`

**Changed:**
- Backend:
  - `planner.py`: confirmation grammar
  - `registration.py`: confirm-word guard, read-back after correction
  - `routers/geo.py`: Google, nearby areas, status, route and tiles
  - `routers/assistant.py`: conversations API
  - `models.py`: Conversation
  - `config.py`: `GOOGLE_MAPS_API_KEY`
  - `main.py`: version 3.2.0-finale
- Frontend:
  - `voice/session.ts`
  - `voice/GuidedRegistration.tsx`
  - `voice/VoicePanel.tsx`
  - `screens/VoiceCommand.tsx`
  - `screens/Vaani.tsx`
  - `screens/MapScreen.tsx`
  - `ui/LocationLanguage.tsx`
  - `ui/kit.tsx`
  - `languages.ts`
  - `api.ts` (`del`)
- Config: `backend/.env.example`, `render.yaml`, `render.production.yaml` (`GOOGLE_MAPS_API_KEY`, `sync: false`)
- Tests: `tools/e2e.mjs`

## Setup

1. `alembic upgrade head`: adds the conversations table.
2. Optional: set `GOOGLE_MAPS_API_KEY` in `backend/.env`, or in the Render dashboard.
   - Enable the Geocoding API, Directions API and Map Tiles API.
   - Restrict the key to those APIs.
   - Never put it in the frontend.
3. Everything else is as in 3.1 (`docs/FINALE.md`).

## Verified / partially verified / not verified

**Verified (automated, typed input, real database, headless Chrome):**
- Confirmation synonyms in English, Hindi and Kannada.
- "Save all" during an open question does not save.
- The Lakshmi Gowda follow-up saves exactly once after the person is chosen.
- Registration announces success once and ignores later words.
- Repeated commits write once.
- Ask Vaani pause, resume, save, history and privacy.
- GPS denied shows a message and no place.
- A weak fix shows its accuracy and a warning.
- The offline fallback is marked approximate.
- No horizontal overflow at 8 widths.
- All 3.1 flows.

**Partially verified:**
- Google Maps reverse geocoding, search, directions and tiles: the request and response handling is tested against
  recorded (mocked) Google responses only. No key was available, so no live Google call was made.
- GPS: tested with a simulated position and a simulated denial in the browser, not a real phone GPS.
- Spoken confirmation: the same text path as speech is tested. The browser speech engine feeds the same handler.

**Not verified (no hardware or credentials here):**
- Real microphone capture and real 2–3 s silence detection.
- Recognition of regional-language speech.
- Live Google Maps and live OpenStreetMap: both hosts were blocked from the build machine.
- Sarvam, Gemini, Firebase and Twilio remain unconfigured adapters.

Please rehearse once on the demo phone or laptop: allow the mic and location, say "Lakshmi follow-up Monday", tap Hosahalli,
then say "Save all".
