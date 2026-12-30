"""Clients, as the admin sees, edits and emails them."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, EmailStr, Field, StringConstraints

from zds.schemas.accounts import SiteOut
from zds.schemas.common import ApiModel
from zds.schemas.technicians import Name

# One line: a line break in a subject would start a new email header.
Subject = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10_000)]


class ClientOut(ApiModel):
    id: uuid.UUID
    name: str
    contact_name: str | None
    email: str | None
    """What they sign in with, and where email to them goes."""
    phone: str | None
    on_mailing_list: bool
    sites: int
    open_faults: int
    created_at: datetime


class MessageOut(ApiModel):
    id: uuid.UUID
    subject: str
    body: str
    to_all: bool
    sent_by: str
    created_at: datetime
    sent: int
    waiting: int
    failed: int


class ClientDetailOut(BaseModel):
    client: ClientOut
    sites: list[SiteOut]
    messages: list[MessageOut]


class ClientUpdateIn(BaseModel):
    """Only what is sent changes."""

    name: Name | None = None
    contact_name: Name | None = None
    email: EmailStr | None = None
    phone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] | None = None
    on_mailing_list: bool | None = None


class SiteUpdateIn(BaseModel):
    name: Name | None = None
    address: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=1000)]
        | None
    ) = None


class MessageIn(BaseModel):
    id: uuid.UUID = Field(description="Chosen by the browser: a repeat is not sent twice.")
    subject: Subject
    body: Body


class UnsubscribeIn(BaseModel):
    token: str = Field(max_length=500)
