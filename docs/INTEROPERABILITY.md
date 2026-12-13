# Interoperability — adapters and status

**No live government integration exists in this prototype.** Nothing here has official access or has been tested against a government system. The table says what is built and what each integration would need.

| System | Status in prototype | What exists | Needed for a real integration | Fallback today |
|---|---|---|---|---|
| RCH portal | Export only | CSV/JSON export in RCH-style column order (`src/services/portalConnector.ts`), IST timestamps | State NHM data-sharing approval, RCH API credentials or bulk-upload channel | ANM uploads the CSV manually |
| ABDM / ABHA | Not connected | Beneficiary records carry an optional `rch_id`; no ABHA numbers are stored | ABDM sandbox registration, HIP/HIU onboarding, consent-manager flow, certification | None — do not collect ABHA/Aadhaar in the prototype |
| U-WIN | Not connected | Vaccines are captured as lexicon ids (`pentavalent`, `opv`, `mr_vaccine`, `td_vaccine`) | MoHFW U-WIN API access | Vaccine entries appear in the CSV export |
| FHIR R4 | Mapping documented | See mapping below | A target FHIR server and profile set (e.g. NRCeS India profiles) | JSON export |
| SMS / WhatsApp / IVR | Sandbox | `/api/messages/sandbox` stores `simulated_not_sent` | DLT-registered SMS templates, WhatsApp Business API, IVR vendor; consent records | Reminders are shown, not sent |
| 108 ambulance | Phone dialler | `tel:108` link after explicit confirmation | State EMRI integration | ASHA calls 108 herself |

## FHIR R4 mapping (design, not implemented as an endpoint)

| ASHA Vaani | FHIR resource | Notes |
|---|---|---|
| Beneficiary | `Patient` | name, gender, birthDate estimated from age; identifier = RCH id (system URI to be assigned by the state) |
| Visit | `Encounter` (class `HH` home health) | period.start = `created_at`; participant = ASHA as `Practitioner` |
| BP | `Observation` LOINC 85354-9 with components 8480-6 (systolic) / 8462-4 (diastolic) | |
| Gestational month | `Observation` LOINC 49051-6 (gestational age, weeks — convert) | |
| Symptoms | `Observation` / `Condition` with SNOMED codes per lexicon entry | lexicon → SNOMED map needs clinical review |
| Vaccines given | `Immunization` | vaccineCode from the UIP code list |
| Risk level | `RiskAssessment` | prediction.qualitativeRisk = low/moderate/high; basis = Observations; method = rule id |
| Referral | `ServiceRequest` + `Task` | Task.status follows draft→requested→received→accepted→in-progress→completed |
| ANM action | `Task` output / `Communication` | |

## Data protection notes
- Raw audio is never stored; the server processes it in memory.
- Cloud speech and LLMs are blocked unless `EXTERNAL_AI_APPROVED=true` (deployer asserts a data-handling agreement).
- Supervisors receive aggregates only; individual records stay with the ASHA and her ANM.
- Compliance with the DPDP Act 2023 has **not** been audited.
