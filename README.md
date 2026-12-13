ASHA Vaani
Voice-first healthcare operations for India's frontline health workers
Speak. Understand. Act. Connect.
Built with purpose by Team_VoiceCode | Hackathon Finale · V3.2 + mobile-first updates
� � � � � �
Voice-to-Action, not just Voice-to-Text. ASHA Vaani turns frontline healthcare conversations into structured, validated and confirmed actions — so workers can spend less time navigating forms and more time caring for families.
The problem
Accredited Social Health Activists (ASHAs) coordinate household visits, maternal care, immunisation, chronic disease screening and follow-ups. Repeated documentation, fragmented workflows, language barriers and unreliable connectivity can make these tasks difficult in the field.
ASHA Vaani brings day-to-day healthcare operations into one multilingual, mobile-first application designed for ASHA workers, Auxiliary Nurse Midwives (ANMs) and supervisors.
Our three core differentiators
USP
What ASHA Vaani delivers
Conversational Voice-to-Action
Multi-intent commands, local healthcare vocabulary, code-mixed language understanding, beneficiary clarification, guided registration, spoken read-back, corrections and confirmed database operations.
Intelligent Field Visit Planning
Select nearby assigned households, save household GPS coordinates, discover local streets and villages, and plan an optimized visit order using available routing information.
Personalized Government Scheme Intelligence
Surface potentially relevant government programmes from beneficiary details, with eligibility guidance, dates, documents, next steps and official references.
Unlike a generic chatbot or voice dictation tool, our focus is conversation → validation → confirmation → action → coordinated follow-up. Other healthcare platforms offer overlapping features; our differentiation is the integrated workflow, not a claim of being the first or only voice-enabled ASHA application.
Key features
Speak a Task: Record visits, search beneficiaries, schedule follow-ups and check due tasks through natural-language commands.
Guided voice registration: Ask only for missing information, accept corrections, identify duplicate candidates and save only after confirmation.
Four healthcare programmes: ANC (pregnancy care), PNC and immunisation, NCD (BP and diabetes screening), and family surveys.
Regional-language workflows: Locale-aware speech and responses, including Kannada, Hindi and code-mixed examples. Reviewed UI translations and actual speech availability vary by language and device.
ASHA–ANM coordination: Structured clinical alerts, referral workflows, messages, review queues and localized worker updates. Cross-language operation is a design focus; end-to-end translation quality requires field validation.
Ask Vaani: Retrieval-backed health guidance and operational assistance, with pause, resume, stop, save, private conversation history and typed fallback.
Key-free maps: OpenStreetMap and Nominatim, one-tap GPS, accuracy circle, manual location correction, nearby area discovery and street/village/PIN-level addresses where available.
Mobile-first PWA: Installable Android/iOS web app, full-screen map, floating search, touch-friendly controls, reduced motion and offline application shell.
Offline support: Cached field information, pending visit outbox and synchronization when connectivity returns. Queued actions are not represented as saved server records.
Role-based access: ASHA worker, ANM and administrator/supervisor views with server-enforced permissions and audit history.
Government healthcare programmes
The scheme engine includes guidance for PMSMA, JSY, JSSK, PMMVY, U-WIN, HBNC, PM-JAY (70+), NCD screening and ABHA-related services. Recommendations are indicative and depend on available beneficiary information. Final eligibility, benefits and programme rules must be checked against official sources.
Local field intelligence
Field visits should stay within a worker's assigned service area and nearby geographic cluster. The application supports household selection, saved GPS coordinates and route planning, including missing-coordinate handling. The latest refinement targets geographically consistent synthetic demo data, local-only visit selection and voice-triggered priority-aware routes. These refinements require separate end-to-end verification before being treated as completed.
How the voice workflow works
flowchart TD
    A[Speak or type a healthcare request] --> B[Speech recognition and normalization]
    B --> C[Domain-specific intent parser and entity extraction]
    C --> D{Missing or ambiguous information?}
    D -->|Yes| E[Ask a clarification or accept a correction]
    E --> C
    D -->|No| F[Validate action and present read-back]
    F --> G{Explicit confirmation?}
    G -->|Cancel| H[No write]
    G -->|Confirm| I[Transactional and idempotent execution]
    I --> J[Records, follow-ups and relevant ANM alerts]
    J --> K[Localized status and receipt]
Example (synthetic demo):
ASHA: Lakshmi avara BP 150 by 100, Monday follow-up haaki, naale yaaru due?
Vaani identifies the requested tasks and asks which Lakshmi if multiple records match.
ASHA selects the correct beneficiary and reviews the planned actions.
ASHA: Save all.
The server validates and commits the confirmed actions, returns receipts and makes relevant alerts available to the ANM.
The typed fallback uses the same planner. This is a demonstration of software behavior, not a clinically validated medical recommendation.
System architecture
flowchart LR
    U[ASHA / ANM / Admin] --> P[React TypeScript PWA]
    P --> V[Shared voice session controller]
    V --> API[FastAPI backend]
    P --> API
    API --> I[Intent planner and registration]
    API --> R[Rules and scheme engine]
    API --> K[Knowledge retrieval]
    API --> M[Geospatial and routing services]
    I --> DB[(PostgreSQL)]
    R --> DB
    K --> DB
    M --> DB
    M --> O[OpenStreetMap ecosystem]
    P --> OQ[IndexedDB cache and visit outbox]
    OQ -->|Sync when online| API
