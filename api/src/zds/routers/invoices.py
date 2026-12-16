"""Invoices. The reason text is always there, covered or not."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select

from zds.auth.deps import CurrentUser, ScopedFault, SessionDep, require_role
from zds.domain.errors import NotFound
from zds.domain.states import Role
from zds.models import Fault, Invoice
from zds.schemas.billing import InvoiceOut

router = APIRouter(tags=["invoices"])


@router.get("/invoices", response_model=list[InvoiceOut])
async def list_invoices(user: CurrentUser, session: SessionDep) -> list[InvoiceOut]:
    """Scoped in the query: a client sees only their own invoices."""
    query = select(Invoice).join(Fault, Fault.id == Invoice.fault_id)
    if user.role is Role.client:
        query = query.where(Fault.client_id == user.client_id)
    elif user.role is Role.technician:
        query = query.where(Fault.assigned_to == user.id)
    rows = await session.scalars(query.order_by(Invoice.issued_at.desc()))
    return [InvoiceOut.model_validate(row) for row in rows]


@router.get("/faults/{fault_id}/invoice", response_model=InvoiceOut)
async def invoice_for_fault(fault: ScopedFault, session: SessionDep) -> InvoiceOut:
    invoice = await session.scalar(select(Invoice).where(Invoice.fault_id == fault.id))
    if invoice is None:
        raise NotFound("this fault has not been invoiced yet")
    return InvoiceOut.model_validate(invoice)


@router.post(
    "/invoices/{invoice_id}/paid",
    response_model=InvoiceOut,
    dependencies=[Depends(require_role(Role.office))],
)
async def mark_paid(invoice_id: str, session: SessionDep) -> InvoiceOut:
    from datetime import UTC, datetime
    from uuid import UUID

    try:
        parsed = UUID(invoice_id)
    except ValueError as exc:
        raise NotFound("no such invoice") from exc

    invoice = await session.scalar(select(Invoice).where(Invoice.id == parsed))
    if invoice is None:
        raise NotFound("no such invoice")
    invoice.paid_at = datetime.now(UTC)
    await session.commit()
    return InvoiceOut.model_validate(invoice)
