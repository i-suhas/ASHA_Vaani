"""Typed action contracts (Pydantic v2 discriminated union on `intent`). The planner only emits these; the executor
only accepts these, re-validated from the server-stored plan — never from client-supplied function names/args."""
from __future__ import annotations

from datetime import date
from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field


class Evidence(BaseModel):
    text: str
    start: int
    end: int


class ActionBase(BaseModel):
    id: str
    depends_on: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    write: bool = False
    requires_confirmation: bool = False
    status: Literal["proposed", "needs_clarification", "validated", "executed", "failed", "rolled_back", "skipped"] = "proposed"
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    summary: str = ""


class PatientRef(BaseModel):
    patient_id: str | None = None
    patient_name: str | None = None
    resolved_by: str | None = None


class RecordVisit(ActionBase, PatientRef):
    intent: Literal["record_visit"] = "record_visit"
    programme: str | None = None
    mode: Literal["create", "update"] = "create"
    target_visit_id: str | None = None
    fields: list[dict] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    derived: list[dict] = Field(default_factory=list)


class CorrectVisit(ActionBase, PatientRef):
    intent: Literal["correct_visit"] = "correct_visit"
    visit_id: str | None = None
    fields: list[dict] = Field(default_factory=list)
    changes: list[dict] = Field(default_factory=list)
    reason: str = "Voice correction"


class CreateFollowup(ActionBase, PatientRef):
    intent: Literal["create_followup"] = "create_followup"
    due_date: date | None = None
    kind: str = "follow_up"
    title: str = "Follow-up visit"


class RescheduleFollowup(ActionBase, PatientRef):
    intent: Literal["reschedule_followup"] = "reschedule_followup"
    appointment_id: str | None = None
    new_date: date | None = None


class CompleteFollowup(ActionBase, PatientRef):
    intent: Literal["complete_followup"] = "complete_followup"
    appointment_id: str | None = None


class RecordVaccination(ActionBase, PatientRef):
    intent: Literal["record_vaccination"] = "record_vaccination"
    vaccine: str
    vaccine_label: str
    dose: int | None = None
    vaccination_status: Literal["administered", "missed", "declined"] | None = None
    on_date: date | None = None


class RegisterLocation(ActionBase, PatientRef):
    intent: Literal["register_location"] = "register_location"
    household_id: str | None = None
    lat: float | None = None
    lng: float | None = None
    accuracy_m: float | None = None
    consent: bool | None = None


class CreateAlert(ActionBase, PatientRef):
    intent: Literal["create_alert"] = "create_alert"
    note: str | None = None


class AcknowledgeAlert(ActionBase, PatientRef):
    intent: Literal["acknowledge_alert"] = "acknowledge_alert"
    alert_id: str | None = None


class CreateReferral(ActionBase, PatientRef):
    intent: Literal["create_referral"] = "create_referral"
    urgency: str = "urgent"


class RegisterPatient(ActionBase):
    intent: Literal["register_patient"] = "register_patient"
    name: str | None = None
    household_id: str | None = None
    household_label: str | None = None
    programme: str | None = None
    gestational_age: dict | None = None
    consent: bool | None = None


class RecordFamilySurvey(ActionBase):
    intent: Literal["record_family_survey"] = "record_family_survey"
    household_id: str | None = None
    household_label: str | None = None
    member_count: int | None = None
    indicators: dict = Field(default_factory=dict)
    consent: bool | None = None


class ReadAction(ActionBase, PatientRef):
    intent: Literal["query_vaccinations", "due_tomorrow", "daily_tasks", "overdue_tasks", "pending_reviews", "find_beneficiary", "patient_history",
                    "query_nearby", "coverage_statistics", "schemes", "search_knowledge", "navigate", "speak_tasks", "plan_visits"]
    query: str | None = None
    radius_km: float | None = None
    center: dict | None = None
    target: str | None = None
    on_date: date | None = None


Action = Annotated[Union[RecordVisit, CorrectVisit, CreateFollowup, RescheduleFollowup, CompleteFollowup, RecordVaccination, RegisterLocation,
                         CreateAlert, AcknowledgeAlert, CreateReferral, RegisterPatient, RecordFamilySurvey, ReadAction], Field(discriminator="intent")]

WRITE_INTENTS = {"record_visit", "correct_visit", "create_followup", "reschedule_followup", "complete_followup", "record_vaccination", "register_location",
                 "create_alert", "acknowledge_alert", "create_referral", "register_patient", "record_family_survey"}
ROLE_INTENTS = {
    "asha": WRITE_INTENTS - {"acknowledge_alert"},
    "anm": {"create_followup", "reschedule_followup", "complete_followup", "acknowledge_alert", "register_location", "register_patient", "record_family_survey"},
    "admin": set(),
}


class Clarification(BaseModel):
    id: str
    action_id: str | None = None
    kind: Literal["choose_patient", "choose_programme", "missing_field", "vaccine_status", "missing_date", "need_location", "location_consent",
                  "programme_switch", "choose_household", "unsupported", "confirm_patient", "choose_followup"]
    question: str
    options: list[dict] = Field(default_factory=list)  # [{key, label, keywords}]
    blocking: bool = True
    field: str | None = None
