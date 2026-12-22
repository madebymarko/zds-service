"""Faults and their append-only transition audit."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Text, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from zds.domain.classification import Classification
from zds.domain.states import Role, State
from zds.models.base import Base, TimestampMixin, uuid_pk

state_enum = Enum(State, name="fault_state", native_enum=True, validate_strings=True)
classification_enum = Enum(
    Classification, name="fault_classification", native_enum=True, validate_strings=True
)
actor_role_enum = Enum(Role, name="user_role", native_enum=True, create_type=False)


class Fault(Base, TimestampMixin):
    __tablename__ = "faults"

    id: Mapped[uuid.UUID] = uuid_pk()
    installation_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("installations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    client_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("clients.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    """Denormalised from the installation's site, for query scoping."""

    state: Mapped[State] = mapped_column(state_enum, nullable=False, index=True)
    reported_by: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    classification: Mapped[Classification | None] = mapped_column(classification_enum, index=True)
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    reopened_from: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("faults.id", ondelete="RESTRICT"), index=True
    )
    parent_call_out_waived: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    """True on a reopened fault: it carries no second call-out fee."""

    charge_notice_text: Mapped[str | None] = mapped_column(Text)
    """Exactly what the client was shown about the charge before logging (Revision 2,
    rule 1). Null only on faults reported before Revision 2, which were quoted instead."""
    charge_notice_shown_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """When the technician started work: the default start of the time spent."""

    resolved_on: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """Pre-Revision-2 history only; ``resolved`` is a retired state."""
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FaultTransition(Base):
    """Append-only audit. Every transition writes one row. No exceptions."""

    __tablename__ = "fault_transitions"

    id: Mapped[uuid.UUID] = uuid_pk()
    fault_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("faults.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    from_state: Mapped[State | None] = mapped_column(state_enum)
    """Null on the row that records the fault being reported."""
    to_state: Mapped[State] = mapped_column(state_enum, nullable=False)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    actor_role: Mapped[Role | None] = mapped_column(actor_role_enum)
    reason: Mapped[str | None] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
