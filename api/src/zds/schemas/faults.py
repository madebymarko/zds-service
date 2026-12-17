from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field

from zds.domain.classification import Classification, InstallationKind
from zds.domain.states import Role, State
from zds.schemas.billing import QuoteOut
from zds.schemas.common import ApiModel


class ReportFaultIn(BaseModel):
    installation_id: uuid.UUID
    description: str = Field(min_length=3, max_length=4000)
    classification: Classification | None = None


class AssignIn(BaseModel):
    technician_id: uuid.UUID | None = None
    """Omit to let the server pick the least-loaded capable technician."""


class ReasonIn(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


class ReopenIn(BaseModel):
    description: str = Field(min_length=3, max_length=4000)


class InstallationOut(ApiModel):
    id: uuid.UUID
    kind: InstallationKind
    installed_on: date | None = None
    """The warranty clock runs from here, so the client area shows it."""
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
    resolved_on: datetime | None
    closed_at: datetime | None


class ReportedFaultOut(FaultOut):
    """What the client gets back the moment they describe a fault.

    The quote comes with it, because reporting is not finished until the client
    has seen the call-out charge and agreed it. ``quote`` is ``None`` only if
    pricing failed — no fee schedule in force, or an installation with no
    commissioning date — in which case the fault waits at ``reported`` for the
    office to price it by hand.
    """

    quote: QuoteOut | None = None


class FaultDetailOut(FaultOut):
    installation: InstallationOut | None = None
    transitions: list[TransitionOut] = Field(default_factory=list)
    assigned_to_name: str | None = None
    client_name: str | None = None
