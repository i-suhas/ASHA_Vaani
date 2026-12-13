# ASHA Vaani 3.0 — jury brief (one page)

**Problem.** India has over 10 lakh ASHA workers (PIB, Jan 2025; verify the latest figure before stage). Each visit is written
into several paper registers and then re-typed into apps. Time spent on paperwork is time not spent with families.

**What we built.** A voice-first field app where an ASHA says the whole task, in her own language or a mix, and the system
turns it into checked records — only after she confirms.

> "Lakshmi avara BP 150 by 100, Monday follow-up haaki, naale yaaru due?"

1. The server splits this into three tasks: record an ANC visit (BP 150/100), schedule a follow-up (Mon 14 Dec), and *who is due tomorrow?*
2. Two Lakshmis exist → it asks "Hosahalli or Kalludi?" (one tap or one spoken word).
3. The question is answered at once; the two writes wait for **"ಹೌದು / haan / yes"** or a tap.
4. One transaction saves both, returns receipts, raises an alert for the ANM (BP ≥ 140/90 in pregnancy, rule + source shown).
   Repeating the same request cannot save twice (idempotency key).

**Four programmes, one home screen.** Pregnancy (ANC), Immunisation (PNC), BP screening (NCD), Family survey — each card shows
live database counts and opens Add / Edit / View / Record visit. Records search and filters run on the server.

**Safety by design**
- Rules, not a chatbot, decide values: BP, gestational age (weeks or months kept as said), sugar, Hb, vaccines, negation ("tale novu illa").
- An optional small LLM (Gemini Flash-Lite or local Qwen 3 via Ollama) may only *label an intent* from a closed list with verbatim evidence; it never writes, never sees names (masked).
- "Was Penta given?" is a question — it never records a vaccine. Prompt-injection text proposes nothing.
- Every correction keeps the original (immutable revisions + reason). Every write has an audit row and a receipt.
- Cloud speech/LLM are off until the deployer confirms a data-processing agreement; `LOCAL_ONLY=true` blocks every cloud call.
- Supabase option: token exchange only; roles never come from the token; deny-all RLS for browser roles.
- Threshold changes: ANM proposes with a source, a *different* admin approves, one-click rollback.

**Evidence (run on 2026-12-12; details in TEST_REPORT.md)**
- Backend tests on real PostgreSQL + PostGIS: 124 passed. Frontend: 38 unit tests, typecheck, build.
- Browser end-to-end (two live sessions): 31/31 steps passed on a fresh database.
- Voice planner benchmark (synthetic typed text, 6 languages): dev 125 cases 100 %; **held-out 40 cases 82.5 % with 0 false writes**,
  critical fields 100 %, p95 planner latency ≈ 60 ms. Misses were follow-ups said without the word "follow-up" ("phir aana", "matte banni").

**What we do not claim.** No real patients (all data synthetic). Rules are demo values, not clinically validated. No real-audio
accuracy figure yet (needs ≥40 consented recordings). Not DPDP/ABDM certified. Sarvam/Gemini are wired and contract-tested
but were not called live from the build machine (no keys there).

**Why it scales.** Location → language for all 36 states/UTs (23 languages); free-tier deployable (Render + Postgres);
PWA works offline with an exactly-once outbox.
