"""The technician's side: starting a job, logging parts, resolving."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select

from zds.auth.deps import CurrentUser, ScopedFault, SessionDep, SettingsDep, actor_for, require_role
from zds.domain.states import Role, State
from zds.models import Fault, Installation, Site
from zds.schemas.billing import InvoiceOut, LogPartIn, PartOut
from zds.schemas.faults import FaultOut, ReasonIn
from zds.services import jobs as job_service
from zds.services.transitions import transition

router = APIRouter(tags=["jobs"])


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
            Fault.state.in_((State.assigned, State.triaged, State.reopened)),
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
    """Begin work. Unreachable unless the client accepted the quote."""
    await transition(
        session,
        fault_id=fault.id,
        to_state=State.triaged,
        actor=actor_for(user),
        reason="technician on site",
    )
    await session.refresh(fault)
    return FaultOut.model_validate(fault)


@router.post(
    "/faults/{fault_id}/parts",
    response_model=PartOut,
    status_code=201,
    dependencies=[Depends(require_role(Role.technician))],
)
async def log_part(
    body: LogPartIn,
    fault: ScopedFault,
    user: CurrentUser,
    session: SessionDep,
) -> PartOut:
    """Record a replaced part.

    **This voids the client's workmanship warranty.** The close-job screen warns
    the technician before they reach this call.
    """
    part = await job_service.log_part(
        session,
        fault=fault,
        actor=actor_for(user),
        description=body.description,
        part_cost=body.part_cost,
    )
    return PartOut.model_validate(part)


@router.get("/faults/{fault_id}/warranty-preview")
async def warranty_preview(
    fault: ScopedFault, session: SessionDep, settings: SettingsDep
) -> dict[str, object]:
    """What closing the job right now would mean for the client's warranty.

    This is what the technician's close-job screen reads to warn them *before*
    they add a part. It decides nothing; the invoice is written at close.
    """
    from datetime import UTC, datetime

    from zds.domain import warranty

    row = (
        await session.execute(
            select(Installation.installed_on, Site.name)
            .join(Site, Site.id == Installation.site_id)
            .where(Installation.id == fault.installation_id)
        )
    ).first()
    if row is None:
        return {"available": False}
    installed_on, site_name = row

    parts = await job_service.parts_for(session, fault.id)
    today = (fault.resolved_on or datetime.now(UTC)).date()

    as_is = warranty.determine(
        installed_on=installed_on,
        resolved_on=today,
        parts_count=len(parts),
        window_days=settings.warranty_window_days,
    )
    with_one_more = warranty.determine(
        installed_on=installed_on,
        resolved_on=today,
        parts_count=len(parts) + 1,
        window_days=settings.warranty_window_days,
    )

    return {
        "available": True,
        "site_name": site_name,
        "installed_on": installed_on.isoformat(),
        "parts_logged": len(parts),
        "call_out_waived": fault.parent_call_out_waived,
        "as_things_stand": {"applied": as_is.applied, "reason": as_is.reason_text},
        "if_you_add_a_part": {
            "applied": with_one_more.applied,
            "reason": with_one_more.reason_text,
        },
        "warning": (
            "Adding a part makes this equipment failure rather than workmanship, so the "
            "client's warranty will not cover it and they will be charged the call-out "
            "and the part."
            if as_is.applied and not with_one_more.applied
            else None
        ),
    }


@router.post(
    "/faults/{fault_id}/resolve",
    response_model=FaultOut,
    dependencies=[Depends(require_role(Role.technician))],
)
async def resolve(
    body: ReasonIn,
    fault: ScopedFault,
    user: CurrentUser,
    session: SessionDep,
) -> FaultOut:
    await job_service.resolve(session, fault=fault, actor=actor_for(user), notes=body.reason)
    await session.refresh(fault)
    return FaultOut.model_validate(fault)


@router.post(
    "/faults/{fault_id}/close",
    response_model=InvoiceOut,
    status_code=201,
    dependencies=[Depends(require_role(Role.office))],
)
async def close(
    fault: ScopedFault,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> InvoiceOut:
    """Close a resolved fault and issue its invoice.

    The warranty is settled here, from the parts the technician logged.
    """
    invoice = await job_service.close_job(
        session, fault=fault, actor=actor_for(user), settings=settings
    )
    return InvoiceOut.model_validate(invoice)
