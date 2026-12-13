# Deploying ASHA Vaani — free Render blueprint (~10 minutes)

The Publish button on this workspace builds Expo/React-Native mobile apps, which does not fit this project
(it is a web PWA + FastAPI + PostgreSQL). The project already ships a ready Render blueprint — the easiest free deploy.

## What you need
- This project folder pushed to a GitHub repository (free account is enough)
- A free Render.com account (sign in with GitHub; no card needed for the free plan)

## Steps
1. **Push to GitHub.** From the project folder:
   ```bash
   git init && git add . && git commit -m "ASHA Vaani"
   git remote add origin https://github.com/<you>/asha-vaani.git && git push -u origin main
   ```
   (Or use Emergent's "Save to GitHub" if available on your plan.)
2. **Render → New → Blueprint**, pick the repo. Render reads `render.yaml` and creates:
   - a free PostgreSQL 16 database (pgvector-ready)
   - a free web service (Docker runtime) that builds the PWA, runs migrations, seeds the synthetic demo and serves everything on one URL
3. **Apply** and wait for the first build (~5–8 minutes).
4. Open the `https://asha-vaani-….onrender.com` URL — sign in with `9800000002` (the code appears on screen in demo mode).

## Demo logins (this build)
Sign-in screen: pick a role tab → User ID + PIN are pre-filled → **Continue**.
- ASHA worker: `ASHA-LKO-017` · PIN `1111` (Savitri, Lucknow UP)
- ANM: `ANM-LKO-005` · PIN `2222` (Nirmala)
- Supervisor: `ADM-LKO-001` · PIN `3333`
Demo sign-in is demo-environment only (refused in production). The default blueprint seeds the Karnataka demo; to demo the Lucknow village instead, run once on the Render shell:
`python -m app.cli seed-demo --village "Gomti Nagar (synthetic)" --district "Lucknow" --state "Uttar Pradesh" --lat 26.8467 --lng 80.9462 --asha-phone +919800000002 --asha-name "Savitri (Lucknow, UP)" --anm-phone +919800000003 --anm-name "Nirmala (Lucknow, UP)" --count 8`

## Included settings (already in render.yaml)
| Setting | Value | Why |
|---|---|---|
| `ENV=demo`, `AUTH_PROVIDER=dev` | on-screen OTP | demo only — never for real patients |
| `SEED_DEMO=true` | synthetic Karnataka demo | safe, no real data |
| `TILE_URL=https://maps.wikimedia.org/osm-intl/{z}/{x}/{y}.png` | Wikimedia basemap (OpenStreetMap data, free, no key) | cloud hosts get blocked by the official OSM tile server |
| `OSM_USER_AGENT` | identifies the app | required by Nominatim policy — replace the placeholder URL/contact with yours |
| `SECRET_KEY`, `FIELD_ENCRYPTION_KEY` | auto-generated | phone numbers encrypted at rest |
| `healthCheckPath=/api/health` | readiness probe | — |

Free-plan notes: the service sleeps after ~15 min idle (~1 min wake-up); the free database expires after 30 days.

## Going live with real users (summary)
Use `render.production.yaml` instead and see docs/CREDENTIALS.md:
1. Set `ENV=production`, `AUTH_PROVIDER=firebase` (or `twilio`/`supabase`) with real SMS credentials — `dev` OTP is refused in production.
2. Provide `BOOTSTRAP_ADMIN_PHONES=+91…` (that first number becomes the administrator who approves everyone else).
3. Use a paid/production Postgres with the pgvector extension.
4. Keep `TILE_URL` on Wikimedia (or self-host tiles); set `OSM_USER_AGENT` to your real app URL + contact per Nominatim policy.
5. Review `DATA_PROCESSING_APPROVED` before enabling any cloud speech/LLM provider (required by their data terms).

## Other hosts
Any Docker host works (Railway, Fly.io, Cloud Run, a VM): provide `DATABASE_URL` for a Postgres with pgvector and the same env vars as above.
