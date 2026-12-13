# ASHA Vaani

### Voice-first healthcare operations for India's frontline health workers

**Speak. Understand. Act. Connect.**

Built with purpose by **Team_VoiceCode** | Hackathon Finale · V3.2 + Mobile-First Updates

![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![PWA](https://img.shields.io/badge/Mobile-Installable%20PWA-087F70)
![Maps](https://img.shields.io/badge/Maps-OpenStreetMap-7EBC6F)

> **Voice-to-Action, not just Voice-to-Text.**
>
> ASHA Vaani turns frontline healthcare conversations into structured, validated and confirmed actions — enabling healthcare workers to spend less time navigating forms and more time caring for families.

---

## The Problem

Accredited Social Health Activists (ASHAs) are the backbone of India's community healthcare system.

Their daily responsibilities include:

- Maintaining patient and household records.
- Monitoring pregnant women and newborns.
- Tracking immunisation schedules.
- Conducting blood pressure and diabetes screening.
- Managing referrals and follow-ups.
- Educating beneficiaries about government healthcare schemes.

Repeated documentation, fragmented workflows, language barriers and unreliable internet connectivity make these responsibilities difficult in the field.

ASHA Vaani brings everyday healthcare operations into one multilingual, mobile-first application designed for ASHA workers, Auxiliary Nurse Midwives (ANMs) and supervisors.

## Our Solution

ASHA Vaani is a voice-first healthcare operations platform that enables frontline healthcare workers to manage patient records, plan field visits, coordinate care and discover relevant government schemes through natural conversations.

Instead of navigating complex forms, an ASHA worker can speak in her preferred language, review the interpreted information and confirm the required actions.

---

## Our Three Core USPs

### 1. Conversational Voice-to-Action

Beyond conventional speech-to-text and voice-assisted data entry.

- Multi-intent conversational execution.
- Regional healthcare vocabulary intelligence.
- Code-mixed language understanding.
- Automatic information extraction and form filling.
- Context-aware beneficiary identification.
- Intelligent clarification of missing information.
- Voice-based corrections and confirmation.
- Deterministic validation and duplicate-write prevention.

**Conversation → Understanding → Validation → Confirmation → Action**

### 2. Intelligent Field Visit Planning

A location-aware field planning system designed for rural and community healthcare operations.

- One-tap GPS location detection.
- Street, locality and village-level address discovery.
- Beneficiary household mapping.
- Household GPS capture and manual correction.
- Nearby service area identification.
- Optimized household visit order using available routing information.
- Offline access to previously saved locations and visit information.
- Key-free mapping using OpenStreetMap and Nominatim.

The latest enhancement targets geographically consistent demo records, nearby assigned beneficiaries, healthcare priority-aware routing and local-only field visit planning.

### 3. Personalized Government Scheme Intelligence

Connect beneficiaries with potentially relevant government healthcare schemes based on their records.

- Context-aware scheme recommendations.
- Eligibility guidance.
- Scheme benefits and upcoming dates.
- Required documents.
- Actionable instructions for ASHA workers.
- Beneficiary-specific healthcare guidance.
- Official reference information.

The objective is to convert healthcare records into actionable opportunities for beneficiaries.

Scheme recommendations are indicative and require official eligibility verification.

---

## Key Features

| Feature | Description |
|---|---|
| Speak a Task | Execute healthcare tasks using natural-language voice commands |
| Guided Registration | Register patients through conversational information collection |
| Multi-Intent Processing | Interpret multiple healthcare actions in one request |
| Beneficiary Search | Search patient and household records |
| Record Visits | Capture healthcare observations and patient visits |
| Follow-up Management | Schedule appointments, reminders and pending tasks |
| Intelligent Maps | GPS, household locations and local visit planning |
| Government Schemes | Beneficiary-specific scheme recommendations |
| Ask Vaani | Voice-enabled healthcare knowledge assistant |
| Care Coordination | ASHA, ANM and supervisor workflows |
| Offline Support | Cached field information and pending visit synchronization |
| Mobile Application | Installable Progressive Web App |
| Secure Access | Authentication and role-based authorization |

---

## Supported Healthcare Programmes

### ANC — Antenatal Care

- Pregnancy registration.
- Maternal health monitoring.
- Expected delivery dates.
- Antenatal appointments.
- High-risk indicators and referrals.
- Government maternal healthcare scheme guidance.

### PNC and Immunisation

- Newborn and postnatal care.
- Immunisation tracking.
- Upcoming vaccination schedules.
- Mother and child health records.
- Follow-up reminders.

### NCD — Non-Communicable Diseases

- Blood pressure screening.
- Diabetes screening.
- Health observations.
- Follow-up scheduling.
- Referral and review workflows.

### Family Survey

- Household registration.
- Family member records.
- Household health information.
- Location mapping.
- Community healthcare tracking.

---

## Multilingual and Regional Intelligence

ASHA Vaani is designed for India's diverse linguistic environment.

- Regional-language voice interactions.
- Kannada and Hindi conversational workflows.
- Code-mixed language understanding.
- Local healthcare vocabulary recognition.
- Multilingual confirmation commands.
- Localized responses and interface elements.

### Cross-Language Healthcare Coordination

Our design bridges communication between frontline workers and clinical staff.

**ASHA worker:** Kannada or regional-language voice input.

**ASHA Vaani:** Structured healthcare information and validated actions.

**ANM:** Clinical information and structured alerts.

**ASHA worker:** Localized status updates and follow-up information.

Actual speech availability and cross-language accuracy depend on the device, language and configured speech services. Field validation remains necessary.

---

## How It Works

```mermaid
flowchart TD
    A[ASHA Worker Speaks] --> B[Speech Recognition]
    B --> C[Intent Detection and Entity Extraction]
    C --> D{Missing or Ambiguous Information?}
    D -->|Yes| E[Clarification or Correction]
    E --> C
    D -->|No| F[Healthcare Rule Validation]
    F --> G[Action Preview and Read-back]
    G --> H{User Confirmation}
    H -->|Cancel| I[No Database Write]
    H -->|Confirm| J[Transactional Execution]
    J --> K[Patient Records]
    J --> L[Follow-ups and Tasks]
    J --> M[Relevant ANM Alerts]
    J --> N[Localized Confirmation]
```

## Example Voice Workflow

**ASHA worker:**

> Lakshmi avara BP 150 by 100, Monday follow-up haaki, naale yaaru due?

**ASHA Vaani:**

1. Identifies the healthcare observations and requested tasks.
2. Resolves the beneficiary from existing records.
3. Requests clarification if multiple beneficiaries match.
4. Validates the information.
5. Presents the planned actions for confirmation.

**ASHA worker:**

> Save all.

**ASHA Vaani:**

- Records the confirmed observation.
- Schedules the follow-up.
- Returns a successful action receipt.
- Makes relevant information available to the ANM.

This is a synthetic demonstration of the software workflow, not a clinically validated medical recommendation.

---

## Intelligent Field Visit Planning

ASHA Vaani combines GPS, beneficiary records and geospatial information to support daily field activities.

```mermaid
flowchart LR
    A[Current GPS Location] --> D[Field Visit Planner]
    B[Assigned Beneficiaries] --> D
    C[Pending Visits and Follow-ups] --> D
    D --> E[Household Selection]
    E --> F[Optimized Visit Order]
    F --> G[Map and Field Visit Plan]
```

### Mapping Features

- OpenStreetMap integration.
- Nominatim reverse geocoding.
- Current GPS location with accuracy indicators.
- Full-screen mobile map.
- Floating location search.
- Nearby streets and village discovery.
- Household location capture.
- Manual location correction.
- Beneficiary selection for visit planning.
- Route visualization and visit order.
- Offline access to previously saved location information.

The latest mobile build removes the dependency on Google Maps API keys.

Live map coverage and address accuracy depend on available OpenStreetMap data, network conditions and device GPS quality.

---

## Personalized Government Scheme Intelligence

ASHA Vaani provides guidance for relevant government healthcare programmes, including:

| Programme | Purpose |
|---|---|
| PMSMA | Antenatal check-ups and maternal health monitoring |
| JSY | Institutional delivery support |
| JSSK | Maternal and newborn healthcare entitlements |
| PMMVY | Eligible maternity benefit support |
| U-WIN | Immunisation-related services |
| HBNC | Home-based newborn care |
| PM-JAY | Eligible healthcare coverage |
| NCD Screening | Non-communicable disease screening |
| ABHA | Digital health identity-related guidance |

### Example: PMSMA Recommendation

For a potentially eligible pregnant beneficiary, ASHA Vaani can display:

- Relevant programme information.
- Next scheduled check-up date.
- Eligibility guidance.
- Required MCP card.
- Instructions for the ASHA worker.
- Recommended follow-up information.

Government programme eligibility, benefits and requirements must be verified against official sources before operational use.

---

## Ask Vaani — Healthcare Knowledge Assistant

Ask Vaani provides retrieval-backed healthcare guidance and operational assistance.

### Features

- Voice and text interaction.
- Healthcare programme information.
- Government scheme guidance.
- Pause and resume conversations.
- Stop and cancel controls.
- Save conversation history.
- Resume previous conversations.
- Private user-specific conversation storage.
- Encryption of conversation data at rest.
- Typed fallback when speech services are unavailable.

Ask Vaani is designed as an information and workflow assistant, not a replacement for medical professionals.

---

## Mobile-First and Offline-Ready

ASHA Vaani is designed as an installable Progressive Web App (PWA).

### Mobile Experience

- Android and iOS installation support.
- Responsive mobile, tablet and desktop interfaces.
- App icons and maskable icons.
- Simplified mobile navigation.
- Accessible microphone controls.
- Full-screen interactive maps.
- Touch-friendly input fields.
- Reduced-motion support.
- Low-end smartphone usability improvements.

### Offline Capabilities

- Offline application shell.
- Previously cached beneficiary information.
- Saved location information.
- Cached field visit information.
- Pending visit outbox.
- Synchronization when connectivity returns.
- Clear online, offline and synchronization indicators.

Offline queued operations are not represented as successfully saved server records.

---

## System Architecture

```mermaid
flowchart TD
    A[ASHA Worker] --> D[React TypeScript PWA]
    B[ANM] --> D
    C[Administrator] --> D

    D --> E[Shared Voice Session Controller]
    D --> F[Offline Cache and Outbox]

    E --> G[FastAPI Backend]
    F --> G

    G --> H[Healthcare Intent Planner]
    G --> I[Healthcare Rules Engine]
    G --> J[Government Scheme Engine]
    G --> K[Knowledge Retrieval]
    G --> L[Geospatial and Routing Services]
    G --> M[Authentication and Authorization]

    H --> N[(PostgreSQL Database)]
    I --> N
    J --> N
    K --> N
    M --> N

    N --> O[pgvector]
    N --> P[PostGIS]

    L --> Q[OpenStreetMap and Nominatim]
    L --> P
```

---

## What We Built Beyond External APIs

ASHA Vaani is not simply a wrapper around a speech recognition API or an AI chatbot.

Our engineering contributions include:

- Shared conversational voice session controller.
- Healthcare-specific intent planning engine.
- Regional vocabulary and entity normalization.
- Multi-intent action processing.
- Guided conversational registration.
- Context-aware beneficiary resolution.
- Multilingual confirmation grammar.
- Deterministic healthcare validation.
- Rule-based alert and referral workflows.
- Transactional database operations.
- Idempotency and duplicate-write protection.
- Government scheme matching.
- Retrieval-backed healthcare knowledge workflows.
- Geospatial beneficiary and household management.
- Offline synchronization architecture.
- Private conversation persistence.
- Role-based healthcare coordination.

---

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend | React, TypeScript, Vite |
| UI | Tailwind CSS |
| State Management | Zustand |
| Backend | Python, FastAPI |
| API Validation | Pydantic |
| ORM | SQLAlchemy |
| Database | PostgreSQL 16 |
| Vector Search | pgvector |
| Geospatial Database | PostGIS |
| Database Migration | Alembic |
| Voice | Browser Speech Recognition, Text-to-Speech |
| Intelligence | Intent Parsing, Rule-Based Validation |
| Knowledge Retrieval | Retrieval-Backed Knowledge System |
| Maps | Leaflet, OpenStreetMap, Nominatim |
| Offline Storage | IndexedDB |
| Mobile | Progressive Web App, Service Worker |
| Authentication | OTP and Role-Based Authorization |
| Testing | Pytest, Vitest, Puppeteer |
| Deployment | Docker, Render |

Optional external speech, authentication and LLM adapters require separate provider configuration.

---

## User Roles

### ASHA Worker

- Register beneficiaries.
- Record household and healthcare visits.
- Manage follow-ups.
- Plan field visits.
- Access government scheme information.
- Communicate with ANMs.

### ANM

- Review healthcare records.
- Monitor relevant clinical alerts.
- Manage referrals.
- Review beneficiary observations.
- Coordinate follow-ups.

### Administrator / Supervisor

- Manage user access.
- Monitor programme activity.
- Review operational reports.
- Manage service areas.
- Support healthcare coordination.

Server-side authorization controls access to role-specific functionality.

---

## Installation and Setup

### Prerequisites

- Python 3.11+
- Node.js 18.18+
- PostgreSQL 16
- pgvector
- PostGIS for spatial functionality
- Docker and Docker Compose (optional)

### Docker Setup

From the project root:

```bash
docker compose up --build
```

Open the application:

```text
http://localhost:8000
```

### Backend Setup

```bash
cd backend

python -m venv .venv
```

Activate the virtual environment.

Linux/macOS:

```bash
source .venv/bin/activate
```

Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

Install dependencies:

```bash
pip install -r requirements-dev.txt
```

Configure `backend/.env` using `backend/.env.example`.

Required settings include:

```env
DATABASE_URL=your_postgresql_connection_string
SECRET_KEY=your_secure_secret
FIELD_ENCRYPTION_KEY=your_encryption_key
```

For synthetic local demonstrations only, configure the development authentication and embedding providers as appropriate.

Apply migrations:

```bash
alembic upgrade head
```

Initialize synthetic demo records and knowledge:

```bash
python -m app.cli seed-finale
python -m app.cli ingest
```

Start the backend:

```bash
uvicorn app.main:app --port 8000
```

### Frontend Setup

From the project root:

```bash
npm ci
npm run dev
```

Open:

```text
http://localhost:5173
```

Configure `VITE_API_BASE=http://localhost:8000` if required.

### Production Build

```bash
VITE_API_BASE=same-origin npm run build
```

Use the latest repository environment template and setup documentation for current deployment configuration.

Microphone and GPS access on physical mobile devices require a secure HTTPS deployment or suitable secure development environment.

---

## Demo Accounts

The archived development configuration includes synthetic demonstration accounts.

| Role | Demo Phone Number |
|---|---|
| ASHA Worker | 9800000002 |
| ANM | 9800000003 |
| Administrator | 9800000001 |

Use the application's labelled demo account selector if the latest seed data differs.

Development OTPs are displayed in development mode. Never enable development authentication or demo secrets in production.

---

## Testing and Reliability

| Test Suite | Reported Result |
|---|---:|
| Backend Pytest — V3.2 Baseline | 167 Passed |
| Frontend Vitest — V3.2 Baseline | 38 Passed |
| Browser End-to-End — Latest Mobile Build | 41/41 Passed |
| TypeScript Type Checking | Clean |
| Production Build | Successful |
| Synthetic Planner Development Benchmark | 125/125 (100%) |
| Synthetic Planner Held-Out Benchmark | 33/40 (82.5%) |
| False Writes in Reported Planner Benchmark | 0 |

### Reliability Mechanisms

- Explicit confirmation before healthcare writes.
- Single-flight action execution.
- Idempotent database operations.
- Stale voice callback protection.
- Duplicate patient detection.
- Context-aware clarification.
- Permission and network failure handling.
- Offline synchronization indicators.
- Transactional data persistence.

The benchmark evaluates synthetic typed intent processing, not real microphone speech recognition accuracy.

Results are based on reported development runs. Updated unit-test totals and physical-device validation results require separate verification.

### Run Tests

Backend:

```bash
cd backend
pytest -q
alembic check
```

Frontend:

```bash
npm test
npm run typecheck
npm run build
```

Browser End-to-End:

```bash
node tools/e2e.mjs http://localhost:8000
```

Use a configured test database and synthetic records.

---

## Competitive Differentiation

Existing healthcare applications provide valuable capabilities such as digital patient records, speech-assisted documentation, referrals and beneficiary tracking.

ASHA Vaani differentiates itself through the integration of three primary workflows.

| Differentiator | ASHA Vaani |
|---|---|
| Voice Interaction | Conversational voice-to-action |
| Healthcare Operations | Validated and confirmed multi-intent execution |
| Field Intelligence | Nearby household discovery and route planning |
| Government Schemes | Personalized and actionable scheme guidance |
| Regional Intelligence | Local vocabulary and code-mixed interactions |
| Coordination | ASHA–ANM–Supervisor workflows |
| Mobile Experience | Installable and offline-ready PWA |
| Mapping | Key-free OpenStreetMap ecosystem |

Our competitive advantage is the combination of these capabilities in one integrated frontline healthcare workflow, rather than a claim that individual features are exclusive to ASHA Vaani.

---

## Privacy, Security and Responsible AI

- Role-based access control.
- Server-side authorization.
- Permission-based GPS access.
- Explicit confirmation of healthcare actions.
- Encrypted conversation history.
- Secure user-specific conversation access.
- Deterministic clinical rule processing.
- Duplicate-write prevention.
- Audit history.
- Synthetic demonstration records.
- Transparent offline synchronization status.

ASHA Vaani does not diagnose medical conditions or prescribe treatment.

Clinical validation, production consent controls, security assessment and applicable regulatory requirements must be addressed before deployment with real patient information.

No official government endorsement, clinical certification or DPDP/ABDM compliance is claimed.

---

## Risks and Mitigation

| Risk | Mitigation |
|---|---|
| Speech recognition errors | Clarification, read-back and confirmation |
| Ambiguo