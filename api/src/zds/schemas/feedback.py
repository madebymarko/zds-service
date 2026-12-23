from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from zds.schemas.common import ApiModel


class FaultFeedbackIn(BaseModel):
    """The client's answer to "Was the fault resolved?", with a rating."""

    resolved: bool
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=2000)
    still_wrong: str | None = Field(
        default=None, max_length=4000, description='"No" only: what the fault is doing now.'
    )
    charge_notice_text: str | None = Field(
        default=None,
        max_length=2000,
        description='"No" only: the return-visit notice the client was shown.',
    )

    @model_validator(mode="after")
    def no_needs_the_details(self) -> FaultFeedbackIn:
        if not self.resolved and (not self.still_wrong or not self.charge_notice_text):
            raise ValueError(
                "when it is not fixed, say what it is doing now and show the return-visit notice"
            )
        return self


class FeedbackOut(ApiModel):
    id: uuid.UUID
    subject_kind: str
    subject_id: uuid.UUID
    resolved: bool | None
    rating: int
    comment: str | None
    submitted_at: datetime
    child_fault_id: uuid.UUID | None = None
    """Set when "No" reopened the fault: the new fault carrying the return visit."""


class FeedbackListItem(FeedbackOut):
    client_name: str
    technician_id: uuid.UUID | None
    technician_name: str | None
    system_kind: str | None


class FeedbackListOut(BaseModel):
    items: list[FeedbackListItem]
    """Newest first, up to the limit asked for."""
    count: int
    """The totals cover every row that matches the filters, not only those listed."""
    average_rating: float | None
    not_resolved: int
