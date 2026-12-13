# Baseline audit — v2.1 → 3.0 (2026-12-12)

Starting point: the v2.1 finale build (React/Vite PWA + FastAPI + PostgreSQL/pgvector, Alembic 0001–0002).
Everything below was checked by running the code, not by reading the README.

## Tests at baseline (real output)

| Check | Result |
|---|---|
| `pytest -q` (real PostgreSQL) | **93 passed** |
| `npm test` (vitest) | 38 passed |
| `npm run typecheck` / `npm run build` | clean / OK |
| `alembic check` | in sync |
| Browser E2E (`tools/e2e.mjs`) | 24/24 (v2.1 run) |

## What worked
Phone OTP sign-in with approval, village scope, ANC/PNC/NCD visit form with deterministic rules and sources,
live ANM notifications (SSE), referrals with status history, offline outbox with exactly-once sync, map, schemes,
RAG with citations, location → language engine, synthetic demo seed.

## Gaps found (all addressed in 3.0 unless marked)

| # | Gap | Where | 3.0 |
|---|---|---|---|
| 1 | Only three programmes; no Family/household survey programme | models, UI | FAMILY programme, `family_surveys` table with history + version |
| 2 | Home had no programme overview; counts not visible | `Today.tsx` | Four programme cards, counts from `/api/programmes/summary` |
| 3 | No server-side records search/filter/pagination | — | `/api/records` (programme, q, village, status, dates, pages) |
| 4 | Voice = one visit per utterance, extraction only in the browser | `extractionEngine.ts` | Server planner: multi-intent, clarifications, confirm, receipts |
| 5 | Visit form defaulted to the person's **first** programme | `RecordVisit.tsx` | Programme pinned from route, or asked when ambiguous |
| 6 | Re-dictating "no headache" after "headache" kept **both** (set union) | `RecordVisit.tsx` | Latest statement wins |
| 7 | Visits with missing mandatory fields saved as if complete | `RecordVisit.tsx`, API | `status=incomplete` + `missing_fields`, shown everywhere |
| 8 | Editing after ticking "confirmed" kept the confirmation | `RecordVisit.tsx` | Any edit withdraws confirmation |
| 9 | Saved visits could not be corrected | — | `POST /api/visits/{id}/correct` → immutable revision, reason, re-check, re-alert |
| 10 | No alert lifecycle for ANMs | — | `alerts` table, acknowledge → resolve (note required) |
| 11 | No vaccination records (only appointments) | — | `vaccinations`, duplicate-dose guard, reconciles the due appointment |
| 12 | Nearby search used Python distance only | `geo.py` | PostGIS `ST_DWithin` on a GiST index when PostGIS exists, Haversine otherwise |
| 13 | Sarvam STT model saaras:v3 / no code-mix mode | `speech.py` | saaras:v4 `mode=codemix`, explicit v3 fallback; bulbul:v4-flash |
| 14 | No provider failover, no local-only mode | — | `STT_FAILOVER`, local faster-whisper, `LOCAL_ONLY` |
| 15 | No Supabase option | — | Token-exchange adapter (JWKS/HS256, iss/aud/exp), deny-all RLS SQL |
| 16 | Thresholds editable only in a JSON file | — | Config versions: ANM proposes, a different admin approves, rollback |
| 17 | No voice benchmark | — | 125 dev + 40 held-out synthetic cases, `tools/benchmark.py` |
| 18 | Real-audio evaluation | — | **Not done** — needs ≥40 consented real recordings (see TEST_REPORT) |

Migrations in 3.0 are additive only (`0003_finale_programmes_voice_actions`): new tables and nullable/defaulted columns;
downgrade → upgrade round-trip verified.
