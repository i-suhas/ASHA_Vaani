# ASHA Vaani 3.1: final UI simplification and voice-first workflows

Built on 3.0 (nothing rebuilt from scratch). Same teal/white theme, same logo, same backend, same database schema:
**no new migration**. All results below were produced on the build machine on 2026-12-12 against PostgreSQL 16 + pgvector + PostGIS.

## Results (real runs)

| Suite | Result |
|---|---|
| Backend pytest | **127 passed** (124 from 3.0 + 3 new registration tests) |
| Frontend vitest | **38 passed** |
| Typecheck + production build | clean |
| Browser end-to-end, fresh DB, ASHA + ANM + admin sessions | **35/35 passed** (31 from 3.0, updated for the new UI, + 4 new): [e2e-results.txt](e2e-results.txt) |
| No horizontal overflow, 8 widths from 320 to 1920 px, all routes, all roles | passed |
| Voice benchmark (typed synthetic text) | dev 125/125 (100 %), held-out 33/40 (82.5 %), **0 false writes**: unchanged from 3.0 |

## What changed, by spec section

**Home (Today)** is now in the spec order: welcome band (date, "Good morning, name", assigned service area, number of tasks) → one
green **Speak a task** button → four programme cards (live DB counts) → *Due today & overdue* (speaker reads it aloud; "View complete
list" when more than 5) beside *Messages* (stacked on mobile; empty state) → compact *Language & location* → *More services* (Map,
Referrals, Ask Vaani & Guide, Reports, Reminders & follow-ups) → "Built with purpose by Team_VoiceCode". The four shortcut buttons
were removed from home and live inside Speak a task.

**Sidebar**: Today, Programmes (expands to the 4), Map, Referrals, Ask Vaani, Reports. Removed as tabs: Speak a task, Record visit,
Records, Families, Health guide, Reminders, Settings. Their routes (`#command`, `#visit`, `#records`, `#people`, `#guide`, `#settings`)
still open (tested). ANM and admin menus are simplified the same way. Mobile has a 5-item bottom bar (ASHA: Today, Programmes, Speak,
Referrals, Ask Vaani).

**Header**: location chip, language indicator (auto or chosen), real Online/Synced pill (from the outbox; shows "N to send" or
"Offline · N waiting", never "Synced" while something is queued), spoken-alerts toggle, dark mode, avatar with name and role.
**Profile menu**: name, worker ID, role, service area, Settings, About, Sign out (real; clears the session). Closes on Esc or
outside click (tested).

**Sign-in** (two columns on desktop, form first on mobile): headline, description, teal example card with interpretation chips
labelled *synthetic · rule-based*, language dropdown before login, role selector (ASHA worker / ANM / Supervisor) that is
informational only: the server role always wins and a mismatch is announced (tested). Demo accounts are a labelled dropdown shown
only when the server runs development sign-in. The existing phone + one-time-code mechanism is kept, with show/hide and loading
states. **No universal PIN or shared code is shown anywhere.** The development code is per number and per request.

**Shared voice session controller** (`src/app/voice/session.ts`) used by Speak a task, View records search, Edit, Record visit
and registration. States: idle, requesting permission, listening, silence detected, processing, clarifying, speaking, awaiting
confirmation, executing, completed, error, cancelled. It auto-stops after about 2.2 s of silence, opens the mic only after Vaani
finishes speaking (no self-capture), re-opens it when an answer is expected, and has stop, cancel, mute, replay and a typed fallback.

**Guided voice registration** for all four programmes (`backend/app/services/voice/registration.py`,
`POST /api/voice/register/parse` + `/commit`). One question at a time, skips fields already said, "skip" for optional fields,
corrections at any point ("change age to 26"), village matched only against assigned villages (unknown village → asks with
options, never invents), duplicate check by name + village, read-back, **save only after "yes"**, all writes in one transaction,
idempotency key (replay returns the same record). One-shot ("Register Kavya, 25, Hosahalli, three months pregnant") uses the same
draft and the same save. The draft lives only in the browser session; switching programme discards it (tested).

