"""Installation reports, and installation feedback."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, EmailStr, Field

from zds.domain.classification import InstallationKind
from zds.schemas.accounts import SystemOut
from zds.schemas.common import ApiModel


class NewClientIn(BaseModel):
    name: str = Field(min_length=2, max_length=200, description="The person who will sign in.")
    email: EmailStr
    phone: str | None = Field(default=None, max_length=40)
    organisation: str | None = Field(default=None, max_length=200)


class NewSiteIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    address: str = Field(min_length=5, max_length=1000)


class InstallationReportIn(BaseModel):
    """Either ``client_id`` or ``new_client``; either ``site_id`` or ``new_site``."""

    client_id: uuid.UUID | None = None
    new_client: NewClientIn | None = None
    site_id: uuid.UUID | None = None
    new_site: NewSiteIn | None = None
    systems: list[InstallationKind] = Field(min_length=1, max_length=len(InstallationKind))
    installed_on: date
    work_done: str = Field(min_length=3, max_length=4000)
    minutes_spent: int = Field(ge=0, le=60 * 24 * 7)


class InstallationFeedbackIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=2000)


class InstallationReportOut(ApiModel):
    id: uuid.UUID
    technician_id: uuid.UUID
    technician_name: str = ""
    client_id: uuid.UUID
    client_name: str = ""
    site_id: uuid.UUID
    site_name: str = ""
    address: str = ""
    installed_on: date
    work_done: str
    minutes_spent: int
    enrolled_client: bool
    filed_at: datetime
    systems: list[SystemOut] = Field(default_factory=list)
    rating: int | None = None
    comment: str | None = None
    """The client's feedback on the installation, once given."""


class ClientSummaryOut(ApiModel):
    """For the technician's "existing client" picker."""

    id: uuid.UUID
    name: str
    contact_name: str | None
    contact_email: str | None
