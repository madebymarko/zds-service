"""Technicians, as the admin manages them."""

from __future__ import annotations

import uuid
from typing import Annotated

from pydantic import BaseModel, EmailStr, Field, StringConstraints

from zds.domain.classification import InstallationKind
from zds.schemas.common import ApiModel

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
Skills = Annotated[list[InstallationKind], Field(min_length=1, max_length=len(InstallationKind))]


class TechnicianIn(BaseModel):
    name: Name
    email: EmailStr
    skills: Skills


class TechnicianUpdateIn(BaseModel):
    """Only what is sent changes. The email is fixed: it is how they sign in."""

    name: Name | None = None
    skills: Skills | None = None
    is_active: bool | None = None


class TechnicianOut(ApiModel):
    id: uuid.UUID
    name: str
    email: str
    is_active: bool
    skills: list[InstallationKind]
    open_jobs: int
