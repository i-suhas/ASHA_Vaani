# ASHA Vaani — Hackathon finale pack

Everything you need on stage: the demo URL and logins, the 5-minute script, the 90-second pitch, the architecture in one
picture, the verification matrix, and known limitations.

## 0000. Version 3.3 (read first)

Maps are now free OpenStreetMap only (no Google key). The Map screen works like a familiar maps app (search bar, blue-dot
location button, place card). The app is installable on Android/iPhone. See [CHANGES-v3.3.md](CHANGES-v3.3.md) — it ends with a
10-minute phone test checklist to run on the demo phone before stage.

## 000. Version 3.2 (read first)

Fixes for real field use: "Save all" / "Okay, save it" / ಹೌದು now confirm (the Lakshmi Gowda loop is fixed), success is announced once,
one-tap GPS with accuracy and Google Maps when `GOOGLE_MAPS_API_KEY` is set, Ask Vaani pause/resume/save with history.
Details and the verified / partial / not-verified split: [CHANGES-v3.2.md](CHANGES-v3.2.md). Run `alembic upgrade head` once (new table).

Stage check for the bug that was reported: Speak a task → "Lakshmi follow-up Monday" → tap **Hosahalli** → say or type **"Save all"** → receipt.

## 00. Version 3.1 — what changed for the final (read first)

See [CHANGES-v3.1.md](CHANGES-v3.1.md) for the full list and the verified / partial / not-done split.
Stage flow with the new UI (all synthetic):

1. **Sign in**: pick *ASHA worker*, choose *Savitri (ASHA, demo)* in the demo account list → **Send code** → the one-time code
   shows on screen (development sign-in only) → **Verify and sign in · Continue**.
2. **Home**: welcome band → **Speak a task** → four live programme cards → *Due today & overdue* (tap the speaker) beside *Messages*.
3. **Speak a task**: say or type *"Lakshmi avara BP 150 by 100, Monday follow-up haaki, naale yaaru due?"* → tap **Hosahalli** →
   say "yes" → receipts. The four shortcuts are under the mic.
4. **Programmes → Pregnancy (ANC) → Add new → Register by voice (guided)**: answer name, age, village, months, BP ("skip"),
   then say *"change age to 26"*, then **"yes"**. Point out that nothing is saved until "yes".
5. **Programmes → BP screening (NCD) → Add new**: one sentence *"Register Ramesh Gowda, 52 years, male, Hosahalli, BP 150 over 95"*
   → Vaani asks only for sugar.
6. ANM window: **Alerts** → acknowledge → resolve. Profile menu → Sign out.

If the mic misbehaves, type the same words into the box under the mic: the flow is identical.

## 0. Version 3.0 — the "real workflow" demo (start here)

### Pre-flight (10 minutes before stage)

```bash
cd backend
python -m app.cli reset-demo --yes     # deletes ONLY synthetic records, reseeds today's judge-mode cases (dates follow today, IST)
python -m app.cli ingest               # guideline summaries for "Ask Vaani"
curl -s localhost:8000/health          # version 3.0.0-finale, database true
```

Then open **Settings → System status** on the ASHA screen: it shows exactly what is live (speech provider, AI helper on/off,
PostGIS or fallback, knowledge base, rules status). Say what it says — nothing more.

Judge-mode data (all synthetic): two villages (Hosahalli, Kalludi), **two Lakshmis** (Lakshmi Gowda — pregnant, Hosahalli;
Lakshmi Naik — BP screening, Kalludi), Baby of Geetha Kumar with Penta-1 **overdue**, Lakshmi Naik repeat BP **tomorrow**,
Ramesh Naik screening **today**, visits waiting for review and one already reviewed, one family survey done, others pending.

### Three-minute voice workflow

| Time | Who | Do | Say |
|---|---|---|---|
| 0:00 | ASHA | Home: point at the four programme cards | "Four programmes she runs every day. Every number is a live database count — overdue, due today, waiting for review." |
| 0:20 | ASHA | **Speak a task** → say or type *"Lakshmi avara BP 150 by 100, Monday follow-up haaki, naale yaaru due?"* → **Understand** | "Kannada and English mixed, three tasks in one breath." |
| 0:40 | ASHA | The plan card shows 3 tasks and asks *Which Lakshmi?* → tap **Hosahalli** (or say "Hosahalli") | "Two Lakshmis — it never guesses. The question 'who is due tomorrow' is already answered; nothing is saved yet." |
| 1:00 | ASHA | Say **"ಹೌದು"** (or tap **Save all**) | "One confirmation, one transaction, receipts for each write. Same request again can't save twice." |
| 1:15 | ANM | Second window: **Alerts** → *Lakshmi Gowda — needs review* appears → **Acknowledge** → type a note → **Resolve** | "BP 150/100 in pregnancy crosses the amber rule; the ANM sees why, with the source." |
| 1:40 | ASHA | **Speak a task** → *"Was Penta given to Baby of Geetha Kumar?"* | "A question is never treated as 'given' — it shows the overdue dose instead." |
| 1:55 | ASHA | Open Lakshmi Gowda → **Correct** on the visit → BP 140/90, reason "misheard" | "Corrections keep the original as a revision; the ANM is re-alerted if needed." |
| 2:15 | ASHA | Home → **Family Survey** card → **Record survey** → Geetha Kumar → consent ✓ → toilet yes → Save | "The fourth programme: household-level, consent first, 'not asked' is never stored as 'no'." |
| 2:35 | ASHA | **Records** → status *Waiting for ANM review* | "Search and filters run on the server, scoped to her villages." |
| 2:50 | — | Settings → System status | "What's live, what's demo. Rules are demo values, not clinically validated." |

