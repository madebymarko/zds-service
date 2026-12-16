from __future__ import annotations

from pydantic import BaseModel, Field


class PushKeys(BaseModel):
    p256dh: str
    auth: str


class SubscribeIn(BaseModel):
    endpoint: str = Field(min_length=10)
    keys: PushKeys


class PushConfigOut(BaseModel):
    enabled: bool
    public_key: str | None = None
