"""Closing a job: the technician's report and invoice, and the admin's void and reissue.

Revision 2, rule 2: the invoice is what the technician wrote. Closing is one
request: the resolution report, the minutes spent, and the invoice lines. The
fault moves to ``closed`` with both written in the same transaction, and the
admin and the client are told. An issued invoice is never edited; the admin
voids it and issues a replacement, keeping both.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.domain import invoicing
from zds.domain.errors import InvalidRequest, NotFound, NotPermitted
from zds.domain.notice import format_money
from zds.domain.states import Role, State
from zds.models import Fault, FaultReport, Invoice, InvoiceLine, PartReplaced
from zds.services import charges, outbox
from zds.services.transitions import Actor, transition


@dataclass(frozen=True, slots=True)
class InvoiceDraft:
    """The invoice as the form submits it, before it is checked."""

    call_out: int
    parts: Sequence[invoicing.Part]
    warranty_applied: bool
    reason: str | None


@dataclass(frozen=True, slots=True)
class Expected:
    """What the close form prefills: the call-out that needs no reason."""

    call_out: int
    standard_rate: int
    currency: str
    reopened: bool


async def parts_for(session: AsyncSession, fault_id: uuid.UUID) -> list[PartReplaced]:
    """Parts logged before Revision 2. Read-only history."""
    rows = await session.scalars(
        select(PartReplaced)
        .where(PartReplaced.fault_id == fault_id)
        .order_by(PartReplaced.logged_at)
    )
    return list(rows)


async def expected_charges(session: AsyncSession, fault: Fault) -> Expected:
    """The standard rate the client's notice named, or 0 on a return visit.

    The rate is the one in force on the day the fault was logged, which is the
    rate the charge notice quoted.
    """
    logged_on = (fault.charge_notice_shown_at or fault.created_at).date()
    rate = await charges.standard_rate(session, logged_on)
    if rate is None:
        raise InvalidRequest(
            f"no fee schedule was in force on {logged_on.isoformat()}, so there is no "
            "standard call-out to start the invoice from"
        )
    reopened = fault.parent_call_out_waived
    return Expected(
        call_out=invoicing.expected_call_out(rate.call_out_fee, reopened=reopened),
        standard_rate=rate.call_out_fee,
        currency=rate.currency,
        reopened=reopened,
    )


def _invoice_rows(
    written: invoicing.WrittenInvoice,
    *,
    fault_id: uuid.UUID,
    written_by: uuid.UUID,
    replaces_id: uuid.UUID | None = None,
) -> tuple[Invoice, list[InvoiceLine]]:
    invoice = Invoice(
        id=uuid.uuid4(),
        fault_id=fault_id,
        call_out_amount=written.call_out_amount,
        parts_amount=written.parts_amount,
        total=written.total,
        currency=written.currency,
        warranty_applied=written.warranty_applied,
        reason_text=written.reason_text,
        written_by=written_by,
        replaces_id=replaces_id,
    )
    lines = [
        InvoiceLine(
            invoice_id=invoice.id,
            position=i,
            kind=line.kind,
            description=line.description,
            amount=line.amount,
        )
        for i, line in enumerate(written.lines)
    ]
    return invoice, lines


async def close_job(
    session: AsyncSession,
    *,
    fault: Fault,
    actor: Actor,
    found: str,
    resolution: str,
    minutes_spent: int,
    draft: InvoiceDraft,
) -> Invoice:
    """The technician closes the job with their report and invoice, in one transaction.

    Two concurrent closes cannot both succeed: the transition locks the fault
    and the second finds it ``closed``. The partial unique index on live
    invoices backs that up.
    """
    if actor.role is not Role.technician or actor.id is None:
        raise NotPermitted("only the technician on the job closes it")
    if fault.state is not State.in_progress:
        raise InvalidRequest(f"a fault in {fault.state} cannot be closed")
    if not found.strip() or not resolution.strip():
        raise InvalidRequest("say what you found and how you resolved it")
    if minutes_spent < 0:
        raise InvalidRequest("time spent cannot be negative")

    expected = await expected_charges(session, fault)
    written = invoicing.write(
        call_out=draft.call_out,
        parts=draft.parts,
        warranty_applied=draft.warranty_applied,
        reason=draft.reason,
        expected_call_out=expected.call_out,
        currency=expected.currency,
    )
    invoice, lines = _invoice_rows(written, fault_id=fault.id, written_by=actor.id)
    report = FaultReport(
        fault_id=fault.id,
        technician_id=actor.id,
        found=found.strip(),
        resolution=resolution.strip(),
        minutes_spent=minutes_spent,
    )

    async def write_report_and_invoice(session: AsyncSession, _fault: Fault) -> None:
        session.add_all([report, invoice])
        await session.flush()
        session.add_all(lines)

    await transition(
        session,
        fault_id=fault.id,
        to_state=State.closed,
        actor=actor,
        reason="job closed with the technician's report and invoice",
        side_effect=write_report_and_invoice,
        extra_payload={
            "invoice_id": str(invoice.id),
            "total": format_money(invoice.total, invoice.currency),
        },
    )
    return invoice


async def reissue_invoice(
    session: AsyncSession,
    *,
    invoice_id: uuid.UUID,
    actor: Actor,
    void_reason: str,
    draft: InvoiceDraft,
) -> Invoice:
    """The admin voids an invoice and issues its replacement, keeping both.

    A paid invoice is refused: reissuing it would ask the client to pay again.
    """
    if actor.role is not Role.office or actor.id is None:
        raise NotPermitted("only the admin voids and reissues invoices")
    if not void_reason.strip():
        raise InvalidRequest("say why the invoice is being voided")

    if session.in_transaction():
        await session.commit()
    async with session.begin():
        old = await session.scalar(
            select(Invoice).where(Invoice.id == invoice_id).with_for_update()
        )
        if old is None:
            raise NotFound("no such invoice")
        if old.voided_at is not None:
            raise InvalidRequest("this invoice is already void; reissue its replacement")
        if old.paid_at is not None:
            raise InvalidRequest("this invoice has been paid, so it cannot be voided")

        fault = await session.scalar(select(Fault).where(Fault.id == old.fault_id))
        assert fault is not None
        expected = await expected_charges(session, fault)
        written = invoicing.write(
            call_out=draft.call_out,
            parts=draft.parts,
            warranty_applied=draft.warranty_applied,
            reason=draft.reason,
            expected_call_out=expected.call_out,
            currency=old.currency,
        )

        old.voided_at = datetime.now(UTC)
        old.voided_by = actor.id
        old.void_reason = void_reason.strip()
        # The void must reach the database before the replacement does, or the
        # partial unique index sees two live invoices for the fault.
        await session.flush()

        new, lines = _invoice_rows(
            written, fault_id=fault.id, written_by=actor.id, replaces_id=old.id
        )
        session.add(new)
        await session.flush()
        session.add_all(lines)

        payload = {
            "type": "invoice.reissued",
            "fault_id": str(fault.id),
            "invoice_id": str(new.id),
            "voided_invoice_id": str(old.id),
            "total": format_money(new.total, new.currency),
        }
        await outbox.enqueue_for_client(
            session, client_id=fault.client_id, kind="invoice.reissued", payload=payload
        )
        channels = [outbox.OFFICE_CHANNEL, outbox.client_channel(fault.client_id)]
        if old.written_by is not None and old.written_by != actor.id:
            await outbox.enqueue(
                session, kind="invoice.voided", payload=payload, target_user_id=old.written_by
            )
            channels.append(outbox.technician_channel(old.written_by))
        await outbox.notify(session, channels, payload)
    return new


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
