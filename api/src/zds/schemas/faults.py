from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field

from zds.domain.classification import Classification, InstallationKind
from zds.domain.states import Role, State
from zds.schemas.common import ApiModel


class ReportFaultIn(BaseModel):
    installation_id: uuid.UUID
    description: str = Field(min_length=3, max_length=4000)
    classification: Classification | None = None
    charge_notice_text: str = Field(min_length=1, max_length=2000)
    """The notice the client was shown, exactly as ``GET /faults/charge-notice`` gave it."""


class ChargeNoticeOut(BaseModel):
    """What the client must see before logging a fault. Built by the server."""

    text: str
    call_out_fee: int | None
    """The standard rate in cents, or ``None`` if no fee schedule is in force."""
    currency: str | None


class AssignIn(BaseModel):
    technician_id: uuid.UUID | None = None
    """Omit to let the server pick the least-loaded capable technician."""
    reason: str | None = Field(default=None, max_length=1000)


class ReasonIn(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


class ReopenIn(BaseModel):
    description: str = Field(min_length=3, max_length=4000)
    charge_notice_text: str = Field(min_length=1, max_length=2000)
    """The return-visit notice, from ``GET /faults/charge-notice?repeat_visit=true``."""


class InstallationOut(ApiModel):
    id: uuid.UUID
    kind: InstallationKind
    installed_on: date | None = None
    site_name: str | None = None
    address: str | None = None


class TransitionOut(ApiModel):
    from_state: State | None
    to_state: State
    actor_role: Role | None
    reason: str | None
    occurred_at: datetime


class FaultOut(ApiModel):
    id: uuid.UUID
    state: State
    description: str
    classification: Classification | None
    installation_id: uuid.UUID
    client_id: uuid.UUID
    assigned_to: uuid.UUID | None
    reopened_from: uuid.UUID | None
    parent_call_out_waived: bool
    created_at: datetime
    charge_notice_text: str | None
    started_at: datetime | None
    closed_at: datetime | None


class FaultDetailOut(FaultOut):
    installation: InstallationOut | None = None
    transitions: list[TransitionOut] = Field(default_factory=list)
    assigned_to_name: str | None = None
    client_name: str | None = None
