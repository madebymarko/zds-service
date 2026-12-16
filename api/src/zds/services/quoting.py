"""Issuing the quote the client must agree before anyone is dispatched.

The quote **pins** the fee schedule version in force on the day it is issued, so
a later fee change cannot rewrite it. It states the warranty *condition* — not
the outcome. The outcome is not knowable yet: nobody knows whether a part is
needed until a technician looks.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.config import Settings
from zds.domain import pricing
from zds.domain.errors import InvalidRequest
from zds.domain.states import State
from zds.models import Fault, FeeSchedule, Installation, Quote
from zds.services.transitions import Actor, transition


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


def format_money(amount_cents: int, currency: str) -> str:
    return f"{currency} {amount_cents / 100:,.2f}"


def warranty_condition_text(
    *,
    installed_on: date,
    call_out_fee: int,
    currency: str,
    window_days: int,
    call_out_waived: bool,
) -> str:
    """What the client is agreeing to, stated before any work happens.

    Deliberately conditional. The warranty is settled when the job is closed and
    the parts are known, never here.
    """
    window_ends = installed_on.toordinal() + window_days
    ends_on = date.fromordinal(window_ends)

    if call_out_waived:
        return (
            "No call-out is charged on a reopened fault. If a part has to be replaced, "
            "the part is charged. You will receive an invoice when the job is closed, "
            "stating in full how the amount was reached."
        )

    fee = format_money(call_out_fee, currency)
    return (
        f"This installation was commissioned on {installed_on.isoformat()}, so its "
        f"{window_days}-day workmanship warranty runs until {ends_on.isoformat()}. "
        f"If the technician resolves the fault within that window and no part has to be "
        f"replaced, the work is covered by the warranty and you pay nothing. If any part "
        f"has to be replaced, the fault is equipment failure rather than workmanship: the "
        f"call-out of {fee} and the part are charged. Whether a part is needed cannot be "
        f"known until a technician has looked, so this is decided when the job is closed. "
        f"Your invoice will state in full how the amount was reached."
    )


async def issue_quote(
    session: AsyncSession,
    *,
    fault: Fault,
    actor: Actor,
    settings: Settings,
) -> Quote:
    """Quote a reported fault and move it to ``quoted``.

    The quote row and the state change land in one transaction.
    """
    if fault.state is not State.reported and fault.state is not State.declined:
        raise InvalidRequest(f"a fault in {fault.state} cannot be quoted")

    installed_on = await session.scalar(
        select(Installation.installed_on).where(Installation.id == fault.installation_id)
    )
    if installed_on is None:
        raise InvalidRequest("the fault's installation is missing an installation date")

    today = datetime.now(UTC).date()
    schedule = pricing.resolve_fee_schedule(await fee_schedules(session), today)

    call_out_fee = 0 if fault.parent_call_out_waived else schedule.call_out_fee
    condition = warranty_condition_text(
        installed_on=installed_on,
        call_out_fee=schedule.call_out_fee,
        currency=schedule.currency,
        window_days=settings.warranty_window_days,
        call_out_waived=fault.parent_call_out_waived,
    )

    quote = Quote(
        fault_id=fault.id,
        fee_schedule_version=schedule.version,
        call_out_fee=call_out_fee,
        currency=schedule.currency,
        warranty_condition_text=condition,
    )

    async def add_quote(session: AsyncSession, _fault: Fault) -> None:
        session.add(quote)

    await transition(
        session,
        fault_id=fault.id,
        to_state=State.quoted,
        actor=actor,
        reason="quote issued",
        side_effect=add_quote,
    )
    return quote


async def accept_quote(session: AsyncSession, *, fault: Fault, actor: Actor) -> None:
    """The client agrees the charge. Only now can a technician be dispatched."""

    async def stamp(session: AsyncSession, fault: Fault) -> None:
        quote = await session.scalar(
            select(Quote)
            .where(Quote.fault_id == fault.id, Quote.declined_at.is_(None))
            .order_by(Quote.issued_at.desc())
            .limit(1)
        )
        if quote is None:
            raise InvalidRequest("this fault has no open quote to accept")
        quote.accepted_at = datetime.now(UTC)

    await transition(
        session,
        fault_id=fault.id,
        to_state=State.accepted,
        actor=actor,
        reason="quote accepted by the client",
        side_effect=stamp,
    )


async def decline_quote(
    session: AsyncSession, *, fault: Fault, actor: Actor, reason: str | None = None
) -> None:
    async def stamp(session: AsyncSession, fault: Fault) -> None:
        quote = await session.scalar(
            select(Quote)
            .where(Quote.fault_id == fault.id, Quote.accepted_at.is_(None))
            .order_by(Quote.issued_at.desc())
            .limit(1)
        )
        if quote is None:
            raise InvalidRequest("this fault has no open quote to decline")
        quote.declined_at = datetime.now(UTC)

    await transition(
        session,
        fault_id=fault.id,
        to_state=State.declined,
        actor=actor,
        reason=reason or "quote declined by the client",
        side_effect=stamp,
    )
