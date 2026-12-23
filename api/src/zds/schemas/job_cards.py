"""Job cards for the admin."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel

from zds.schemas.common import ApiModel


class JobCardPart(BaseModel):
    description: str
    amount: int
    currency: str = "USD"


class JobCardOut(ApiModel):
    id: uuid.UUID
    subject_kind: str
    subject_id: uuid.UUID
    technician_id: uuid.UUID
    technician_name: str = ""
    client_id: uuid.UUID
    client_name: str = ""
    work_date: date
    minutes_spent: int
    parts: list[JobCardPart]
    summary: str
    generator: str
    """``model`` (Claude wrote the text) or ``template``."""
    model: str | None
    generated_at: datetime


class TechnicianWeekOut(BaseModel):
    technician_id: uuid.UUID
    technician_name: str
    faults: int
    installations: int
    minutes: int


class WeekOut(BaseModel):
    week_of: date
    """The Monday the week starts on."""
    technicians: list[TechnicianWeekOut]
    cards: list[JobCardOut]
