"""Emails the admin writes to clients."""

from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from zds.models.base import Base, TimestampMixin, uuid_pk


class ClientMessage(Base, TimestampMixin):
    """What was written. Each recipient's copy is an outbox row, which says if it went."""

    __tablename__ = "client_messages"

    id: Mapped[uuid.UUID] = uuid_pk()
    """Chosen by the browser, so sending the same request twice sends one email."""
    client_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("clients.id", ondelete="RESTRICT"), index=True
    )
    """The one client it was for. None: everyone on the mailing list."""
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    sent_by: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
