from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field

from zds.schemas.common import ApiModel


class QuoteOut(ApiModel):
    id: uuid.UUID
    fault_id: uuid.UUID
    fee_schedule_version: int
    call_out_fee: int
    currency: str
    warranty_condition_text: str
    issued_at: datetime
    accepted_at: datetime | None
    declined_at: datetime | None


class LogPartIn(BaseModel):
    description: str = Field(min_length=2, max_length=500)
    part_cost: int = Field(ge=0, description="Minor units (cents).")


class PartOut(ApiModel):
    id: uuid.UUID
    description: str
    part_cost: int
    logged_at: datetime


class InvoiceOut(ApiModel):
    id: uuid.UUID
    fault_id: uuid.UUID
    call_out_amount: int
    parts_amount: int
    total: int
    currency: str
    warranty_applied: bool
    reason_text: str
    issued_at: datetime
    paid_at: datetime | None


class FeeScheduleOut(ApiModel):
    version: int
    effective_from: date | None = None
    call_out_fee: int
    currency: str
