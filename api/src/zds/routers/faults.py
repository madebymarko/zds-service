"""Logging, listing and moving faults.

Every route here depends on the scoping dependency, so a client sees only their
own faults and a technician only their assignments. A guessed id is a 404.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.auth.deps import (
    CurrentUser,
    ScopedFault,
    SessionDep,
    actor_for,
    fault_scope_filter,
    require_role,
)
from zds.domain.errors import InvalidRequest, NotFound
from zds.domain.notice import charge_notice
from zds.domain.states import Role, State
from zds.models import Client, Fault, FaultTransition, Installation, Site, User
from zds.schemas.billing import PartOut
from zds.schemas.common import Ok
from zds.schemas.faults import (
    AssignIn,
    ChargeNoticeOut,
    FaultDetailOut,
    FaultOut,
    InstallationOut,
    ReasonIn,
    ReopenIn,
    ReportFaultIn,
    TransitionOut,
)
from zds.services import assignment, charges, jobs
from zds.services.transitions import report_fault, transition

log = logging.getLogger(__name__)

router = APIRouter(prefix="/faults", tags=["faults"])


@router.get("", response_model=list[FaultOut])
async def list_faults(
    user: CurrentUser,
    session: SessionDep,
    state: State | None = Query(default=None),
    limit: int = Query(default=100, le=500),
) -> list[FaultOut]:
    query = select(Fault).where(*fault_scope_filter(user))
    if state is not None:
        query = query.where(Fault.state == state)
    rows = await session.scalars(query.order_by(Fault.created_at.desc()).limit(limit))
    return [FaultOut.model_validate(row) for row in rows]


@router.get("/charge-notice", response_model=ChargeNoticeOut)
async def get_charge_notice(
    user: CurrentUser,
    session: SessionDep,
    repeat_visit: bool = Query(default=False),
) -> ChargeNoticeOut:
    """The notice to show the client before they log a fault (Revision 2, rule 1)."""
    today = datetime.now(UTC).date()
    rate = await charges.standard_rate(session, today)
    return ChargeNoticeOut(
        text=charge_notice(rate, repeat_visit=repeat_visit),
        call_out_fee=None if rate is None else rate.call_out_fee,
        currency=None if rate is None else rate.currency,
    )


async def _check_notice(session: AsyncSession, shown: str, *, repeat_visit: bool) -> None:
    """Refuse a report unless the client saw the notice the server shows today.

    A mismatch is almost always a fee change between the screen loading and the
    tap. Make the client look again rather than record a notice nobody saw.
    """
    expected = await charges.current_notice(
        session, today=datetime.now(UTC).date(), repeat_visit=repeat_visit
    )
    if shown.strip() != expected:
        raise InvalidRequest(
            "the charge notice has changed since it was shown; show the client the "
            "current notice and ask again"
        )


@router.post("", response_model=FaultOut, status_code=201)
async def report(body: ReportFaultIn, user: CurrentUser, session: SessionDep) -> FaultOut:
    """Log a fault, after the client has seen the charge notice.

    In the same transaction the fault is assigned to the least-loaded capable
    technician, and the admin and that technician are notified. If nobody can
    take it, it stays ``reported`` and the admin is told it is unassigned.
    """
    await _check_notice(session, body.charge_notice_text, repeat_visit=False)
    fault = await report_fault(
        session,
        installation_id=body.installation_id,
        actor=actor_for(user),
        description=body.description,
        classification=body.classification,
        charge_notice_text=body.charge_notice_text.strip(),
    )
    await session.refresh(fault)
    return FaultOut.model_validate(fault)


@router.get("/{fault_id}", response_model=FaultDetailOut)
async def get_fault(fault: ScopedFault, session: SessionDep) -> FaultDetailOut:
    row = (
        await session.execute(
            select(Installation, Site, Client)
            .join(Site, Site.id == Installation.site_id)
            .join(Client, Client.id == Site.client_id)
            .where(Installation.id == fault.installation_id)
        )
    ).first()

    transitions = (
        await session.scalars(
            select(FaultTransition)
            .where(FaultTransition.fault_id == fault.id)
            .order_by(FaultTransition.occurred_at)
        )
    ).all()

    assigned_name = None
    if fault.assigned_to is not None:
        assigned_name = await session.scalar(select(User.name).where(User.id == fault.assigned_to))

    detail = FaultDetailOut.model_validate(fault)
    if row is not None:
        installation, site, client = row
        detail.installation = InstallationOut(
            id=installation.id,
            kind=installation.kind,
            installed_on=installation.installed_on,
            site_name=site.name,
            address=site.address,
        )
        detail.client_name = client.name
    detail.transitions = [TransitionOut.model_validate(t) for t in transitions]
    detail.assigned_to_name = assigned_name
    return detail


@router.get("/{fault_id}/parts", response_model=list[PartOut])
async def list_parts(fault: ScopedFault, session: SessionDep) -> list[PartOut]:
    return [PartOut.model_validate(p) for p in await jobs.parts_for(session, fault.id)]


@router.post(
    "/{fault_id}/assign",
    response_model=FaultOut,
    dependencies=[Depends(require_role(Role.office))],
)
async def assign(
    body: AssignIn,
    fault: ScopedFault,
    user: CurrentUser,
    session: SessionDep,
) -> FaultOut:
    """Assign a fault nobody could take, or override an assignment.

    The previous technician, if any, is told they are off the job; the new one
    is told it is theirs.
    """
    technician_id = body.technician_id
    if technician_id is None:
        kind = await session.scalar(
            select(Installation.kind).where(Installation.id == fault.installation_id)
        )
        if kind is None:
            raise NotFound("the fault's installation is missing")
        technician_id = await assignment.pick_technician(session, kind)
        if technician_id is None:
            raise InvalidRequest("no active technician has the skill for this installation")

    overriding = fault.state is State.assigned
    default_reason = "reassigned by the admin" if overriding else "assigned by the admin"
    await transition(
        session,
        fault_id=fault.id,
        to_state=State.assigned,
        actor=actor_for(user),
        reason=body.reason or default_reason,
        assign_to=technician_id,
    )
    await session.refresh(fault)
    return FaultOut.model_validate(fault)


@router.post(
    "/{fault_id}/cancel",
    response_model=FaultOut,
    dependencies=[Depends(require_role(Role.office))],
)
async def cancel(
    body: ReasonIn, fault: ScopedFault, user: CurrentUser, session: SessionDep
) -> FaultOut:
    await transition(
        session,
        fault_id=fault.id,
        to_state=State.cancelled,
        actor=actor_for(user),
        reason=body.reason or "cancelled by the office",
    )
    await session.refresh(fault)
    return FaultOut.model_validate(fault)


@router.post("/{fault_id}/reopen", response_model=FaultOut, status_code=201)
async def reopen(
    body: ReopenIn,
    fault: ScopedFault,
    user: CurrentUser,
    session: SessionDep,
) -> FaultOut:
    """Reopen a closed fault: it was not fixed.

    The new fault is logged like any other, after the return-visit notice, and
    assigned at once. It carries no second call-out fee.
    """
    await _check_notice(session, body.charge_notice_text, repeat_visit=True)
    child = await jobs.reopen(
        session,
        fault=fault,
        actor=actor_for(user),
        description=body.description,
        charge_notice_text=body.charge_notice_text.strip(),
    )
    await session.refresh(child)
    return FaultOut.model_validate(child)


@router.get("/{fault_id}/technicians", dependencies=[Depends(require_role(Role.office))])
async def candidate_technicians(fault: ScopedFault, session: SessionDep) -> list[dict[str, object]]:
    """Who could take this job, least-loaded first."""
    kind = await session.scalar(
        select(Installation.kind).where(Installation.id == fault.installation_id)
    )
    if kind is None:
        raise NotFound("the fault's installation is missing")
    return [
        {"id": str(tech_id), "name": name, "open_jobs": open_jobs}
        for tech_id, name, open_jobs in await assignment.capable_technicians(session, kind)
    ]


@router.get("/installations/mine", response_model=list[InstallationOut])
async def my_installations(user: CurrentUser, session: SessionDep) -> list[InstallationOut]:
    """The installations the signed-in client may report a fault against."""
    query = (
        select(Installation, Site)
        .join(Site, Site.id == Installation.site_id)
        .order_by(Site.name, Installation.kind)
    )
    if user.role is Role.client:
        query = query.where(Site.client_id == user.client_id)
    rows = (await session.execute(query)).all()
    return [
        InstallationOut(
            id=installation.id,
            kind=installation.kind,
            installed_on=installation.installed_on,
            site_name=site.name,
            address=site.address,
        )
        for installation, site in rows
    ]


@router.delete("/{fault_id}/parts/{part_id}", response_model=Ok)
async def remove_part(
    part_id: uuid.UUID,
    fault: ScopedFault,
    user: CurrentUser,
    session: SessionDep,
) -> Ok:
    await jobs.remove_part(session, fault=fault, actor=actor_for(user), part_id=part_id)
    return Ok(message="Part removed.")


__all__ = ["router"]