Fallbacks: if the microphone or network fails, **type** the same sentence — the planner is identical. If a step errors,
switch to the old visit form (**Record visit** in the menu); it now pins the programme and marks incomplete visits.

## 1. Where it runs and how to sign in

| | |
|---|---|
| Local URL | **http://localhost:8000** (API docs: http://localhost:8000/docs) |
| ASHA | `9800000002` |
| ANM | `9800000003` |
| Administrator | `9800000001` |
| Pending sign-up (for the "approve" step) | `9800000004` (already waiting) |
| OTP | Development mode: the 6-digit code is shown on the sign-in screen, labelled "development". No SMS is sent. |

All people, households, visits and facilities are **synthetic** and marked so on screen ("Hosahalli (synthetic)", Mysuru, Karnataka).

To reset the demo to a clean state before going on stage:

```bash
# Docker
docker compose down -v && docker compose up --build
# without Docker (from backend/)
psql -d asha_vaani -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public; CREATE EXTENSION vector;"
alembic upgrade head && python -m app.cli seed-finale && python -m app.cli ingest
```

Tip for the live demo: open the ASHA in a phone-size Chrome window (or a real phone over HTTPS) and the ANM in a second
**incognito** window side by side, so the live notifications are visible.

## 2. Five-minute demo script

| Time | Who | Do | Say |
|---|---|---|---|
| 0:00 | — | Show the sign-in screen | "ASHA workers spend hours a day on paper registers. ASHA Vaani lets them speak the visit instead." |
| 0:15 | ASHA | Sign in with `9800000002`, enter the on-screen code | "Phone-number sign-in. In production this is an SMS OTP; new users wait for administrator approval." |
| 0:30 | ASHA | On **Today**, show the *Where am I? · Language* card → tap **Use my location** (or search "Mysuru" in the top-bar location chip) | "We read GPS only when she taps. It resolves state, district and village and recommends the language of that exact place — Kannada here, with Marathi in Belagavi, Nepali in Darjeeling. All 36 states and UTs, 23 languages." |
| 0:50 | ASHA | Tap **Use ಕನ್ನಡ** | "Screens switch to Kannada; dictation, read-back and dates use kn-IN. Languages without reviewed screen translations keep English screens but still dictate in their own language — we don't pretend." |
| 1:05 | ASHA | **Map** → search *Mysuru* → **Set as start** → **Find** facilities → choose house *Meghana Rao* → **Save start point as this house** → tick 3 houses → **Plan route** | "Verified facilities are green, OpenStreetMap ones are marked not verified. The route shows distance, time, stops and any house skipped because it has no location." |
| 1:40 | ASHA | **Record visit** → *Kavya Hegde* or *Meghana Rao* → choose **Browser dictation**, speak in Kannada (or type `BP 168 by 112, 8 months, severe headache and blurred vision, iron tablets given`) → **Fill the form** | "Speak naturally. The form fills itself: BP, pregnancy month, symptoms, medicines." |
| 2:05 | ASHA | Show the extracted form, tap the read-back button, tick *I checked this with the person*, **Save visit** | "Nothing is saved until she confirms. The server re-validates every value and rejects impossible ones." |
| 2:20 | ASHA | Show the **Server rule check** card | "Deterministic rules, not AI: what was observed, which rule fired, why it matters, the MoHFW guideline it comes from, what to do next, and whether to refer." |
| 2:40 | ANM | Second window: sign in `9800000003` → **Flagged visits** | "The ANM sees it live, no reload." |
| 2:55 | ASHA→ANM | ASHA: **Prepare referral** → confirm → **Send referral**. ANM: open it → **Mark acknowledged** → type a message → **Send** → set a date → **Mark follow-up assigned** | "Referral lifecycle with a message thread and audit trail: sent, acknowledged, under review, follow-up assigned, resolved." |
| 3:30 | ASHA | **Mark resolved**. Then turn Wi-Fi off (or DevTools → Offline), record a short visit, turn it back on | "Offline she keeps working; the record is queued on the phone and sent exactly once when the network returns." |
| 3:55 | ASHA | **Ask Vaani**: "schemes for Kavya" | "Vaani tells her which government schemes this woman qualifies for — PMSMA on the 9th, JSY, JSSK, PMMVY — with documents to collect and the official source, and reads it aloud for the family." |
| 4:15 | ASHA | **Health guide**: "What are the danger signs in pregnancy?" | "Answers come only from approved guidelines, with citations. It never diagnoses or prescribes, and says when the answer isn't in the guidance." |
| 4:30 | Admin | Sign in `9800000001` → **Approve** the pending user → **Facilities** → **Verify** *Sub-centre Kalludi* → **Documents** → upload `backend/knowledge/demo/synthetic_guideline.pdf` → **Reports** → **CSV** | "Administrators approve users and roles, verify facilities, add official guideline PDFs with page citations, and export de-identified reports — no names, no phone numbers." |
| 4:55 | — | Close | "Less paperwork, more care. Built for every state of Bharat." |

