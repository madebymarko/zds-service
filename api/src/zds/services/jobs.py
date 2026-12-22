"""Working a job: logging parts, and the invoice the technician closes it with.

Interim, until Phase 11 of Revision 2: the invoice is still computed, from the
standard rate the client's charge notice quoted and the parts logged, with the
old warranty rule. Phase 11 replaces that with the invoice the technician
writes. What has already changed is who closes: the technician, from
``in_progress``, in one step.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.config import Settings
from zds.domain import pricing, warranty
from zds.domain.errors import InvalidRequest, NotPermitted
from zds.domain.states import Role, State
from zds.models import Fault, Installation, Invoice, PartReplaced
from zds.services import charges
from zds.services.transitions import Actor, transition


async def log_part(
    session: AsyncSession,
    *,
    fault: Fault,
    actor: Actor,
    description: str,
    part_cost: int,
) -> PartReplaced:
    """Record a part the technician replaced.

    **This is what voids the client's workmanship warranty.** The close-job
    screen warns the technician before they get here.
    """
    if actor.role is not Role.technician:
        raise NotPermitted("only the technician on the job logs parts")
    if fault.assigned_to != actor.id:
        raise NotPermitted("a technician may only work faults assigned to them")
    if fault.state is not State.in_progress:
        raise InvalidRequest(f"parts cannot be logged against a fault in {fault.state}")
    if part_cost < 0:
        raise InvalidRequest("a part cost cannot be negative")

    part = PartReplaced(
        fault_id=fault.id,
        description=description,
        part_cost=part_cost,
        logged_by=actor.id,
    )
    session.add(part)
    await session.commit()
    return part


async def remove_part(
    session: AsyncSession, *, fault: Fault, actor: Actor, part_id: uuid.UUID
) -> None:
    """Undo a part logged by mistake, while the job is still open."""
    if actor.role is not Role.technician or fault.assigned_to != actor.id:
        raise NotPermitted("a technician may only work faults assigned to them")
    if fault.state is not State.in_progress:
        raise InvalidRequest(f"parts cannot be changed on a fault in {fault.state}")

    part = await session.scalar(
        select(PartReplaced).where(PartReplaced.id == part_id, PartReplaced.fault_id == fault.id)
    )
    if part is None:
        raise InvalidRequest("no such part on this fault")
    await session.delete(part)
    await session.commit()


async def parts_for(session: AsyncSession, fault_id: uuid.UUID) -> list[PartReplaced]:
    rows = await session.scalars(
        select(PartReplaced)
        .where(PartReplaced.fault_id == fault_id)
        .order_by(PartReplaced.logged_at)
    )
    return list(rows)


async def close_job(
    session: AsyncSession, *, fault: Fault, actor: Actor, settings: Settings
) -> Invoice:
    """The technician closes the job, and the invoice is issued with it.

    The call-out is the standard rate in force on the day the fault was logged,
    which is the rate the client's charge notice named.
    """
    if fault.state is not State.in_progress:
        raise InvalidRequest(f"a fault in {fault.state} cannot be closed")

    # One invoice per fault. A second close would otherwise fail on the unique
    # constraint as a 500 rather than as a stated rule.
    already = await session.scalar(select(Invoice.id).where(Invoice.fault_id == fault.id))
    if already is not None:
        raise InvalidRequest("this fault has already been invoiced")

    installed_on = await session.scalar(
        select(Installation.installed_on).where(Installation.id == fault.installation_id)
    )
    if installed_on is None:
        raise InvalidRequest("the fault's installation is missing an installation date")

    resolved_at = datetime.now(UTC)
    part_costs = [p.part_cost for p in await parts_for(session, fault.id)]

    outcome = warranty.determine(
        installed_on=installed_on,
        resolved_on=resolved_at.date(),
        parts_count=len(part_costs),
        window_days=settings.warranty_window_days,
    )

    logged_on = (fault.charge_notice_shown_at or fault.created_at).date()
    rate = await charges.standard_rate(session, logged_on)
    if rate is None:
        raise InvalidRequest(
            f"no fee schedule was in force on {logged_on.isoformat()}, so there is no "
            "standard call-out to invoice"
        )

    totals = pricing.compute_invoice(
        call_out_fee=rate.call_out_fee,
        part_costs=part_costs,
        warranty=outcome,
        currency=rate.currency,
        call_out_waived=fault.parent_call_out_waived,
    )

    invoice = Invoice(
        fault_id=fault.id,
        call_out_amount=totals.call_out_amount,
        parts_amount=totals.parts_amount,
        total=totals.total,
        currency=totals.currency,
        warranty_applied=totals.warranty_applied,
        reason_text=totals.reason_text,
    )

    async def add_invoice(session: AsyncSession, _fault: Fault) -> None:
        session.add(invoice)

    await transition(
        session,
        fault_id=fault.id,
        to_state=State.closed,
        actor=actor,
        reason="job closed and invoiced",
        side_effect=add_invoice,
    )
    return invoice


async def reopen(
    session: AsyncSession,
    *,
    fault: Fault,
    actor: Actor,
    description: str,
    charge_notice_text: str,
) -> Fault:
    """Reopen a closed fault: the client says it is not fixed.

    The reopened fault is a new row linked to its parent, logged and assigned
    like any other, and it carries no second call-out fee. Parts on it are still
    charged. The caller has checked ``charge_notice_text`` is the return-visit
    notice.
    """
    from zds.services.transitions import report_fault

    if fault.state is not State.closed:
        raise InvalidRequest(f"a fault in {fault.state} cannot be reopened")

    child = await report_fault(
        session,
        installation_id=fault.installation_id,
        actor=actor,
        description=description,
        charge_notice_text=charge_notice_text,
        reopened_from=fault.id,
    )
    await transition(
        session,
        fault_id=fault.id,
        to_state=State.reopened,
        actor=actor,
        reason=f"reopened as {child.id}",
    )
    return child


async def open_job_count(session: AsyncSession, technician_id: uuid.UUID) -> int:
    return (
        await session.scalar(
            select(func.count())
            .select_from(Fault)
            .where(
                Fault.assigned_to == technician_id,
                Fault.state.in_((State.assigned, State.in_progress)),
            )
        )
        or 0
    )
