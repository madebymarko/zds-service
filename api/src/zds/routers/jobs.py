"""The technician's side: starting a job, and closing it with the report and invoice."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy import select

from zds.auth.deps import CurrentUser, ScopedFault, SessionDep, actor_for, require_role
from zds.domain import invoicing
from zds.domain.states import Role, State
from zds.models import Fault
from zds.schemas.billing import CloseDraftOut, CloseJobIn, InvoiceDraftIn, InvoiceOut
from zds.schemas.faults import FaultOut
from zds.services import jobs as job_service
from zds.services.transitions import transition

router = APIRouter(tags=["jobs"])


def draft_from(body: InvoiceDraftIn) -> job_service.InvoiceDraft:
    return job_service.InvoiceDraft(
        call_out=body.call_out,
        parts=[invoicing.Part(p.description, p.amount) for p in body.parts],
        warranty_applied=body.warranty_applied,
        reason=body.reason,
    )


@router.get("/jobs/mine", response_model=list[FaultOut])
async def my_jobs(
    user: CurrentUser,
    session: SessionDep,
) -> list[FaultOut]:
    """The signed-in technician's open work, oldest first."""
    rows = await session.scalars(
        select(Fault)
        .where(
            Fault.assigned_to == user.id,
            Fault.state.in_((State.assigned, State.in_progress)),
        )
        .order_by(Fault.created_at)
    )
    return [FaultOut.model_validate(row) for row in rows]


@router.post(
    "/faults/{fault_id}/start",
    response_model=FaultOut,
    dependencies=[Depends(require_role(Role.technician))],
)
async def start(fault: ScopedFault, user: CurrentUser, session: SessionDep) -> FaultOut:
    """Begin work. Only the technician the fault is assigned to may."""
    await transition(
        session,
        fault_id=fault.id,
        to_state=State.in_progress,
        actor=actor_for(user),
        reason="technician started work",
    )
    await session.refresh(fault)
    return FaultOut.model_validate(fault)


@router.get(
    "/faults/{fault_id}/close-draft",
    response_model=CloseDraftOut,
    dependencies=[Depends(require_role(Role.technician))],
)
async def close_draft(fault: ScopedFault, session: SessionDep) -> CloseDraftOut:
    """What the close form prefills: the expected call-out, and the time since Start."""
    expected = await job_service.expected_charges(session, fault)
    minutes = None
    if fault.started_at is not None:
        minutes = max(0, int((datetime.now(UTC) - fault.started_at).total_seconds() // 60))
    return CloseDraftOut(
        call_out=expected.call_out,
        standard_rate=expected.standard_rate,
        currency=expected.currency,
        reopened=expected.reopened,
        minutes_since_start=minutes,
    )


@router.post(
    "/faults/{fault_id}/close",
    response_model=InvoiceOut,
    status_code=201,
    dependencies=[Depends(require_role(Role.technician))],
)
async def close(
    body: CloseJobIn,
    fault: ScopedFault,
    user: CurrentUser,
    session: SessionDep,
) -> InvoiceOut:
    """The technician closes the job with their resolution report and invoice.

    The admin and the client are both notified in the same transaction.
    """
    invoice = await job_service.close_job(
        session,
        fault=fault,
        actor=actor_for(user),
        found=body.found,
        resolution=body.resolution,
        minutes_spent=body.minutes_spent,
        draft=draft_from(body.invoice),
    )
    return InvoiceOut.model_validate(invoice)
