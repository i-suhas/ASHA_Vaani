# Test report — ASHA Vaani 3.3 (run 2026-12-13, build machine)

**3.3 results:** pytest **165 passed**, vitest **38 passed**, build clean, browser e2e **41/41** on a fresh DB. Live OpenStreetMap hosts were
blocked on the build machine (recorded responses + offline fallback tested). No real phone was available. Details: [CHANGES-v3.3.md](CHANGES-v3.3.md).

# Test report — ASHA Vaani 3.2 (run 2026-12-13, build machine)

**3.2 results:** pytest **167 passed**, vitest **38 passed**, typecheck + build clean, browser e2e **39/39** on a fresh DB
([e2e-results.txt](e2e-results.txt)), benchmark dev 100 % / held-out 82.5 % with 0 false writes. Google Maps: mocked HTTP only.
Details: [CHANGES-v3.2.md](CHANGES-v3.2.md). Earlier reports follow.

# Test report — ASHA Vaani 3.1 (run 2026-12-12, build machine)

**3.1 results:** pytest **127 passed**, vitest **38 passed**, typecheck + build clean, browser e2e **35/35** on a fresh DB
([e2e-results.txt](e2e-results.txt)), benchmark dev 100 % / held-out 82.5 % with 0 false writes. Details: [CHANGES-v3.1.md](CHANGES-v3.1.md).
The 3.0 report follows unchanged.

# Test report — ASHA Vaani 3.0 (run 2026-12-12, build machine, Asia/Kolkata clock)

All numbers below are real output from this build. Nothing external (Sarvam, Gemini, Ollama, Supabase, OSM tiles/routing)
was reachable or keyed on the build machine; those paths are covered by contract tests with recorded/mocked HTTP and are
marked as such.

## Summary

| Suite | Result | Command |
|---|---|---|
| Backend (pytest, real PostgreSQL 16.16 + pgvector + PostGIS 3) | **124 passed** (baseline was 93) | `cd backend && pytest -q` |
| Alembic | upgrade → downgrade → upgrade round-trip clean; `alembic check`: no new operations | `alembic check` |
| Frontend unit (vitest) | **38 passed** | `npm test` |
| Typecheck / production build | clean / OK | `npm run typecheck && npm run build` |
| Browser end-to-end, two live sessions (ASHA + ANM), fresh DB | **31/31 passed** — [e2e-results.txt](e2e-results.txt) | `node tools/e2e.mjs http://localhost:8000` |
| Voice benchmark, development set | **125/125** (100 %) | `python ../tools/benchmark.py dev` |
| Voice benchmark, held-out set | **33/40 (82.5 %), 0 false writes** | `python ../tools/benchmark.py heldout` |

## New backend tests (31)

- `test_voice_finale.py` (18): Kannada–English multi-intent with disambiguation → confirm → idempotent replay → correction → ANM alert;
  English example; Hindi negation; *"was Penta given?"* never records + vaccination reconciles the due appointment; incomplete visits;
  programme pin conflict; due tomorrow / reviews; IST midnight boundary; family survey + patch history; location consent + nearby;
  atomic rollback when the 2nd write fails; role + village scope; prompt injection proposes nothing; expired / cancelled / unclear
  confirmation; records do not leak across villages; LLM adapter (Gemini schema, 429 retry, timeout, local-only refusal) — **mocked HTTP**;
  Sarvam saaras:v4 multipart contract (webm, mode=codemix) — **mocked HTTP**; `/api/config/status` exposes no secrets.
- `test_supabase_auth.py` (6): HS256 + RS256/JWKS token exchange, wrong audience/issuer/expiry/signature/algorithm rejected,
  role claims in the token ignored (new users stay *pending*), phone already linked to another subject → 409, not configured → 503.
  **No live Supabase project was used.**
- `test_rls.py` (1): `supabase/rls.sql` applied in a rolled-back transaction; a non-privileged role with full table GRANTs reads 0 rows,
  updates/deletes 0 rows, inserts fail with a row-level-security error; the owner/API role is unaffected.
- `test_config_failover.py` (4): ANM proposes → proposal alone changes nothing → ANM cannot approve → admin approves → a 136/86 ANC visit
  becomes amber with rules version `+dbN` → rollback restores green; admin cannot approve own proposal; STT failover only on outage
  errors (504 → local Whisper), never on client errors (415).
- `test_voice_benchmark.py` (2): dev set ≥ 95 %, 0 false writes, 100 % abstention (regression guard); "Baby of Geetha Kumar" / "Geetha Kumar's baby" / "Geetha Kumar magu" resolve to the child record, not the mother (bug found while rehearsing the demo; held-out results unchanged after the fix).

## Browser end-to-end (31 steps)

Steps 1–16 are the v2.1 flows (sign-in, language by location, map, red-flag visit with rule source, live ANM notification, referral
lifecycle, offline exactly-once sync, role guards, no fake transcript without credentials, cited guidance, schemes, admin approval,
PDF citation, no horizontal overflow at 8 widths × all screens). New in 3.0:

17. Home shows four programme cards whose numbers equal `/api/programmes/summary`.
18. *"Lakshmi avara BP 150 by 100, Monday follow-up haaki, naale yaaru due?"* → asks which Lakshmi → tap Hosahalli → three tasks → Save → 2 receipts; follow-up row verified in the database.
19. Shortcut *What is due tomorrow* answers from the database without writing.
20. ANC programme page: four actions, server search, *Record visit* opens the form with ANC pinned and locked.
21. Records filter *waiting for review* matches the API total.
22. ANM alert inbox: acknowledge → resolve with note → visible under Resolved.
23. Family survey: Save disabled until consent; saved indicator appears in the household history.

