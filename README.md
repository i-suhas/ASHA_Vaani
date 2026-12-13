# ASHA Vaani — finale edition (v3.0)

Voice-first field-health app for **ASHA workers**, **ANM supervisors** and **administrators** anywhere in India.
The ASHA speaks the visit in her own language, the form fills itself, she confirms it, the server applies MoHFW guideline
rules, and the ANM is alerted live. It works offline and tells families which government schemes they qualify for.
Built with purpose by **Team_VoiceCode**.

> **For the finale:** demo logins, the 5-minute script, the 90-second pitch, architecture and the verification matrix are in
> **[docs/FINALE.md](docs/FINALE.md)**. Browser test results: [docs/e2e-results.txt](docs/e2e-results.txt). Screenshots: [docs/screenshots](docs/screenshots).
> All demo data is synthetic. This is not a certified medical device.
>
> **New in 3.0:** four programme cards (ANC · PNC/Immunisation · NCD · Family survey) with live counts; *Speak a task* — one
> code-mixed sentence becomes several checked actions (visit + follow-up + "who is due tomorrow?") that are saved only after a
> spoken or tapped "yes", with receipts; server-side records search; visit corrections with immutable history; ANM alert inbox;
> vaccinations; family surveys; PostGIS nearby; Sarvam saaras:v4 code-mix + bulbul:v4-flash; optional Gemini Flash-Lite / local
> Qwen 3 intent labels; local Whisper + failover; Supabase sign-in adapter + deny-all RLS; threshold versions with approval.
> Audit: [docs/BASELINE_AUDIT.md](docs/BASELINE_AUDIT.md) · results: [docs/TEST_REPORT.md](docs/TEST_REPORT.md) · one-pager: [docs/JURY_BRIEF.md](docs/JURY_BRIEF.md).

## Quick start (pick one)

### A. Docker — one command (Windows, macOS, Linux)

