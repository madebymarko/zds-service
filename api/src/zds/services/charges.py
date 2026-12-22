"""The standard rate and the charge notice built from it.

``fee_schedules`` is append-only: changing the call-out fee inserts a new
version. Under Revision 2 it is the **standard rate**: the charge notice quotes
it, and the technician's invoice starts from it.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.domain import pricing
from zds.domain.errors import DomainError
from zds.domain.notice import charge_notice
from zds.models import FeeSchedule


async def fee_schedules(session: AsyncSession) -> list[pricing.FeeSchedule]:
    rows = await session.scalars(select(FeeSchedule))
    return [
        pricing.FeeSchedule(
            version=row.version,
            effective_from=row.effective_from,
            call_out_fee=row.call_out_fee,
            currency=row.currency,
        )
        for row in rows
    ]


async def standard_rate(session: AsyncSession, on: date) -> pricing.FeeSchedule | None:
    """The fee schedule in force on ``on``, or ``None`` if there is none yet."""
    try:
        return pricing.resolve_fee_schedule(await fee_schedules(session), on)
    except DomainError:
        return None


async def current_notice(session: AsyncSession, *, today: date, repeat_visit: bool) -> str:
    """The notice the client must be shown before logging a fault today."""
    return charge_notice(await standard_rate(session, today), repeat_visit=repeat_visit)
