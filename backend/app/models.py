"""Relational data model.

Key design points (see docs/data-model.md):
- members.member_id is the canonical identity; payer policy numbers live in member_coverages.
- An opportunity is ONE condition for ONE member in ONE payment year (member_id, icd_10, payment_year).
  Every CSV row that mentions it is kept as an opportunity_source (evidence + lineage), so duplicates
  across MAO-004 / gap / audit files merge instead of multiplying work.
- Disposition history is append-only (disposition_events); opportunities.status is just the current value.
- rollover_state tracks year-over-year recapture / drop-off.
"""

from __future__ import annotations

import enum
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


# ---------------------------------------------------------------------------
# Enumerations (stored as strings + CHECK constraints: easy to migrate, readable in SQL)
# ---------------------------------------------------------------------------
class Role(str, enum.Enum):
    ADMIN = "admin"
    CODER = "coder"


class DispositionStatus(str, enum.Enum):
    OPEN = "open"  # no disposition yet (initial state, cannot be set by a coder)
    CONFIRMED = "confirmed"
    DENIED = "denied"
    PENDING_CHART = "pending_chart"
    REFERRED_TO_PROVIDER = "referred_to_provider"


# Pending Chart / Referred are still unresolved work, so they count as "open".
OPEN_STATUSES = (
    DispositionStatus.OPEN.value,
    DispositionStatus.PENDING_CHART.value,
    DispositionStatus.REFERRED_TO_PROVIDER.value,
)
CODER_SETTABLE_STATUSES = (
    DispositionStatus.CONFIRMED.value,
    DispositionStatus.DENIED.value,
    DispositionStatus.PENDING_CHART.value,
    DispositionStatus.REFERRED_TO_PROVIDER.value,
)


class RolloverState(str, enum.Enum):
    CURRENT = "current"  # opportunity belongs to the latest payment year in the data
    RECAPTURED = "recaptured"  # prior-year condition that also appears in a later year (superseded)
    DROPPED = "dropped"  # prior-year condition NOT found in any later year -> revenue at risk


def _enum_check(column: str, enum_cls: type[enum.Enum]) -> CheckConstraint:
    values = ", ".join(f"'{e.value}'" for e in enum_cls)
    return CheckConstraint(f"{column} IN ({values})", name=f"ck_{column}_valid")


# ---------------------------------------------------------------------------
# Users, providers, access control
# ---------------------------------------------------------------------------
class User(Base):
    __tablename__ = "users"
    __table_args__ = (_enum_check("role", Role),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)  # stored lower-case
    full_name: Mapped[str] = mapped_column(String(255))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    providers: Mapped[list[Provider]] = relationship(secondary="user_providers", back_populates="coders")