External map services were blocked from the build machine (tile proxy returned 502, routing fell back to a straight-line estimate — the
app says so on screen). Tested in headless Chrome with a fake microphone/speech API: proves wiring, **not recognition quality**.

## Voice planner benchmark

Input is **synthetic typed / already-transcribed text** written by the team (no audio, no ASR, no LLM). Labels come from templates.
Clock fixed at Sat 12 Dec 2026 (next Monday = 14 Dec). "False write" = a write proposed for confirmation that should not exist.
Nothing is ever executed by the benchmark.

| Metric | Dev (125 cases, 82 code-mixed) | Held-out (40 cases, 25 code-mixed) |
|---|---|---|
| all_checks_pass | 100.0 % (n=125) | 82.5 % (n=40) |
| intent_exact_set | 100.0 % (n=125) | 82.5 % (n=40) |
| critical_fields | 100.0 % (n=86) | 100.0 % (n=24) |
| language_id | 86.4 % (n=125) | 70.0 % (n=40) |
| clarification | 100.0 % (n=4) | 100.0 % (n=2) |
| due_date | 100.0 % (n=12) | 0.0 % (n=3) |
| abstention | 100.0 % (n=8) | 100.0 % (n=3) |
| code_mixed_all_pass | 100.0 % (n=82) | 84.0 % (n=25) |
| False-write proposals | 0 | 0 |
| Planner latency p50 / p95 | 31.02 / 60.88 ms | 34.56 / 59.81 ms |

| Language | Dev | Held-out |
|---|---|---|
| en | 100.0 % (n=43) | 80.0 % (n=15) |
| hi | 100.0 % (n=27) | 71.4 % (n=7) |
| kn | 100.0 % (n=25) | 88.9 % (n=9) |
| te | 100.0 % (n=11) | 100.0 % (n=3) |
| mr | 100.0 % (n=10) | 100.0 % (n=3) |
| ta | 100.0 % (n=9) | 66.7 % (n=3) |

**How the held-out set was handled.** It was written before the first benchmark run and has not been used to change the planner or the
grammar. Run 1 ([heldout_run1.json](benchmark/heldout_run1.json)) had a labelling bug in the file itself: the *abstain* flag was set on
24 cases that expect a write. Only those labels were corrected (abstain ⇔ no expected intent) and the set was re-run with the same
code ([heldout_run2_labels_fixed.json](benchmark/heldout_run2_labels_fixed.json)). The dev set *was* used for tuning (grammar phrases
for Marathi/Telugu/Tamil symptoms, "review pending", today-words, and the rule that "…, review kavali" after a visit is an ANM alert).

Held-out misses (all safe failures — no wrong write):

| id | lang | text | outcome |
|---|---|---|---|
| h001 | en | Checked Kavya Hegde today, pressure 144 over 96 | expected record_visit; got daily_tasks, record_visit |
| h005 | en | see Lakshmi Gowda again on Monday, BP was 122/78 | expected create_followup, record_visit; got record_visit |
| h007 | en | list the visits waiting for ANM review | expected pending_reviews; got search_knowledge |
| h016 | hi | Lakshmi Gowda ka BP 122/78, agle Monday phir aana | expected create_followup, record_visit; got record_visit |
| h017 | hi | kal kaun kaun due hain | expected due_tomorrow; got search_knowledge |
| h023 | kn | Lakshmi Gowda BP 122/78, Monday matte banni | expected create_followup, record_visit; got record_visit |
| h035 | ta | naalaikku yaar yaar due? | expected due_tomorrow; got search_knowledge |

Patterns: follow-ups phrased without the word "follow-up" (*see again*, *phir aana*, *matte banni*) are dropped (the visit is still
proposed; the ASHA can add the follow-up); some "tomorrow" phrasings fall through to a knowledge question; a time word ("today") inside a
visit sentence added a read-only task list. Language ID on mixed text is 70 %; it only affects the reply language, never values.
A fresh held-out set is needed before quoting a new number after any fix to these patterns.

## Not tested / blockers (honest list)

| Item | Status |
|---|---|
| Real speech accuracy (WER, code-mixed audio) | **Not measured.** Needs ≥40 consented recordings from ASHAs (or role-play) per language; no audio was available. |
| Sarvam saaras:v4 / bulbul:v4-flash live | Contract-tested with mocked HTTP; needs `SARVAM_API_KEY` + `DATA_PROCESSING_APPROVED=true` to verify live. |
| Gemini 2.5 Flash-Lite / Ollama qwen3:4b live | Adapter contract-tested (mocked); off by default (`LLM_PROVIDER=none`). |
| Local faster-whisper | Code path present; package not installed in the build venv (`requirements-local-ai.txt`). |
| Supabase live project + frontend Supabase sign-in UI | Backend adapter only; the PWA still uses the existing OTP screen (Firebase / Twilio / dev). |
| PostGIS on Docker / Render | Docker image `pgvector/pgvector:pg16` has no PostGIS → nearby search uses the tested Haversine fallback (reported in System status). |
| Clinical validity of thresholds | Demo values only — must be reviewed by a clinician / state NHM before field use. |
| DPDP / ABDM compliance | Not claimed. |
