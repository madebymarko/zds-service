"""Admins, as another admin manages them."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, EmailStr

from zds.schemas.common import ApiModel
from zds.schemas.technicians import Name


class AdminIn(BaseModel):
    name: Name
    email: EmailStr


class AdminUpdateIn(BaseModel):
    """Only what is sent changes. The email is fixed: it is how they sign in."""

    name: Name | None = None
    is_active: bool | None = None


class AdminOut(ApiModel):
    id: uuid.UUID
    name: str
    email: str
    is_active: bool
