"""Reporting, listing and moving faults.

Every route here depends on the scoping dependency, so a client sees only their
own faults and a technician only their assignments. A guessed id is a 404.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.auth.deps import (
    CurrentUser,
    ScopedFault,
    SessionDep,
    SettingsDep,
    actor_for,
    fault_scope_filter,
    require_role,
)
from zds.config import Settings
from zds.domain.errors import DomainError, InvalidRequest, NotFound
from zds.domain.states import Role, State
from zds.models import Client, Fault, FaultTransition, Installation, Quote, Site, User
from zds.schemas.billing import PartOut, QuoteOut
from zds.schemas.common import Ok
from zds.schemas.faults import (
    AssignIn,
    FaultDetailOut,
    FaultOut,
    InstallationOut,
    ReasonIn,
    ReopenIn,
    ReportedFaultOut,
    ReportFaultIn,
    TransitionOut,
)
from zds.services import assignment, jobs, quoting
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


@router.post("", response_model=ReportedFaultOut, status_code=201)
async def report(
    body: ReportFaultIn,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> ReportedFaultOut:
    """Describe a fault, and get the call-out charge back with it.

    Invariant 1: reporting ends with the charge. The fault is created and then
    priced in the same request, so the client's next screen is the fee and the
    warranty condition, and their acceptance is what finishes the report. The
    fee comes from the fee schedule, so this works whether or not the assistant
    is available — the assistant only classifies, it never prices.
    """
    fault = await report_fault(
        session,
        installation_id=body.installation_id,
        actor=actor_for(user),
        description=body.description,
        classification=body.classification,
    )
    return await _with_quote(session, fault, user, settings)


async def _with_quote(
    session: AsyncSession,
    fault: Fault,
    user: User,
    settings: Settings,
) -> ReportedFaultOut:
    """Price a just-created fault and return the two together.

    Pricing runs in its own transaction, so a failure here leaves a reported
    fault with no quote rather than no fault at all. That is the office's manual
    quoting path, which is still supported: the client is told the office will
    come back to them, and nobody can be dispatched either way.
    """
    quote: Quote | None = None
    try:
        quote = await quoting.issue_quote(
            session, fault=fault, actor=actor_for(user), settings=settings
        )
    except DomainError as error:
        # Only configuration can land here: no fee schedule in force today, or
        # an installation with no commissioning date. Say so in the log rather
        # than lose it, and let the client's report stand for manual pricing.
        log.warning("could not price fault %s on report: %s", fault.id, error)
    out = ReportedFaultOut.model_validate(fault)
    out.quote = None if quote is None else QuoteOut.model_validate(quote)
    return out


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
    """Assign a technician. Only reachable once the client has accepted the quote."""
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

    await transition(
        session,
        fault_id=fault.id,
        to_state=State.assigned,
        actor=actor_for(user),
        reason="technician assigned",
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


@router.post("/{fault_id}/reopen", response_model=ReportedFaultOut, status_code=201)
async def reopen(
    body: ReopenIn,
    fault: ScopedFault,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> ReportedFaultOut:
    """Reopen a closed fault. The new fault carries no second call-out fee.

    Reopening is reporting, so it ends the same way: the child fault comes back
    priced — at nothing, bar any part — for the client to agree.
    """
    child = await jobs.reopen(
        session, fault=fault, actor=actor_for(user), description=body.description
    )
    return await _with_quote(session, child, user, settings)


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