class Provider(Base):
    """A rendering provider within a provider group (e.g. Dr. Garcia @ Palm Medical Group)."""

    __tablename__ = "providers"
    __table_args__ = (UniqueConstraint("provider_group", "name", name="uq_provider_group_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    provider_group: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    coders: Mapped[list[User]] = relationship(secondary="user_providers", back_populates="providers")


class UserProvider(Base):
    """Provider-to-coder mapping, managed by admins. Drives provider scoping."""

    __tablename__ = "user_providers"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    provider_id: Mapped[int] = mapped_column(
        ForeignKey("providers.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------------------------------------------------------------------------
# Members & identity resolution
# ---------------------------------------------------------------------------
class Payer(Base):
    __tablename__ = "payers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True)


class Member(Base):
    """One real person. member_id is the canonical internal identifier."""

    __tablename__ = "members"

    member_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    full_name: Mapped[str] = mapped_column(String(255))
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    # Set when a later file disagrees on name/DOB for the same member_id (we never silently overwrite).
    identity_warning: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    coverages: Mapped[list[MemberCoverage]] = relationship(back_populates="member")
    opportunities: Mapped[list[Opportunity]] = relationship(back_populates="member")


class MemberCoverage(Base):
    """Payer-issued policy number -> canonical member. A dual-payer member has two rows."""

    __tablename__ = "member_coverages"
    __table_args__ = (UniqueConstraint("payer_id", "policy_number", name="uq_coverage_payer_policy"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("members.member_id", ondelete="CASCADE"), index=True)
    payer_id: Mapped[int] = mapped_column(ForeignKey("payers.id"))
    policy_number: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    member: Mapped[Member] = relationship(back_populates="coverages")
    payer: Mapped[Payer] = relationship()


# ---------------------------------------------------------------------------
# Ingestion lineage
# ---------------------------------------------------------------------------
class UploadBatch(Base):
    __tablename__ = "upload_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    filename: Mapped[str] = mapped_column(String(512))
    file_sha256: Mapped[str] = mapped_column(String(64), index=True)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    status: Mapped[str] = mapped_column(String(16))  # completed | failed
    total_rows: Mapped[int] = mapped_column(Integer, default=0)
    new_opportunities: Mapped[int] = mapped_column(Integer, default=0)  # rows that created an opportunity
    merged_rows: Mapped[int] = mapped_column(Integer, default=0)  # rows added as evidence to an existing one
    duplicate_rows: Mapped[int] = mapped_column(Integer, default=0)  # exact row already loaded -> skipped
    rejected_rows: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)  # file-level failure (e.g. missing columns)
    # Things the admin should review even though the load succeeded (re-upload, HCC conflicts, drop-offs...).
    warnings: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")

    uploader: Mapped[User] = relationship()
    row_errors: Mapped[list[UploadRowError]] = relationship(back_populates="batch")


class UploadRowError(Base):
    __tablename__ = "upload_row_errors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("upload_batches.id", ondelete="CASCADE"), index=True)
    row_number: Mapped[int] = mapped_column(Integer)  # 1-based data row (header excluded)
    error: Mapped[str] = mapped_column(Text)
    raw_row: Mapped[dict] = mapped_column(JSONB)

    batch: Mapped[UploadBatch] = relationship(back_populates="row_errors")


# ---------------------------------------------------------------------------
# Opportunities, evidence, dispositions
# ---------------------------------------------------------------------------
class Opportunity(Base):
    __tablename__ = "opportunities"
    __table_args__ = (
        UniqueConstraint("member_id", "icd_10", "payment_year", name="uq_opportunity_member_icd_year"),
        _enum_check("status", DispositionStatus),
        _enum_check("rollover_state", RolloverState),
        # Work-queue access paths: keyset over member_id, narrowed by scope / status / flags.
        Index("ix_opp_member", "member_id"),
        Index("ix_opp_provider_member", "provider_id", "member_id"),
        Index("ix_opp_status_member", "status", "member_id"),
        Index("ix_opp_initiatives_gin", "initiatives", postgresql_using="gin"),
        Index("ix_opp_payer_ids_gin", "payer_ids", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("members.member_id", ondelete="CASCADE"))
    provider_id: Mapped[int] = mapped_column(ForeignKey("providers.id"))  # attributed (latest row) provider
    payment_year: Mapped[int] = mapped_column(Integer)
    icd_10: Mapped[str] = mapped_column(String(16))  # normalised: upper-case, no dot
    icd_10_description: Mapped[str | None] = mapped_column(Text)
    hcc_code: Mapped[str | None] = mapped_column(String(16))  # NULL for Non-HCC
    hcc_description: Mapped[str | None] = mapped_column(Text)
    is_hcc: Mapped[bool] = mapped_column(Boolean)
    # True when sources disagree on the HCC for this ICD (e.g. I2510 -> 222 vs 226).
    hcc_conflict: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    # Denormalised from sources so queue filters avoid joins (GIN-indexed).
    initiatives: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default="{}")
    payer_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), default=list, server_default="{}")
    last_dos: Mapped[date | None] = mapped_column(Date)  # most recent date of service across sources

    status: Mapped[str] = mapped_column(String(32), default=DispositionStatus.OPEN.value, server_default="open")
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")  # optimistic locking
    rollover_state: Mapped[str] = mapped_column(
        String(16), default=RolloverState.CURRENT.value, server_default="current"
    )
    # Evidence arrived after the last disposition; coder should take another look.
    has_new_evidence: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    last_dispositioned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_dispositioned_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    member: Mapped[Member] = relationship(back_populates="opportunities")
    provider: Mapped[Provider] = relationship()
    sources: Mapped[list[OpportunitySource]] = relationship(
        back_populates="opportunity", order_by="OpportunitySource.id"
    )
    events: Mapped[list[DispositionEvent]] = relationship(
        back_populates="opportunity", order_by="DispositionEvent.id"
    )
    last_dispositioned_by_user: Mapped[User | None] = relationship(foreign_keys=[last_dispositioned_by])


class OpportunitySource(Base):
    """One CSV row that supports an opportunity: evidence plus full lineage back to the upload."""

    __tablename__ = "opportunity_sources"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), index=True
    )
    batch_id: Mapped[int] = mapped_column(ForeignKey("upload_batches.id"), index=True)
    row_number: Mapped[int] = mapped_column(Integer)
    source_file: Mapped[str | None] = mapped_column(String(512))
    initiative: Mapped[str] = mapped_column(String(64))
    evidence: Mapped[str | None] = mapped_column(Text)
    last_dos: Mapped[date | None] = mapped_column(Date)
    payer_id: Mapped[int] = mapped_column(ForeignKey("payers.id"))
    policy_number: Mapped[str] = mapped_column(String(64))
    provider_id: Mapped[int] = mapped_column(ForeignKey("providers.id"))
    reported_hcc_code: Mapped[str | None] = mapped_column(String(16))
    reported_hcc_description: Mapped[str | None] = mapped_column(Text)
    # sha256 of the normalised row: exact duplicates (same row in a re-upload) are skipped.
    row_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    opportunity: Mapped[Opportunity] = relationship(back_populates="sources")
    payer: Mapped[Payer] = relationship()
    provider: Mapped[Provider] = relationship()
    batch: Mapped[UploadBatch] = relationship()


class DispositionEvent(Base):
    """Append-only audit trail. Never updated or deleted."""

    __tablename__ = "disposition_events"
    __table_args__ = (Index("ix_disp_events_opp_created", "opportunity_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("opportunities.id", ondelete="CASCADE"))
    previous_status: Mapped[str] = mapped_column(String(32))
    new_status: Mapped[str] = mapped_column(String(32))
    note: Mapped[str] = mapped_column(Text)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    opportunity: Mapped[Opportunity] = relationship(back_populates="events")
    user: Mapped[User] = relationship()


class AccessLog(Base):
    """PHI access log (HIPAA): who looked at / changed what, and when."""

    __tablename__ = "access_log"
    __table_args__ = (Index("ix_access_log_created", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    action: Mapped[str] = mapped_column(String(64))  # e.g. view_member, set_disposition, upload, login
    resource_type: Mapped[str | None] = mapped_column(String(64))
    resource_id: Mapped[str | None] = mapped_column(String(128))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    user: Mapped[User | None] = relationship()
