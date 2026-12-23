"""Invoices: listing, the printable document, void and reissue, and marking paid.

Scoped in the query, as everywhere: a client sees their own invoices, a
technician those they wrote or whose fault is theirs, the admin all of them.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import or_, select
from sqlalchemy.orm import aliased

from zds.auth.deps import CurrentUser, ScopedFault, SessionDep, actor_for, require_role
from zds.domain.errors import DomainError, InvalidRequest, NotFound
from zds.domain.states import Role
from zds.models import (
    Client,
    Fault,
    FaultReport,
    Installation,
    Invoice,
    InvoiceLine,
    Site,
    User,
)
from zds.routers.jobs import draft_from
from zds.schemas.billing import (
    FaultReportOut,
    InvoiceDocumentOut,
    InvoiceLineOut,
    InvoiceOut,
    ReissueIn,
)
from zds.services import jobs as job_service

router = APIRouter(tags=["invoices"])


def invoice_scope(user: User) -> list[Any]:
    """Filters on ``Invoice`` joined to ``Fault``."""
    if user.role is Role.client:
        return [Fault.client_id == user.client_id]
    if user.role is Role.technician:
        return [or_(Invoice.written_by == user.id, Fault.assigned_to == user.id)]
    return []


@router.get("/invoices", response_model=list[InvoiceOut])
async def list_invoices(user: CurrentUser, session: SessionDep) -> list[InvoiceOut]:
    """Newest first. Voided invoices are listed too, marked by ``voided_at``."""
    query = (
        select(Invoice)
        .join(Fault, Fault.id == Invoice.fault_id)
        .where(*invoice_scope(user))
        .order_by(Invoice.issued_at.desc())
    )
    rows = await session.scalars(query)
    return [InvoiceOut.model_validate(row) for row in rows]


@router.get("/invoices/{invoice_id}", response_model=InvoiceDocumentOut)
async def invoice_document(
    invoice_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> InvoiceDocumentOut:
    """Everything the printable invoice shows."""
    writer = aliased(User)
    voider = aliased(User)
    row = (
        await session.execute(
            select(Invoice, Fault, Installation, Site, Client, writer.name, voider.name)
            .join(Fault, Fault.id == Invoice.fault_id)
            .join(Installation, Installation.id == Fault.installation_id)
            .join(Site, Site.id == Installation.site_id)
            .join(Client, Client.id == Fault.client_id)
            .outerjoin(writer, writer.id == Invoice.written_by)
            .outerjoin(voider, voider.id == Invoice.voided_by)
            .where(Invoice.id == invoice_id, *invoice_scope(user))
        )
    ).first()
    if row is None:
        raise NotFound("no such invoice")
    invoice, fault, installation, site, client, written_by_name, voided_by_name = row

    lines = await session.scalars(
        select(InvoiceLine)
        .where(InvoiceLine.invoice_id == invoice.id)
        .order_by(InvoiceLine.position)
    )
    replaced_by = await session.scalar(select(Invoice.id).where(Invoice.replaces_id == invoice.id))

    document = InvoiceDocumentOut.model_validate(invoice)
    document.lines = [InvoiceLineOut.model_validate(line) for line in lines]
    document.written_by_name = written_by_name
    document.voided_by_name = voided_by_name
    document.replaced_by_id = replaced_by
    document.client_name = client.name
    document.site_name = site.name
    document.address = site.address
    document.installation_kind = str(installation.kind)
    document.fault_description = fault.description
    document.report = await report_for(session, fault.id)
    try:
        document.expected_call_out = (await job_service.expected_charges(session, fault)).call_out
    except DomainError:
        document.expected_call_out = None
    return document


async def report_for(session: SessionDep, fault_id: uuid.UUID) -> FaultReportOut | None:
    row = (
        await session.execute(
            select(FaultReport, User.name)
            .join(User, User.id == FaultReport.technician_id)
            .where(FaultReport.fault_id == fault_id)
        )
    ).first()
    if row is None:
        return None
    report, name = row
    out = FaultReportOut.model_validate(report)
    out.technician_name = name
    return out


@router.get("/faults/{fault_id}/invoice", response_model=InvoiceOut)
async def invoice_for_fault(fault: ScopedFault, session: SessionDep) -> InvoiceOut:
    """The fault's live invoice. Voided ones are reached from the replacement."""
    invoice = await session.scalar(
        select(Invoice).where(Invoice.fault_id == fault.id, Invoice.voided_at.is_(None))
    )
    if invoice is None:
        raise NotFound("this fault has not been invoiced yet")
    return InvoiceOut.model_validate(invoice)


@router.get("/faults/{fault_id}/report", response_model=FaultReportOut)
async def report_for_fault(fault: ScopedFault, session: SessionDep) -> FaultReportOut:
    """The technician's resolution report."""
    report = await report_for(session, fault.id)
    if report is None:
        raise NotFound("no report has been filed for this fault yet")
    return report


@router.post(
    "/invoices/{invoice_id}/reissue",
    response_model=InvoiceOut,
    status_code=201,
    dependencies=[Depends(require_role(Role.office))],
)
async def reissue(
    invoice_id: uuid.UUID, body: ReissueIn, user: CurrentUser, session: SessionDep
) -> InvoiceOut:
    """Void an invoice and issue its replacement. Both are kept."""
    new = await job_service.reissue_invoice(
        session,
        invoice_id=invoice_id,
        actor=actor_for(user),
        void_reason=body.void_reason,
        draft=draft_from(body.invoice),
    )
    return InvoiceOut.model_validate(new)


@router.post(
    "/invoices/{invoice_id}/paid",
    response_model=InvoiceOut,
    dependencies=[Depends(require_role(Role.office))],
)
async def mark_paid(invoice_id: uuid.UUID, session: SessionDep) -> InvoiceOut:
    invoice = await session.scalar(
        select(Invoice).where(Invoice.id == invoice_id).with_for_update()
    )
    if invoice is None:
        raise NotFound("no such invoice")
    if invoice.voided_at is not None:
        raise InvalidRequest("a voided invoice cannot be paid; its replacement can")
    if invoice.paid_at is not None:
        raise InvalidRequest("this invoice is already marked paid")
    invoice.paid_at = datetime.now(UTC)
    await session.commit()
    return InvoiceOut.model_validate(invoice)