The full 30-step flow from the brief maps onto these screens; every step was run in the automated browser test (see `docs/e2e-results.txt`).

## 3. Ninety-second pitch

> India has about a million ASHA workers. They are the health system's front door for pregnant women, newborns and the
> elderly — and they spend a large part of every day filling paper registers, in a language and script that often isn't
> their own.
>
> **ASHA Vaani** turns a spoken visit into a structured record. The ASHA speaks in Kannada, Hindi, Telugu or any of 23
> Indian languages — the app picks the right language from her GPS location anywhere in India. The form fills itself, she
> confirms it, and the server checks it against MoHFW guideline rules. If the blood pressure is dangerous, she sees exactly
> why, what to do next and the guideline it comes from — and her ANM is alerted live, with a referral she can track to
> resolution.
>
> It works offline and syncs exactly once. It tells her which government schemes a family qualifies for — PMSMA, JSY,
> JSSK, PMMVY, Ayushman Vay Vandana — and what documents to collect. Health questions are answered only from approved
> guidelines, with page citations.
>
> And it is honest: AI never sets thresholds, never diagnoses, never prescribes; nothing is saved or sent without her
> confirmation; patient records never go to an AI model; administrator reports are de-identified.
>
> Less paperwork. Faster referrals. Care in her own language.

## 4. Architecture

```
Phone / desktop browser — React + Vite PWA (installable)
  • IndexedDB cache + outbox (offline, op_id idempotency)   • service worker (app shell + viewed map tiles)
  • Web Speech dictation in the chosen locale (kn-IN …)      • on-device extraction preview + read-back
  • location → language engine (same JSON as the server)     • Leaflet map, tiles via same-origin proxy
        │  HTTPS JSON · short-lived access token + rotating refresh token · Server-Sent Events for live updates
        ▼
FastAPI (Python) ───────────────────────────────── PostgreSQL 16 + pgvector (SQLAlchemy 2, Alembic)
  auth (dev OTP | Firebase | Twilio) · roles + village catchment checks on every query · audit log
  clinical rules (deployment.json, deterministic) · referrals state machine · /api/sync exactly-once replay
  languages: 36 states/UTs × 23 languages + district overrides (src/config/india_languages.json)
  schemes: deterministic eligibility (src/config/schemes.json) with official sources
  guideline RAG: PDF → page chunks → BM25 (+ optional e5 embeddings) → cited extractive answer (+ optional LLM, cited-or-rejected)
  geo proxy: Nominatim search/reverse, Overpass facilities, OSRM routes, OSM tiles — each with a labelled fallback
  speech proxy: Sarvam / Whisper / Google / Wispr Flow API — keys stay on the server, off until data-processing approval
```

## 5. Verification matrix

**Verified live** = ran for real in this build environment (real PostgreSQL, real browser, real API).
**Verified with mocks** = our request/response and failure handling tested against recorded-shape fakes; the live service was not reachable or needs an account.
**Credential-dependent** = implemented, needs the owner's account/key before it can work.
**Requires field validation** = works technically; needs health-staff or user validation before real use.

