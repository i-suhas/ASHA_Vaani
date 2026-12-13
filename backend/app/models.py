"""Persistent data model (PostgreSQL). Every table is created by Alembic migrations, never by create_all in production."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from cryptography.fernet import Fernet, InvalidToken
from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from .config import settings
from .db import Base


def now() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> uuid.UUID:
    return uuid.uuid4()


JsonB = JSON().with_variant(JSONB(), "postgresql")


class Encrypted(TypeDecorator):
    """Field-level encryption at rest (Fernet / AES-128-CBC + HMAC). Key: FIELD_ENCRYPTION_KEY."""

    impl = Text
    cache_ok = True

    def _f(self):
        return Fernet(settings().fernet_key)

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        f = self._f()
        return "enc:" + f.encrypt(value.encode()).decode() if f else "plain:" + value

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if value.startswith("plain:"):
            return value[6:]
        if value.startswith("enc:"):
            f = self._f()
            if not f:
                return None
            try:
                return f.decrypt(value[4:].encode()).decode()
            except InvalidToken:
                return None
        return value


def uid_col(primary=False, **kw):
    return mapped_column(UUID(as_uuid=True), primary_key=primary, default=new_id if primary else None, **kw)


# ───────────────────────── people, roles, areas ─────────────────────────


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    phone_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)  # HMAC of E.164 number, for lookup
    phone: Mapped[str] = mapped_column(Encrypted)
    name: Mapped[str | None] = mapped_column(String(120))
    role: Mapped[str | None] = mapped_column(String(16))  # asha | anm | admin ; null until an admin assigns it
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | active | disabled
    preferred_lang: Mapped[str] = mapped_column(String(8), default="hi")
    # BCP-47 locale for speech, dictation and dates (e.g. kn-IN). NULL = automatic (location-based).
    preferred_locale: Mapped[str | None] = mapped_column(String(35), nullable=True)
    supervisor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    auth_subject: Mapped[str | None] = mapped_column(String(80), unique=True)  # external identity (Supabase user id); roles stay server-side
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    assignments: Mapped[list["Assignment"]] = relationship(back_populates="user", cascade="all, delete-orphan", foreign_keys="Assignment.user_id")


class Village(Base):
    __tablename__ = "villages"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    name: Mapped[str] = mapped_column(String(120))
    block: Mapped[str | None] = mapped_column(String(120))
    district: Mapped[str] = mapped_column(String(120))
    state: Mapped[str] = mapped_column(String(80))
    lat: Mapped[float | None] = mapped_column(Float)
    lng: Mapped[float | None] = mapped_column(Float)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("name", "district", "state", name="uq_village"),)


class Assignment(Base):
    """Catchment: which villages a user (ASHA or ANM) is responsible for. Managed only by administrators."""

    __tablename__ = "assignments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    village_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("villages.id", ondelete="CASCADE"))
    assigned_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    user: Mapped[User] = relationship(back_populates="assignments", foreign_keys=[user_id])
    village: Mapped[Village] = relationship()
    __table_args__ = (UniqueConstraint("user_id", "village_id", name="uq_assignment"),)


# ───────────────────────── households, patients, programmes ─────────────────────────


class Household(Base):
    __tablename__ = "households"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    client_uuid: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), unique=True)
    village_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("villages.id"), index=True)
    house_no: Mapped[str | None] = mapped_column(String(40))
    address: Mapped[str | None] = mapped_column(String(240))
    head_name: Mapped[str] = mapped_column(String(120))
    lat: Mapped[float | None] = mapped_column(Float)
    lng: Mapped[float | None] = mapped_column(Float)
    location_accuracy_m: Mapped[float | None] = mapped_column(Float)
    location_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    location_source: Mapped[str | None] = mapped_column(String(16))  # gps | manual
    location_consent: Mapped[bool | None] = mapped_column(Boolean)  # household agreed to store its coordinates
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | archived
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    village: Mapped[Village] = relationship()
    members: Mapped[list["Patient"]] = relationship(back_populates="household")


class Programme(Base):
    __tablename__ = "programmes"
    code: Mapped[str] = mapped_column(String(16), primary_key=True)  # ANC | PNC_IMM | NCD | FAMILY
    name: Mapped[str] = mapped_column(String(120))


class Patient(Base):
    __tablename__ = "patients"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    client_uuid: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), unique=True)
    household_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("households.id"), index=True)
    village_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("villages.id"), index=True)
    name: Mapped[str] = mapped_column(String(120), index=True)
    name_norm: Mapped[str] = mapped_column(String(120), index=True)
    aliases: Mapped[list] = mapped_column(JsonB, default=list)
    sex: Mapped[str | None] = mapped_column(String(1))  # F | M | O
    birth_year: Mapped[int | None] = mapped_column(Integer)
    relation: Mapped[str | None] = mapped_column(String(40))
    phone: Mapped[str | None] = mapped_column(Encrypted)
    rch_id: Mapped[str | None] = mapped_column(Encrypted)
    lmp_date: Mapped[date | None] = mapped_column(Date)
    edd_date: Mapped[date | None] = mapped_column(Date)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="active")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    household: Mapped[Household] = relationship(back_populates="members")
    enrolments: Mapped[list["Enrolment"]] = relationship(cascade="all, delete-orphan")


class Enrolment(Base):
    __tablename__ = "enrolments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    programme: Mapped[str] = mapped_column(String(16), ForeignKey("programmes.code"))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    enrolled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("patient_id", "programme", name="uq_enrolment"),)


# ───────────────────────── clinical ─────────────────────────


class Visit(Base):
    __tablename__ = "visits"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    client_uuid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), unique=True)  # idempotency key from the device
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("patients.id"), index=True)
    village_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("villages.id"), index=True)
    asha_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), index=True)
    programme: Mapped[str] = mapped_column(String(16), ForeignKey("programmes.code"))
    visited_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    transcript_masked: Mapped[str | None] = mapped_column(Text)
    fields: Mapped[list] = mapped_column(JsonB, default=list)
    risk_level: Mapped[str] = mapped_column(String(8))
    risk_matches: Mapped[list] = mapped_column(JsonB, default=list)
    rules_version: Mapped[str] = mapped_column(String(40))
    client_risk_level: Mapped[str | None] = mapped_column(String(8))
    review_status: Mapped[str] = mapped_column(String(16), default="none")  # none | pending | reviewed
    review_action: Mapped[str | None] = mapped_column(String(32))
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # finale additions: completeness, revision history, provenance
    status: Mapped[str] = mapped_column(String(16), default="complete")  # complete | incomplete (mandatory fields missing)
    missing_fields: Mapped[list] = mapped_column(JsonB, default=list)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provenance: Mapped[str] = mapped_column(String(16), default="manual")  # manual | voice
    measurements: Mapped[list["Measurement"]] = relationship(cascade="all, delete-orphan")


class Measurement(Base):
    __tablename__ = "measurements"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    visit_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("visits.id", ondelete="CASCADE"), index=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("patients.id"), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # bp_systolic | bp_diastolic | gestational_month | symptom | vaccine | medicine
    value_num: Mapped[float | None] = mapped_column(Float)
    value_text: Mapped[str | None] = mapped_column(String(64))
    negated: Mapped[bool] = mapped_column(Boolean, default=False)
    unit: Mapped[str | None] = mapped_column(String(16))
    evidence: Mapped[str | None] = mapped_column(String(240))
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Appointment(Base):
    __tablename__ = "appointments"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("patients.id"), index=True)
    village_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("villages.id"), index=True)
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # anc_checkup | vaccine | follow_up | ncd_screening | pnc_visit
    title: Mapped[str] = mapped_column(String(160))
    due_date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(16), default="scheduled")  # scheduled | done | missed | cancelled
    notes: Mapped[str | None] = mapped_column(Text)
    referral_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("referrals.id"))
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class Facility(Base):
    __tablename__ = "facilities"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(32))  # sub_centre | phc | chc | district_hospital | hospital | clinic | anganwadi | other
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(16))  # osm | admin
    osm_id: Mapped[str | None] = mapped_column(String(32), unique=True)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    verified_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    phone: Mapped[str | None] = mapped_column(String(32))
    notes: Mapped[str | None] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (Index("ix_fac_latlng", "lat", "lng"),)


class Referral(Base):
    __tablename__ = "referrals"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    client_uuid: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), unique=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("patients.id"), index=True)
    visit_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("visits.id"))
    village_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("villages.id"), index=True)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), index=True)
    anm_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), index=True)
    urgency: Mapped[str] = mapped_column(String(12))  # emergency | urgent | routine
    status: Mapped[str] = mapped_column(String(24), default="created")
    facility_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("facilities.id"))
    facility_name: Mapped[str | None] = mapped_column(String(200))
    reasons: Mapped[list] = mapped_column(JsonB, default=list)
    note: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    messages: Mapped[list["ReferralMessage"]] = relationship(order_by="ReferralMessage.created_at", cascade="all, delete-orphan")


class ReferralMessage(Base):
    __tablename__ = "referral_messages"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    referral_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("referrals.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(24))  # status | message | clarification | response | follow_up_task | call_108
    body: Mapped[str | None] = mapped_column(Text)
    status_to: Mapped[str | None] = mapped_column(String(24))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str | None] = mapped_column(Text)
    ref_type: Mapped[str | None] = mapped_column(String(24))
    ref_id: Mapped[str | None] = mapped_column(String(64))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class Consent(Base):
    __tablename__ = "consents"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(String(32))  # care_records | reminders | voice_processing
    granted: Mapped[bool] = mapped_column(Boolean)
    method: Mapped[str] = mapped_column(String(16), default="verbal")
    recorded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# ───────────────────────── platform ─────────────────────────


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(String(64))
    entity: Mapped[str | None] = mapped_column(String(32))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    ip: Mapped[str | None] = mapped_column(String(64))
    detail: Mapped[dict] = mapped_column(JsonB, default=dict)  # never contains names, phone numbers or transcripts


class SyncOperation(Base):
    __tablename__ = "sync_operations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    op_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    op_type: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16))  # applied | duplicate | conflict | rejected
    result: Mapped[dict] = mapped_column(JsonB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    refresh_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_agent: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OtpChallenge(Base):
    """OTP bookkeeping for rate limiting and (dev/twilio) verification attempts. Codes are stored only as hashes."""

    __tablename__ = "otp_challenges"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    phone_hash: Mapped[str] = mapped_column(String(64), index=True)
    ip: Mapped[str | None] = mapped_column(String(64), index=True)
    provider: Mapped[str] = mapped_column(String(16))
    code_hash: Mapped[str | None] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RagDocument(Base):
    __tablename__ = "rag_documents"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    title: Mapped[str] = mapped_column(String(300))
    publisher: Mapped[str | None] = mapped_column(String(160))
    version: Mapped[str | None] = mapped_column(String(40))
    source_url: Mapped[str | None] = mapped_column(String(500))
    kind: Mapped[str] = mapped_column(String(16))  # pdf | summary
    lang: Mapped[str] = mapped_column(String(8), default="en")
    programmes: Mapped[list] = mapped_column(JsonB, default=list)
    pages: Mapped[int | None] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class RagChunk(Base):
    __tablename__ = "rag_chunks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("rag_documents.id", ondelete="CASCADE"), index=True)
    page: Mapped[int | None] = mapped_column(Integer)
    section: Mapped[str | None] = mapped_column(String(200))
    lang: Mapped[str] = mapped_column(String(8))
    card_id: Mapped[str | None] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text)
    keywords: Mapped[list] = mapped_column(JsonB, default=list)
    embedding = mapped_column(Vector(settings().embedding_dim), nullable=True)


# ───────────────────────── finale: programmes, review, voice actions ─────────────────────────


class VisitRevision(Base):
    """Immutable correction history. The visit row holds the current values; every change is appended here."""

    __tablename__ = "visit_revisions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    visit_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("visits.id"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    actor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    reason: Mapped[str] = mapped_column(String(300))
    changes: Mapped[list] = mapped_column(JsonB, default=list)  # [{field, old, new}]
    old_fields: Mapped[list] = mapped_column(JsonB, default=list)
    new_fields: Mapped[list] = mapped_column(JsonB, default=list)
    old_risk: Mapped[str] = mapped_column(String(8))
    new_risk: Mapped[str] = mapped_column(String(8))
    rules_version: Mapped[str] = mapped_column(String(40))
    provenance: Mapped[str] = mapped_column(String(16), default="manual")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("visit_id", "revision", name="uq_visit_revision"),)


class Vaccination(Base):
    """A vaccine event. 'administered' rows are only written from an explicit statement that the dose was given."""

    __tablename__ = "vaccinations"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    client_uuid: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), unique=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("patients.id"), index=True)
    village_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("villages.id"), index=True)
    vaccine: Mapped[str] = mapped_column(String(40))
    dose: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))  # administered | missed | declined
    administered_on: Mapped[date | None] = mapped_column(Date)
    appointment_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("appointments.id"))
    visit_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("visits.id"))
    schedule_source: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(String(300))
    provenance: Mapped[str] = mapped_column(String(16), default="manual")
    recorded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FamilySurvey(Base):
    """Household-centred Family Survey. Indicators: only programme-approved keys; unknown is stored as absent, never as 'no'."""

    __tablename__ = "family_surveys"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    client_uuid: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), unique=True)
    household_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("households.id"), index=True)
    village_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("villages.id"), index=True)
    asha_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), index=True)
    surveyed_on: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="complete")  # draft | complete
    consent: Mapped[bool] = mapped_column(Boolean)
    indicators: Mapped[dict] = mapped_column(JsonB, default=dict)
    member_count: Mapped[int | None] = mapped_column(Integer)
    notes: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, default=1)
    history: Mapped[list] = mapped_column(JsonB, default=list)  # corrections: [{at, actor, reason, changes}]
    provenance: Mapped[str] = mapped_column(String(16), default="manual")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class Alert(Base):
    """Persistent supervisor alert (flagged visit, corrected visit needing re-review, ASHA request)."""

    __tablename__ = "alerts"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    kind: Mapped[str] = mapped_column(String(32))  # visit_flagged | re_review | asha_request
    level: Mapped[str] = mapped_column(String(8))  # red | amber | info
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | acknowledged | resolved
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("patients.id"), index=True)
    village_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("villages.id"), index=True)
    visit_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("visits.id"), index=True)
    raised_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    detail: Mapped[str | None] = mapped_column(Text)
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class VoiceCommand(Base):
    __tablename__ = "voice_commands"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    transcript: Mapped[str] = mapped_column(Encrypted)  # raw transcript, encrypted at rest
    transcript_masked: Mapped[str | None] = mapped_column(Text)  # names replaced with [P1]…
    input_mode: Mapped[str] = mapped_column(String(16))  # text | browser | server_stt | wispr | upload
    stt_provider: Mapped[str | None] = mapped_column(String(32))
    spoken_lang: Mapped[str | None] = mapped_column(String(16))
    lang_evidence: Mapped[dict] = mapped_column(JsonB, default=dict)
    selected_programme: Mapped[str | None] = mapped_column(String(16))
    timings: Mapped[dict] = mapped_column(JsonB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class ActionPlan(Base):
    __tablename__ = "action_plans"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    command_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("voice_commands.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(24))  # proposed | needs_clarification | executed | partially_failed | failed | cancelled | expired
    planner: Mapped[str] = mapped_column(String(24))  # rules | rules+gemini | rules+ollama
    actions: Mapped[list] = mapped_column(JsonB, default=list)
    clarifications: Mapped[list] = mapped_column(JsonB, default=list)
    payload_hash: Mapped[str] = mapped_column(String(64))
    inputs: Mapped[dict] = mapped_column(JsonB, default=dict)  # selected programme, GPS, clarification answers (no transcript)
    results: Mapped[list] = mapped_column(JsonB, default=list)  # read-only action results computed at plan time
    confirm_key: Mapped[str | None] = mapped_column(String(80))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ActionReceipt(Base):
    __tablename__ = "action_receipts"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    plan_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("action_plans.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    action_id: Mapped[str] = mapped_column(String(16))
    intent: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(16))  # executed | failed | rolled_back | skipped
    idempotency_key: Mapped[str] = mapped_column(String(64), unique=True)
    payload_hash: Mapped[str] = mapped_column(String(64))
    entity_type: Mapped[str | None] = mapped_column(String(24))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JsonB, default=dict)
    error: Mapped[str | None] = mapped_column(String(300))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VoiceContext(Base):
    """Short-lived, user-scoped conversation context: last unambiguous patient/visit, for 'her' / 'actually …'."""

    __tablename__ = "voice_context"
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    patient_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("patients.id", ondelete="SET NULL"))
    visit_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("visits.id", ondelete="SET NULL"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class ConfigVersion(Base):
    """Versioned clinical/voice configuration. ANM proposes, admin approves; rollback = new audited version."""

    __tablename__ = "config_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    status: Mapped[str] = mapped_column(String(16))  # proposed | active | rejected | superseded
    sha256: Mapped[str] = mapped_column(String(64))
    overrides: Mapped[dict] = mapped_column(JsonB, default=dict)  # e.g. {"thresholds": {...}} merged over deployment.json
    reason: Mapped[str] = mapped_column(String(500))
    source: Mapped[str | None] = mapped_column(String(300))
    proposed_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Conversation(Base):
    """Saved Ask Vaani conversation. Private to its owner; the turns (which can name beneficiaries) are encrypted at rest."""

    __tablename__ = "assistant_conversations"
    id: Mapped[uuid.UUID] = uid_col(primary=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(120))
    turns: Mapped[str] = mapped_column(Encrypted)  # JSON list of {q, a, at}
    turn_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(12), default="saved")  # saved | paused
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now, index=True)
