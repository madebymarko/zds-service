"""The fee schedule's remaining job, and the charge notice.

``fee_schedules`` is append-only. Since 2026-12-23 the technician sets the
call-out fee on each invoice, so the notice names no rate and the invoice form
starts empty; the schedule now supplies only the currency.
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


def current_notice(*, repeat_visit: bool) -> str:
    """The notice the client must be shown before logging a fault."""
    return charge_notice(repeat_visit=repeat_visit)


async def currency(session: AsyncSession, on: date) -> str:
    """The currency invoices are written in: the fee schedule's, or USD if there is none."""
    rate = await standard_rate(session, on)
    return rate.currency if rate is not None else "USD"
