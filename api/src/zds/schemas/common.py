"""Shared response pieces."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Money(ApiModel):
    """Always integer minor units, with the currency beside it."""

    amount: int
    currency: str

    @property
    def formatted(self) -> str:
        return f"{self.currency} {self.amount / 100:,.2f}"


class Ok(BaseModel):
    ok: bool = True
    message: str | None = None
