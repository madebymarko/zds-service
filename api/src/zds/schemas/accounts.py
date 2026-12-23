"""Sign-up, sites and systems."""

from __future__ import annotations

import uuid
from datetime import date

from pydantic import BaseModel, EmailStr, Field

from zds.domain.classification import InstallationKind
from zds.models import InstallationSource
from zds.schemas.common import ApiModel

Systems = list[InstallationKind]


class SiteIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    address: str = Field(min_length=5, max_length=1000)
    systems: Systems = Field(min_length=1, max_length=len(InstallationKind))


class SystemsIn(BaseModel):
    systems: Systems = Field(min_length=1, max_length=len(InstallationKind))


class SignUpIn(BaseModel):
    name: str = Field(min_length=2, max_length=200, description="The person signing up.")
    email: EmailStr
    phone: str | None = Field(default=None, max_length=40)
    organisation: str | None = Field(
        default=None, max_length=200, description="A business or estate name, if any."
    )
    site: SiteIn


class SignUpOut(BaseModel):
    """The same for a new address and one that already has an account."""

    sent: bool = True
    message: str = "Check your email for a sign-in code."


class SystemOut(ApiModel):
    id: uuid.UUID
    kind: InstallationKind
    installed_on: date | None
    source: InstallationSource


class SiteOut(ApiModel):
    id: uuid.UUID
    client_id: uuid.UUID
    name: str
    address: str
    installed_on: date | None
    systems: list[SystemOut] = Field(default_factory=list)