**Programme pages**: View records is the default. Exactly 4 tabs: View records, Add new (Add family), Edit / update, Record visit.
View has voice search (mic only on tap). Edit asks "Which beneficiary?" then "What to update?" through the planner. Record visit is
the voice conversation pinned to the programme, with the visit form as a fallback. A programme switcher sits on top.

**Speak a task**: one mic, status, transcript, stop/cancel, typed fallback, action preview, spoken answer; the 4 shortcuts
(Record new visit, Find beneficiary, Who needs review, What is due tomorrow) sit below the mic. New intents spoken while a plan is
waiting for confirmation are merged into a new plan ("change her age… and schedule Monday").

**Ask Vaani + Health guide** merged into one knowledge section with two tabs (`#vaani`, `#guide`).

**Mobile fix found by the tests**: the fixed bottom bar could cover the Send button of a voice panel; scroll padding now keeps
focused controls visible.

## Files

New: `backend/app/services/voice/registration.py`, `backend/tests/test_voice_registration.py`, `src/app/voice/session.ts`,
`src/app/voice/VoicePanel.tsx`, `src/app/voice/GuidedRegistration.tsx`, `src/app/screens/Knowledge.tsx`, `docs/CHANGES-v3.1.md`,
`docs/screens-v3.1/`.

Changed: `backend/app/routers/voice.py` (registration endpoints), `backend/app/main.py` (version 3.1.0-finale),
`src/app/Shell.tsx` (nav, header, profile menu), `src/app/screens/Today.tsx`, `Login.tsx`, `Programme.tsx`, `VoiceCommand.tsx`,
`Records.tsx`, `src/app/device.ts` (TTS resolves when audio ends), `src/app/ui/LocationLanguage.tsx`, `src/index.css`,
`tools/e2e.mjs`, docs.

Consolidated: one voice panel + one session controller instead of per-screen mic code; one Speak-a-task entry; one knowledge
section; one location/language component reused in header and home.

## Setup

Unchanged from 3.0: `docs/FINALE.md` §1 and `README.md`. No new environment variables. No new migration
(`alembic upgrade head` is enough). Demo: `python -m app.cli reset-demo --yes && python -m app.cli ingest`.

## Verified / partial / not done

**Verified by automated tests (typed input in a real browser, real database):** home order and single Speak button; sidebar
without duplicate tabs and old routes still opening; profile menu (contents, Esc, outside click, real sign-out); sign-in layout,
labelled demo accounts, no universal PIN, server role wins; guided ANC registration with a correction, nothing saved before "yes",
saved exactly once; one-shot NCD asks only the missing sugar; draft not carried across programmes; duplicate detection, unknown
village asked not invented, out-of-scope village refused (pytest); all 3.0 flows.

**Partial:**
- Real microphone capture, the 2–3 s silence auto-stop and auto-resume after speech are implemented with the browser speech
  engine (and the server recorder when a speech key exists), but the headless test browser has no microphone, so these were
  exercised with typed turns only. Please rehearse once on the demo laptop in Chrome with the mic allowed.
- Spoken answers use the browser's voices; Kannada voice availability depends on the device (falls back to English audio with a
  Kannada caption).
- Voice edits of clinical values go through the planner as a new observation or a correction with history. Demographic edits
  (name, age) by voice are supported during registration; for an existing record they open the record page to change by hand.
- Household GPS by voice relies on the 3.0 planner flow (consent + confirm). Live map tiles/routing were unreachable from the
  build machine (mock-verified only, as in 3.0).

**Not done / not live:** Sarvam, Google Speech, Wispr Flow API, Gemini/LLM, Firebase, Twilio and Supabase are adapters only; no
credentials were configured or tested, and the UI labels them as not configured. No real-audio accuracy evaluation. Rules are demo
values, not clinically validated. No DPDP/ABDM/clinical compliance is claimed. Nothing was pushed or deployed.