What we built beyond the APIs
A shared voice session state machine with silence detection, clarification, cancellation and stale-callback protection.
A healthcare-specific intent planner, entity extraction, multilingual confirmation grammar and guided registration.
Deterministic validation, server-side authorization, single-flight confirmation, idempotency keys and transactional writes.
Rule-based alerting, referral lifecycle, scheme matching, knowledge retrieval and geospatial workflows.
Offline caching and synchronization, private saved conversations and responsive mobile UI.
Technology stack
Layer
Technologies
Frontend
React, TypeScript, Vite, Tailwind CSS, Zustand
Mobile
Progressive Web App (PWA), service worker, IndexedDB
Backend
Python, FastAPI, Pydantic, SQLAlchemy, Alembic
Database
PostgreSQL 16, pgvector, PostGIS (where available)
Voice
Browser speech recognition and text-to-speech; optional server speech adapters
Intelligence
Rule-based intent extraction, domain validation, retrieval-backed knowledge; optional AI adapters
Maps
Leaflet, OpenStreetMap, Nominatim; routing via configured services
Security
Role-based authorization, OTP sign-in, field encryption, audit logging
Testing
pytest, Vitest, TypeScript checks, browser E2E (Puppeteer)
Deployment
Docker, Render configuration
Optional external speech, LLM and authentication adapters are not required for the synthetic local demonstration. Provider credentials, processing approval and live integrations must be configured separately. Maps do not require a Google Maps API key in the latest reported mobile update.
Run locally
The following commands follow the existing repository setup. Use the latest checkout and its environment template for current configuration.
Docker (recommended for a local demo)
Install Docker with Compose, clone or download this repository, and run from the project root:
docker compose up --build
Open http://localhost:8000. The demo configuration loads synthetic records. Development OTPs are displayed on the sign-in screen; no SMS is sent.
Demo role
Phone number
ASHA worker
9800000002
ANM
9800000003
Administrator
9800000001
These are synthetic development accounts from the archived demo. If the latest seed data has changed, use the labelled demo-account selector instead. Never enable development OTP or demo secrets in production.
Manual setup
Requirements: Python 3.11+, Node.js 18.18+, PostgreSQL 16 with pgvector; enable PostGIS for spatial database functionality.
Create a database, configure backend/.env from backend/.env.example, and set DATABASE_URL, SECRET_KEY and FIELD_ENCRYPTION_KEY. For a synthetic local demo only, configure AUTH_PROVIDER=dev and EMBEDDINGS_PROVIDER=none as appropriate.
cd backend
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
alembic upgrade head
python -m app.cli seed-finale
python -m app.cli ingest
uvicorn app.main:app --port 8000
In a second terminal at the repository root:
npm ci
npm run dev
Open the Vite development URL (typically http://localhost:5173); configure VITE_API_BASE=http://localhost:8000 if needed. For a same-origin production build:
VITE_API_BASE=same-origin npm run build
On a physical phone, use an HTTPS deployment or secure tunnel for microphone and geolocation access. On iOS, installation may require Safari's Add to Home Screen action.
Testing and reliability
Check
Reported result
Backend pytest (V3.2 baseline)
167 passed
Frontend Vitest (V3.2 baseline)
38 passed
Typecheck and production build (V3.2)
Clean
Browser E2E (latest reported mobile build, fresh DB)
41/41 passed
Synthetic typed planner development set
125/125 (100%)
Synthetic typed planner held-out set
33/40 (82.5%)
False writes in reported planner benchmark
0
These are build-reported results, not independently reproduced in this README. Updated unit-test totals for the mobile build were not supplied. The planner benchmark measures typed intent handling, not microphone speech recognition accuracy.
# Backend (requires a configured test database)
cd backend
pytest -q
alembic check

# Frontend (from repository root)
npm test
npm run typecheck
npm run build

# Browser tests (running demo app, fresh synthetic database)
node tools/e2e.mjs http://localhost:8000
See V3.2 changelog, finale guide and browser test log where included in the checkout.
Privacy, safety and responsible use
Demonstration data is synthetic; do not enter real patient details into the public demo.
Healthcare write actions require confirmation; ambiguous or incomplete actions trigger clarification.
Clinical rules are deterministic and reviewable; this application does not diagnose or prescribe.
Conversation history is owner-scoped and encrypted at rest in the V3.2 implementation.
GPS access is permission-based. Manual location correction does not overwrite beneficiary or assigned service-area coordinates.
Public OpenStreetMap/Nominatim services have usage limits. Production scaling requires a suitable hosted or self-managed provider, caching, attribution and privacy controls. Public map tiles must not be bulk downloaded for offline use.
No clinical certification, DPDP/ABDM compliance or official government endorsement is claimed.
Current limitations and next steps
Validate real microphone capture, silence detection, regional and code-mixed speech, and cross-language clinical communication on physical phones.
Verify live GPS, street/village address quality, PWA installation and route behavior on representative Indian devices and networks; public mapping coverage varies.
Verify the latest local route-priority refinements, geographically consistent demo records and voice-triggered scheme/route workflows.
Conduct ASHA/ANM field pilots to measure time saved, task completion, accessibility and user trust; no adoption or time-saving results are claimed yet.
Clinically review rules and scheme eligibility, strengthen production consent and authentication, and evaluate secure government-system integration before real patient use.
Project structure
backend/app/          API, authentication, models, routers and services
backend/migrations/   Alembic migrations (including conversation history)
backend/tests/        Backend regression tests
backend/knowledge/    Knowledge ingestion sources
src/app/              UI, screens, shared voice controller and application logic
src/config/           Language, scheme and knowledge configuration
tools/                Browser E2E tests and benchmarks
scripts/              Local setup scripts
docs/                 Demo guides, changelogs, test reports and screenshots
render.yaml           Demo deployment configuration
Team
Team_VoiceCode — building practical, inclusive technology for India's frontline healthcare workforce.
ASHA Vaani — Less typing. More caring.