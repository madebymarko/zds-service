"""What clients said about the work: was it fixed, a rating, a comment."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from zds.domain.classification import InstallationKind
from zds.models.base import Base, uuid_pk


class FeedbackSubject(StrEnum):
    fault = "fault"
    installation = "installation"
    """An installation report (Phase 14)."""


subject_enum = Enum(FeedbackSubject, name="feedback_subject", native_enum=True)
subject_enum_existing = Enum(
    FeedbackSubject, name="feedback_subject", native_enum=True, create_type=False
)
"""The same type, for job cards: created with ``feedback``, never twice."""
system_kind_enum = Enum(
    InstallationKind, name="installation_kind", native_enum=True, create_type=False
)


class Feedback(Base):
    """One per subject, from the client the subject belongs to.

    ``subject_id`` points at a fault or an installation report, so it carries
    no foreign key. ``technician_id`` and ``system_kind`` are copied in when the
    feedback is given, so the admin's list filters without joining both kinds
    of subject.
    """

    __tablename__ = "feedback"
    __table_args__ = (
        UniqueConstraint("subject_kind", "subject_id"),
        CheckConstraint("rating BETWEEN 1 AND 5", name="rating_one_to_five"),
        CheckConstraint(
            "(subject_kind = 'fault') = (resolved IS NOT NULL)",
            name="resolved_for_faults_only",
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    client_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("clients.id", ondelete="CASCADE"), nullable=False
    )
    subject_kind: Mapped[FeedbackSubject] = mapped_column(subject_enum, nullable=False)
    subject_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    technician_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    system_kind: Mapped[InstallationKind | None] = mapped_column(system_kind_enum)
    resolved: Mapped[bool | None] = mapped_column(Boolean)
    """Faults only: the client's answer to "Was the fault resolved?"."""
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    submitted_by: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
