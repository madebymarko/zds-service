"""Clients, their sites and installations, and the people who use the system."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from zds.domain.classification import InstallationKind
from zds.domain.states import Role
from zds.models.base import Base, TimestampMixin, uuid_pk

kind_enum = Enum(
    InstallationKind, name="installation_kind", native_enum=True, validate_strings=True
)
role_enum = Enum(Role, name="user_role", native_enum=True, validate_strings=True)


class InstallationSource(StrEnum):
    zds = "zds"
    client = "client"


source_enum = Enum(
    InstallationSource, name="installation_source", native_enum=True, validate_strings=True
)


class Client(Base, TimestampMixin):
    __tablename__ = "clients"

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    contact_name: Mapped[str | None] = mapped_column(String(200))
    contact_email: Mapped[str | None] = mapped_column(String(320))
    contact_phone: Mapped[str | None] = mapped_column(String(40))
    unsubscribed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """Set: off the mailing list. They still get codes and emails about their own work."""

    sites: Mapped[list[Site]] = relationship(back_populates="client")


class Site(Base, TimestampMixin):
    """A client may have several sites, added by ZDS at installation or by the client."""

    __tablename__ = "sites"

    id: Mapped[uuid.UUID] = uuid_pk()
    client_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("clients.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    address: Mapped[str] = mapped_column(Text, nullable=False)
    installed_on: Mapped[date | None] = mapped_column(Date)

    client: Mapped[Client] = relationship(back_populates="sites")
    installations: Mapped[list[Installation]] = relationship(back_populates="site")


class Installation(Base, TimestampMixin):
    """Faults attach to an installation."""

    __tablename__ = "installations"

    id: Mapped[uuid.UUID] = uuid_pk()
    site_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("sites.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    kind: Mapped[InstallationKind] = mapped_column(kind_enum, nullable=False)
    installed_on: Mapped[date | None] = mapped_column(Date)
    """Unknown for a system the client added themselves."""
    notes: Mapped[str | None] = mapped_column(Text)
    source: Mapped[InstallationSource] = mapped_column(
        source_enum, nullable=False, default=InstallationSource.zds, server_default="zds"
    )
    """``zds``: installed and enrolled by a technician. ``client``: added at self-signup."""
    installation_report_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("installation_reports.id", ondelete="RESTRICT"),
        index=True,
    )
    """The report that installed it, for a system ZDS put in after Phase 14."""

    site: Mapped[Site] = relationship(back_populates="installations")


class User(Base, TimestampMixin):
    __tablename__ = "users"
    __table_args__ = (
        # ``system`` is an actor on the audit trail, never a person who signs in.
        CheckConstraint("role <> 'system'", name="role_not_system"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[Role] = mapped_column(role_enum, nullable=False)
    client_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("clients.id", ondelete="RESTRICT"), index=True
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )

    skills: Mapped[list[TechnicianSkill]] = relationship(back_populates="user")


class TechnicianSkill(Base, TimestampMixin):
    """Drives assignment: a technician is only assigned work they are capable of."""

    __tablename__ = "technician_skills"
    __table_args__ = (UniqueConstraint("user_id", "kind"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[InstallationKind] = mapped_column(kind_enum, nullable=False)

    user: Mapped[User] = relationship(back_populates="skills")
