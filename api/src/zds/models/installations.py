"""Installation reports: what a technician filed after installing a system.

Filing one enrols the client if they are new, creates or picks their site, and
adds the installed systems with ``source=zds``. The systems point back at the
report that put them in (``installations.installation_report_id``).
"""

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
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from zds.models.base import Base, uuid_pk


class InstallationReport(Base):
    __tablename__ = "installation_reports"
    __table_args__ = (CheckConstraint("minutes_spent >= 0", name="minutes_not_negative"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    technician_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    client_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("clients.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("sites.id", ondelete="RESTRICT"), nullable=False
    )
    installed_on: Mapped[date] = mapped_column(Date, nullable=False)
    work_done: Mapped[str] = mapped_column(Text, nullable=False)
    minutes_spent: Mapped[int] = mapped_column(Integer, nullable=False)
    enrolled_client: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    """True when this report created the client's account."""
    filed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
