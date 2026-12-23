from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field

from zds.schemas.common import ApiModel


class PartOut(ApiModel):
    """A part logged before Revision 2. Read-only history."""

    id: uuid.UUID
    description: str
    part_cost: int
    logged_at: datetime


MAX_CENTS = 100_000_000


class PartIn(BaseModel):
    description: str = Field(min_length=2, max_length=500)
    amount: int = Field(ge=0, le=MAX_CENTS, description="Minor units (cents).")


class InvoiceDraftIn(BaseModel):
    """The invoice as the technician (or the admin, reissuing) writes it."""

    call_out: int = Field(ge=0, le=MAX_CENTS, description="Minor units (cents).")
    parts: list[PartIn] = Field(default_factory=list, max_length=50)
    warranty_applied: bool = False
    reason: str | None = Field(
        default=None,
        max_length=2000,
        description="Required when warranty applies or the call-out differs from the expected.",
    )


class CloseJobIn(BaseModel):
    """Closing a job is one request: the resolution report and the invoice."""

    found: str = Field(min_length=3, max_length=4000, description="The fault as found.")
    resolution: str = Field(min_length=3, max_length=4000, description="How it was resolved.")
    minutes_spent: int = Field(ge=0, le=7 * 24 * 60)
    invoice: InvoiceDraftIn


class ReissueIn(BaseModel):
    void_reason: str = Field(min_length=3, max_length=2000)
    invoice: InvoiceDraftIn


class CloseDraftOut(BaseModel):
    """What the close form starts from."""

    call_out: int
    """The expected call-out: the standard rate, or 0 on a return visit."""
    standard_rate: int
    currency: str
    reopened: bool
    minutes_since_start: int | None


class InvoiceLineOut(ApiModel):
    kind: str
    description: str
    amount: int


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
    written_by: uuid.UUID | None = None
    voided_at: datetime | None = None
    void_reason: str | None = None
    replaces_id: uuid.UUID | None = None


class FaultReportOut(ApiModel):
    found: str
    resolution: str
    minutes_spent: int
    filed_at: datetime
    technician_name: str | None = None


class InvoiceDocumentOut(InvoiceOut):
    """Everything the printable invoice shows."""

    lines: list[InvoiceLineOut] = Field(default_factory=list)
    written_by_name: str | None = None
    voided_by_name: str | None = None
    replaced_by_id: uuid.UUID | None = None
    client_name: str | None = None
    site_name: str | None = None
    address: str | None = None
    installation_kind: str | None = None
    fault_description: str | None = None
    report: FaultReportOut | None = None
    expected_call_out: int | None = None
    """What a reissue may charge without a reason: the standard rate, or 0 on a return visit."""


class FeeScheduleOut(ApiModel):
    version: int
    effective_from: date | None = None
    call_out_fee: int
    currency: str
