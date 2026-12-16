from __future__ import annotations

import uuid

from pydantic import BaseModel, EmailStr, Field

from zds.domain.states import Role
from zds.schemas.common import ApiModel


class RequestCodeIn(BaseModel):
    email: EmailStr


class RequestCodeOut(BaseModel):
    """Deliberately uninformative: it says the same thing for any address."""

    sent: bool = True
    message: str = "If that address belongs to an account, a sign-in code is on its way."


class VerifyIn(BaseModel):
    email: EmailStr
    code: str = Field(min_length=4, max_length=12)


class Me(ApiModel):
    id: uuid.UUID
    email: str
    name: str
    role: Role
    client_id: uuid.UUID | None
