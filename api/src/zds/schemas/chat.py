from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

from zds.domain.classification import Classification


class ChatTurnIn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class ChatIn(BaseModel):
    installation_id: uuid.UUID
    history: list[ChatTurnIn] = Field(min_length=1, max_length=40)


class ChatStatusOut(BaseModel):
    """Whether the assistant can run at all.

    When false the client skips the chat and reports the fault directly; the
    admin classifies it. This is a supported path, not an error.
    """

    available: bool
    message: str


class ClassifyOut(BaseModel):
    classification: Classification | None
    summary: str
    client_checks_exhausted: bool = False
    urgent: bool = False
    routed_to_office: bool = False
    """True when the assistant was unavailable: the fault is logged unclassified for the admin."""
