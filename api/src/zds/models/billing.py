"""Fee schedules, invoices and their lines, fault reports; quotes and parts for history."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from zds.domain.invoicing import LineKind
from zds.models.base import Base, TimestampMixin, uuid_pk

line_kind_enum = Enum(LineKind, name="invoice_line_kind", native_enum=True, validate_strings=True)


class FeeSchedule(Base, TimestampMixin):
    """Append-only. Changing a fee **inserts a new row**.

    A database trigger raises on UPDATE and DELETE, so history cannot rewrite
    itself even by accident. The charge notice quotes the rate in force, and
    the technician's invoice form starts from it.
    """

    __tablename__ = "fee_schedules"
    __table_args__ = (
        UniqueConstraint("version"),
        CheckConstraint("call_out_fee >= 0", name="call_out_fee_non_negative"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    version: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    call_out_fee: Mapped[int] = mapped_column(Integer, nullable=False)
    """Minor units (cents)."""
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )


class Quote(Base, TimestampMixin):
    """No longer written (Revision 2). Kept for history.

    The charge the client was asked to agree before anyone was dispatched.

    ``fee_schedule_version`` is pinned at creation. ``warranty_condition_text``
    states the *condition* — the warranty itself is not settled until the
    technician closes the job and the parts are known.
    """

    __tablename__ = "quotes"

    id: Mapped[uuid.UUID] = uuid_pk()
    fault_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("faults.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    fee_schedule_version: Mapped[int] = mapped_column(Integer, nullable=False)
    call_out_fee: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    warranty_condition_text: Mapped[str] = mapped_column(Text, nullable=False)
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    declined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PartReplaced(Base, TimestampMixin):
    """Parts logged before Revision 2. Read-only history: new parts are invoice lines."""

    __tablename__ = "parts_replaced"
    __table_args__ = (CheckConstraint("part_cost >= 0", name="part_cost_non_negative"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    fault_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("faults.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    part_cost: Mapped[int] = mapped_column(Integer, nullable=False)
    """Minor units (cents)."""
    logged_by: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    logged_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Invoice(Base, TimestampMixin):
    """The invoice the technician wrote when they closed the job.

    Immutable once issued. The admin corrects one by voiding it and issuing a
    replacement (``replaces_id``), which keeps both. ``reason_text`` is always
    populated, warranty or not: a disputed charge is answered from this row.

    One live invoice per fault: unique on ``fault_id`` where ``voided_at`` is null.
    """

    __tablename__ = "invoices"
    __table_args__ = (
        Index(
            "uq_invoices_live_fault_id",
            "fault_id",
            unique=True,
            postgresql_where=text("voided_at IS NULL"),
        ),
        CheckConstraint(
            "(voided_at IS NULL AND voided_by IS NULL AND void_reason IS NULL)"
            " OR (voided_at IS NOT NULL AND voided_by IS NOT NULL AND void_reason IS NOT NULL)",
            name="void_is_complete",
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    fault_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("faults.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    call_out_amount: Mapped[int] = mapped_column(Integer, nullable=False)
    parts_amount: Mapped[int] = mapped_column(Integer, nullable=False)
    total: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    warranty_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason_text: Mapped[str] = mapped_column(Text, nullable=False)
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    written_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    """Null only on invoices computed before Revision 2."""
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    voided_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    void_reason: Mapped[str | None] = mapped_column(Text)
    replaces_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("invoices.id", ondelete="RESTRICT"), unique=True
    )


class InvoiceLine(Base):
    """One line of an invoice: the call-out, or a spare part and its cost."""

    __tablename__ = "invoice_lines"
    __table_args__ = (CheckConstraint("amount >= 0", name="amount_non_negative"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[LineKind] = mapped_column(line_kind_enum, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    """Minor units (cents)."""


class FaultReport(Base):
    """The technician's resolution report, filed when they close the job."""

    __tablename__ = "fault_reports"
    __table_args__ = (CheckConstraint("minutes_spent >= 0", name="minutes_spent_non_negative"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    fault_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("faults.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    technician_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    found: Mapped[str] = mapped_column(Text, nullable=False)
    """The fault as the technician found it."""
    resolution: Mapped[str] = mapped_column(Text, nullable=False)
    """How it was resolved."""
    minutes_spent: Mapped[int] = mapped_column(Integer, nullable=False)
    filed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
