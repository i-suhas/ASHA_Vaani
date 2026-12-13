# ASHA Vaani — PRD

## Original problem statement
"the project is working and make sure map is accurate in it, and need to deploy this with simpler authentication page"
(Uploaded: asha-vaani-finale-v3.3.zip — ASHA Vaani, a voice-first field-health app for ASHA workers, ANM supervisors and administrators in India. Team_VoiceCode finale edition.)

User choices confirmed:
1. Map issue focus: **place or address names wrong or vague**
2. Simpler sign-in: **keep OTP but auto-fill the code for demo accounts**
3. Keep the **synthetic Karnataka demo data**
4. Deployment: **prepare the project's own Render blueprint + exact steps** (the workspace Publish button only builds Expo/React-Native apps and does not fit this Vite PWA + PostgreSQL project)

## User personas
- **ASHA worker (Savitri, phone)** — voice-first visit recording in her own language, accurate GPS/places, facilities and routes in the field, works offline
- **ANM supervisor (Nirmala)** — live queue of flagged visits, referral inbox, worker activity, village coverage
- **Block administrator** — approves sign-ups, assigns roles/villages, verifies facilities, audit log, de-identified reports

## Architecture (as running in this workspace)
- **Frontend:** Vite + React + TypeScript PWA (installable, offline service worker, Leaflet map) — built to `/app/frontend/dist`, served on port 3000 by `/app/frontend/serve.cjs` (SPA fallback; the Expo/Metro service is intentionally retired for this project)
- **Backend:** FastAPI (`/app/backend`, `server.py` shim so supervisor's `uvicorn server:app` runs it on port 8001) — all routes under `/api/*` matching the platform ingress
- **Database:** PostgreSQL 16 + pgvector (installed in-container), SQLAlchemy + Alembic migrations, seeded synthetic demo (`seed-finale` + `ingest`)
- **Map stack (all free, no API keys):** Nominatim (reverse geocoding + search), Wikimedia raster basemap via same-origin cached proxy (`/api/tiles`), OSRM (routing), Overpass with Nominatim bounded-search fallback (facilities)
- **Auth:** phone + OTP, provider `dev` in demo (code shown on screen and auto-filled); firebase/twilio/supabase adapters for production

## Core requirements (static)
- Accurate location: real street/locality/village/district/state/PIN from OpenStreetMap, honest "unknown/approximate" states offline
- One-screen OTP sign-in; server-side role assignment; new numbers wait for admin approval
- Voice-first visit recording with server-side rule validation (ANC/PNC/NCD/Family survey)
- Referrals, alerts, schemes guidance, Vaani assistant, offline sync, admin verification of facilities

## What's been implemented (2026-12-13)
- **Project migrated into the Emergent workspace**: frontend + backend laid out to match platform routing (`/` → 3000 PWA, `/api/*` → 8001 FastAPI); PostgreSQL 16 + pgvector installed and seeded; protected `.env` files preserved
- **Map accuracy fixes** (the user's core ask):
  - Root-caused and fixed Nominatim 403 (blocked User-Agent pattern) → URL-style UA; live precise addresses now (e.g. "Sayyaji Rao Road, Vani Vilas, Mysuru, Karnataka, 570001")
  - Tile server: OSM official blocked from datacenter IPs and CARTO now requires keys → switched to **Wikimedia raster basemap** (OpenStreetMap data, free) with polite 2 req/s upstream throttling + disk cache; attribution updated
  - Overpass unreachable from pod + flaky mirrors → hardened JSON parsing (no more 500s) and added **Nominatim bounded-search facility fallback** (99 real facilities verified near Mysuru, honest warning label)
  - **Region-aware place search**: same-name villages ranked by the worker's assigned district → state → distance; district names normalized ("Mysuru District" → "Mysuru"); place-card dedupes locality/village
  - **Map added to the mobile bottom navigation** for ASHA (was desktop-only) — Programmes still reachable from Today's programme cards
- **Simpler sign-in**: demo-account OTP **auto-filled** with a one-line hint in 5 languages (en/hi/kn/te/mr); manual phone+OTP flow unchanged; new testIDs (login-phone-input, login-send-button, login-otp-input, login-verify-button, otp-autofilled)
- **Deployment prepared**: `render.yaml` + `render.production.yaml` updated (TILE_URL, OSM_USER_AGENT guidance), `/app/DEPLOY-STEPS.md` with exact steps; `/app/memory/test_credentials.md` updated
- **Self-healing preview**: cron watchdog keeps the PWA on port 3000 across restarts
- **Verification**: 165/165 backend pytest, 38/38 frontend vitest, typecheck clean, live curl checks (health, OTP, reverse geocode, search ranking, tiles, OSRM route), and 3 testing-agent rounds — final round passed the complete mobile flow end-to-end

## Round 2 (2026-12-13, later) — demo sign-in redesign + Lucknow demo + mobile polish
- **Sign-in redesigned to the user's mockup**: role tabs → User ID dropdown (ASHA-LKO-017 — Savitri (Lucknow, UP) / ANM-LKO-005 — Nirmala / ADM-LKO-001 — Block admin) → PIN field auto-filled → hint "Demo PIN: ASHA 1111 · ANM 2222 · Supervisor 3333" → Continue →. New backend `POST /api/auth/demo/login` (demo environment only, refused in production, rate-limited, constant-time PIN compare); `/api/auth/config` serves the demo login list; phone+OTP flow preserved for real deployments
- **Demo data moved to Lucknow UP** (per mockup): seeded "Gomti Nagar (synthetic)", Lucknow, Uttar Pradesh — 8 synthetic people, 5 houses with saved GPS (3 unlocated to demo the capture flow), 2 overdue + 2 due-today tasks; users renamed to the mockup identities; old Karnataka assignments retired
- **Mobile responsiveness verified everywhere**: automated audit at 320 px and 390 px — every screen of all three roles (Today, Map, Speak, Referrals, Ask Vaani, ANM dashboard/alerts/review, Admin/reports) has zero horizontal overflow
- **Verification round 2**: 165/165 pytest, 38/38 vitest, typecheck clean; testing agent iteration 4 passed all checks (mockup match, role switching, one-tap login, wrong-PIN error, map + locate, responsiveness)

## Prioritized backlog
- **P0** (none — all user asks delivered and verified)
- **P1**
  - Real SMS sign-in for production (Firebase/Twilio/Supabase adapter already in code; needs provider credentials + DATA_PROCESSING_APPROVED review)
  - Self-hosted Nominatim/OSRM/Overpass for production scale (documented in DEPLOY-STEPS.md)
  - Installable PWA walkthrough for field phones (Android/iOS add-to-home-screen)
- **P2**
  - Route optimization preferences (walking vs two-wheeler profiles)
  - Offline tile packs for assigned villages (service worker caches viewed tiles today)
  - Admin facility-verification workflow on mobile

## Next tasks
1. Deploy to Render following /app/DEPLOY-STEPS.md (GitHub → Blueprint → Apply)
2. Test on a real Android/iPhone over HTTPS (mic + GPS need it)
3. Add real SMS provider keys for production sign-in
4. Collect feedback from one real ASHA/ANM pair on place-name accuracy in their district