Install [Docker Desktop](https://www.docker.com/products/docker-desktop/), then in this folder:

```bash
docker compose up --build
```

Open **http://localhost:8000**. The synthetic finale demo is loaded automatically.

| Role | Phone | Code |
|---|---|---|
| ASHA | `9800000002` | shown on screen ("development") |
| ANM | `9800000003` | shown on screen |
| Administrator | `9800000001` | shown on screen |
| Pending sign-up | `9800000004` | approve it as administrator |

Reset to a clean demo: `docker compose down -v && docker compose up --build`.

### B. Without Docker

Requirements: Python 3.11+, Node 18.18+, PostgreSQL 16 with pgvector
(Linux `apt install postgresql-16-pgvector`; macOS `brew install postgresql@16 pgvector`; Windows: the EDB installer + pgvector, or use option A).

```bash
# 1. database (once)
createuser -P asha            # password: asha  (or set DATABASE_URL to your own)
createdb -O asha asha_vaani
psql -d asha_vaani -c "CREATE EXTENSION vector"

# 2. everything else: installs, writes backend/.env, migrates, seeds, builds the PWA, starts on :8000
./scripts/run-local.sh                 # Linux / macOS
powershell -ExecutionPolicy Bypass -File scripts\run-local.ps1     # Windows
```

Manual steps, if you prefer:

```bash
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env        # then set SECRET_KEY, FIELD_ENCRYPTION_KEY, AUTH_PROVIDER=dev, EMBEDDINGS_PROVIDER=none, DATABASE_URL
alembic upgrade head
python -m app.cli seed-finale        # synthetic Karnataka villages + judge-mode cases + demo numbers
# python -m app.cli reset-demo --yes # before going on stage: deletes ONLY synthetic records and reseeds
python -m app.cli ingest             # guideline summaries (+ any PDFs in knowledge/pdfs)
uvicorn app.main:app --port 8000

# second terminal, repo root
npm ci
VITE_API_BASE=same-origin npm run build     # FastAPI then serves the PWA on :8000
# or live-reload dev UI:  VITE_API_BASE=http://localhost:8000 npm run dev   → http://localhost:5173
```

**On a phone:** microphone and GPS need HTTPS. Use the free Render deploy below, or a tunnel
(`cloudflared tunnel --url http://localhost:8000`) and open the HTTPS address.

## Deploy free (Render) — about 10 minutes

1. Create a GitHub repository and push this folder to it (`git init && git add . && git commit -m "ASHA Vaani" && git push`).
2. Sign in at [render.com](https://render.com) with GitHub (free, no card needed for the free plan).
3. **New → Blueprint** → pick your repository → Render reads [`render.yaml`](render.yaml) → **Apply**.
4. Wait for the build (~5–8 minutes). It creates a free PostgreSQL database and a free web service, runs migrations and
   loads the synthetic demo.
5. Open the `https://asha-vaani-….onrender.com` link and sign in with the demo numbers above.

Free-plan limits: the service sleeps after ~15 minutes without traffic (the next visit takes ~1 minute to wake — open it a
few minutes before you present) and the free database expires after 30 days. The free blueprint uses on-screen
development OTP with synthetic data; for real users use [`render.production.yaml`](render.production.yaml) and
[docs/CREDENTIALS.md](docs/CREDENTIALS.md).

Other hosts: any Docker host works (Railway, Fly.io, Google Cloud Run, a VM). Provide `DATABASE_URL` for a Postgres with
pgvector (Neon and Supabase free tiers support it), and set `ENV=demo AUTH_PROVIDER=dev SEED_DEMO=true` for a demo.

## What's in it

| ASHA (phone) | ANM (phone or desktop) | Administrator |
|---|---|---|
| Sign in with phone + OTP; new users wait for approval | Live queue of flagged visits (no reload) | Approve sign-ups; assign roles and villages (no one chooses their own) |
| **Location → language**: GPS (or place search) finds state, district, village and recommends that region's languages with the reason; 23 languages, all 36 states/UTs, district overrides, custom BCP-47 locales | Review notes, replies, worker activity, village coverage, overdue referrals | Create villages anywhere in India |
| **Voice**: browser dictation in the chosen locale (kn-IN, hi-IN …), server speech-to-text, Wispr Flow API, or Wispr Flow app / keyboard dictation, with a warning when the text comes out in the wrong script | Referral inbox: acknowledge → under review → assign follow-up → resolve, with a message thread | Verify facilities (OpenStreetMap ones stay "not verified" until then) |
| Form fills itself from speech; read-back; explicit confirmation; server re-validation | Dashboard: visits by risk, referrals by status, vaccinations due | Upload official guideline PDFs (page-cited answers) |
| Deterministic risk alerts: observed values, rule, why it matters, guideline source, what to do next, referral vs ANM review | | De-identified reports and CSV (no names, no phone numbers) |
| Map of India: place/facility search, verified vs unverified facilities, radius, save house location, visit route with skipped houses; tiles via a same-origin cached proxy | | Audit log |
| **Government schemes** per person (PMSMA, JSY, JSSK, PMMVY, U-WIN, HBNC, PM-JAY 70+, NCD 30+, ABHA): why, documents, steps, official source, read aloud | | |
| Vaani assistant: today's visits, find a person, vaccinations, nearest centre, ANM messages, health questions, schemes, prepare a visit or referral (always confirmed on the normal screen) | | |
| Offline: cached records, queued actions, exactly-once sync, conflict states, Sync now | | |

## Tests

```bash
cd backend && pytest -q                 # 124 tests on real PostgreSQL (TEST_DATABASE_URL, default asha_vaani_test)
cd backend && alembic upgrade head && alembic check
cd backend && PYTHONPATH=. python ../tools/benchmark.py dev       # voice planner benchmark (125 synthetic cases)
cd backend && PYTHONPATH=. python ../tools/benchmark.py heldout   # 40 held-out cases (report only, never tuned on)
npm test                                # 38 tests (extraction, rules, language engine, script detection)
npm run typecheck && npm run build
# browser E2E (31 steps, two live sessions): fresh DB + seed-finale + ingest, server started with
#   ENV=development AUTH_PROVIDER=dev OTP_RESEND_SECONDS=0 OTP_MAX_REQUESTS_PER_HOUR=1000
node tools/e2e.mjs http://localhost:8000 [screenshotDir]
```

Windows (PowerShell): replace `PYTHONPATH=. python` with `$env:PYTHONPATH='.'; python`, and `source .venv/bin/activate`
with `.venv\Scripts\activate`. Results of the last run are in [docs/TEST_REPORT.md](docs/TEST_REPORT.md).

## Configuration

`backend/.env.example` lists every variable. Key ones:

| Variable | Default | Meaning |
|---|---|---|
| `ENV` | `development` | `development` / `test` / `demo` (public demo with synthetic data) / `production` |
| `AUTH_PROVIDER` | `firebase` | `dev` shows the OTP on screen (refused in production); `firebase` or `twilio` for real SMS |
| `SEED_DEMO` | — | `true` loads the synthetic finale demo at container start (idempotent) |
| `DATA_PROCESSING_APPROVED` | `false` | must be `true` before any cloud speech or LLM call is made |
| `SARVAM_API_KEY`, `WISPR_API_KEY`, `LLM_API_KEY` | empty | optional providers; the app says clearly when one is not configured |
| `TILE_URL`, `NOMINATIM_URL`, `OVERPASS_URL`, `OSRM_URL` | public OSM | point these at your own servers for production |

## Data and safety rules built in

- Synthetic records only for demonstrations (`is_synthetic`, shown on screen).
- Nothing is saved, changed, shared or sent without an explicit confirmation by the user.
- AI never sets thresholds, diagnoses or prescribes. Alerts come from the rule file; the assistant only chooses among allow-listed tools.
- Patient records are never sent to an LLM; names are removed from questions before any LLM call.
- Phone numbers are always encrypted at rest and masked in lists; no API keys in the browser; raw audio is not stored.
- Location is read only when the user taps a location button.

## Repository map

```
backend/app/            FastAPI: config, models, security, routers/, services/ (languages, schemes, geo, rag, speech, clinical), cli.py
backend/migrations/     Alembic (0001 schema, 0002 user locale)
backend/tests/          pytest (PostgreSQL)
backend/knowledge/demo/ synthetic guideline PDF for the upload demo
src/app/                PWA: api client, offline store, live events, languages.ts, screens/, ui/
src/config/             deployment.json (rules, lexicon), india_languages.json, schemes.json, knowledge.json
tools/                  e2e.mjs (browser test), overflow-debug.mjs, make_synthetic_guideline_pdf.py
scripts/                run-local.sh / run-local.ps1
docs/                   FINALE.md, CREDENTIALS.md, INTEROPERABILITY.md, e2e-results.txt, screenshots/
render.yaml             free demo blueprint · render.production.yaml for real deployments
```
