"""Fee schedules, quotes, parts and invoices."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from zds.models.base import Base, TimestampMixin, uuid_pk


class FeeSchedule(Base, TimestampMixin):
    """Append-only. Changing a fee **inserts a new row**.

    A database trigger raises on UPDATE and DELETE, so history cannot rewrite
    itself even by accident. Quotes pin a version; invoices read the pinned
    version, never "current".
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
    """The charge the client is asked to agree before anyone is dispatched.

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
    """The existence of any row here for a fault is what voids the warranty."""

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
    """``reason_text`` is always populated, covered or not.

    A disputed charge is answered from this row.
    """

    __tablename__ = "invoices"
    __table_args__ = (UniqueConstraint("fault_id"),)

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