| Feature | Verified live | Verified with mocks | Credential-dependent | Requires field validation |
|---|:-:|:-:|:-:|:-:|
| Phone sign-in with dev OTP: expiry, attempt limit, resend timer, per-number and per-IP limits, refresh/logout, pending approval | ✅ pytest + browser | | | |
| SMS OTP via Firebase / Twilio | | ✅ | ✅ Firebase or Twilio account | |
| Roles, admin-only role/village assignment, catchment isolation (API + assistant + sync), encrypted + masked phones, audit log | ✅ pytest + browser | | | |
| Households, people, consent, duplicate check, version conflicts | ✅ pytest | | | |
| Location → language for all 36 states/UTs, district overrides, order explicit → GPS/village → browser → popular → English, custom BCP-47, persisted | ✅ pytest + vitest + browser | | | ✅ language order per district with local staff |
| GPS → state/district/place | ✅ browser with emulated GPS (offline-gazetteer fallback) | ✅ Nominatim parsing | | ✅ on real phones |
| Place search (villages, towns, districts, states, facilities) | ✅ facility + offline gazetteer path | ✅ Nominatim (`countrycodes=in`) | | |
| Map tiles via same-origin proxy + disk cache + service-worker cache | ✅ proxy, cache and failure path | ✅ upstream tile fetch (tile.openstreetmap.org blocked here) | | |
| Nearby facilities: verified vs unverified labels, radius | ✅ saved facilities | ✅ Overpass | | ✅ facility list by the district |
| Route planning: distance, time, stops, skipped houses | ✅ straight-line fallback | ✅ OSRM parsing | | |
| Kannada (any locale) browser dictation: locale passed, errors mapped, typed text preserved | ✅ locale + append (browser test double for the speech engine) | | | ✅ recognition quality on real phones/mics |
| Wispr Flow app mode: focus box, language instructions, Hindi-script warning with retry | ✅ browser | | | ✅ with the Wispr Flow app installed |
| Server speech-to-text (Sarvam/Whisper/Google) and Wispr Flow API | | ✅ | ✅ API key + `DATA_PROCESSING_APPROVED=true` | ✅ |
| Visit extraction → review → confirmation → server revalidation → rule alert with observation, rule, why, source, next step, referral/ANM review | ✅ pytest + browser | | | ✅ thresholds and wording by clinicians |
| Live ANM queue, notifications, review notes, messages (SSE) | ✅ browser, ~110 ms | | | |
| Referral lifecycle Sent → Acknowledged → Under review → Follow-up assigned → Resolved, thread, audit | ✅ pytest + browser | | | |
| Offline queue, dependent replay, exactly-once, conflict states, Sync now | ✅ pytest + browser | | | |
| Guideline assistant: cited answers, "not found", urgent + prescribing detection | ✅ pytest + browser (bundled summary pack) | | | ✅ summaries reviewed against official PDFs |
| Admin PDF upload → page citations | ✅ pytest + browser (synthetic 3-page PDF, page 2 cited) | | | |
| LLM-written answers / LLM routing | | ✅ (cited-or-rejected) | ✅ LLM key | |
| Vector search (multilingual-e5 + pgvector) | | | ✅ model download or embeddings API | |
| Vaani: today's visits, find person, vaccinations, nearest centre, messages, health questions, propose visit/referral, **schemes** | ✅ pytest + browser | | | |
| Government scheme helper (PMSMA, JSY, JSSK, PMMVY, U-WIN, HBNC, PM-JAY 70+, NCD 30+, ABHA) | ✅ pytest + browser | | | ✅ amounts/eligibility with the state NHM (reviewed Dec 2026) |
| Admin: approve users, verify facilities, create villages anywhere in India, de-identified CSV | ✅ pytest + browser | | | |
| No page-level horizontal overflow, 320–1920 px, ASHA/ANM/admin | ✅ browser (8 widths) | | | |
| Dark mode, large touch targets, accessible labels | ✅ present | | | ✅ accessibility audit with users |
| Public HTTPS deployment | | | ✅ Render (or other) account — blueprint included | |

## 6. Known limitations

- **Screen translations**: full for English, Hindi, Kannada, Telugu, Marathi. The other 18 languages use English screens
  (with a notice) while dictation, read-back voice and dates use that language. Kannada/Hindi/Telugu/Marathi strings need a
  native-speaker review before field use.
- **Browser dictation** depends on the browser (Chrome/Edge on Android and desktop work best) and needs internet; Indian-language
  support varies by device. Offline, the ASHA types or uses her keyboard's voice typing.
- **Map services** use the public OpenStreetMap servers, which have fair-use limits. For a real deployment, host your own
  tile/Overpass/OSRM servers or use a commercial provider. In this build environment those hosts were blocked, so the
  live map, live search and road routing were verified only through mocks and the labelled fallbacks.
- **Free Render plan**: the service sleeps after ~15 minutes idle (first request ~1 minute) and the free database expires after 30 days.
- **Development OTP** shows the code on screen. Use it only with synthetic data. Production refuses to start with it.
- **Clinical rules and scheme details** are a starting point from public MoHFW/NHM guidance, not clinically validated.
  This is not a certified medical device.
- Wispr Flow's public API details should be confirmed against Wispr's current documentation before enabling `STT_PROVIDER=wispr`.
