"""Feedback: the client's answer after a job, and the admin's list of all of it."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from zds.auth.deps import CurrentUser, ScopedFault, SessionDep, actor_for, require_role
from zds.domain.classification import InstallationKind
from zds.domain.errors import NotFound
from zds.domain.states import Role
from zds.models import Client, Fault, Feedback, User
from zds.routers.faults import check_notice
from zds.schemas.feedback import FaultFeedbackIn, FeedbackListItem, FeedbackListOut, FeedbackOut
from zds.services import feedback as feedback_service

router = APIRouter(tags=["feedback"])


@router.post(
    "/faults/{fault_id}/feedback",
    response_model=FeedbackOut,
    status_code=201,
    dependencies=[Depends(require_role(Role.client))],
)
async def give_feedback(
    body: FaultFeedbackIn, fault: ScopedFault, user: CurrentUser, session: SessionDep
) -> FeedbackOut:
    """Was the fault resolved? "No" reopens it as a return visit and alerts the admin."""
    if not body.resolved:
        assert body.charge_notice_text is not None
        await check_notice(session, body.charge_notice_text, repeat_visit=True)
    row, child = await feedback_service.on_fault(
        session,
        fault=fault,
        actor=actor_for(user),
        resolved=body.resolved,
        rating=body.rating,
        comment=body.comment,
        still_wrong=body.still_wrong,
        charge_notice_text=(body.charge_notice_text or "").strip() or None,
    )
    out = FeedbackOut.model_validate(row)
    out.child_fault_id = child.id if child is not None else None
    return out


@router.get(
    "/faults/{fault_id}/feedback",
    response_model=FeedbackOut,
    dependencies=[Depends(require_role(Role.client, Role.office))],
)
async def feedback_on_fault(fault: ScopedFault, session: SessionDep) -> FeedbackOut:
    row = await feedback_service.for_fault(session, fault.id)
    if row is None:
        raise NotFound("no feedback on this fault yet")
    out = FeedbackOut.model_validate(row)
    if row.resolved is False:
        out.child_fault_id = await session.scalar(
            select(Fault.id).where(Fault.reopened_from == fault.id)
        )
    return out


@router.get(
    "/feedback",
    response_model=FeedbackListOut,
    dependencies=[Depends(require_role(Role.office))],
)
async def list_feedback(
    session: SessionDep,
    technician_id: uuid.UUID | None = Query(default=None),
    system_kind: InstallationKind | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
) -> FeedbackListOut:
    """Every client's feedback, newest first, filterable by technician and system type."""
    filters = []
    if technician_id is not None:
        filters.append(Feedback.technician_id == technician_id)
    if system_kind is not None:
        filters.append(Feedback.system_kind == system_kind)

    query = (
        select(Feedback, Client.name, User.name)
        .join(Client, Client.id == Feedback.client_id)
        .outerjoin(User, User.id == Feedback.technician_id)
        .where(*filters)
        .order_by(Feedback.submitted_at.desc())
        .limit(limit)
    )

    items = []
    for row, client_name, technician_name in (await session.execute(query)).all():
        item = FeedbackListItem.model_validate(
            {
                **FeedbackOut.model_validate(row).model_dump(),
                "client_name": client_name,
                "technician_id": row.technician_id,
                "technician_name": technician_name,
                "system_kind": str(row.system_kind) if row.system_kind else None,
            }
        )
        items.append(item)
    # Over everything that matches, not just the rows listed.
    count, average, not_resolved = (
        await session.execute(
            select(
                func.count(),
                func.avg(Feedback.rating),
                func.count().filter(Feedback.resolved.is_(False)),
            ).where(*filters)
        )
    ).one()
    return FeedbackListOut(
        items=items,
        count=count,
        average_rating=round(float(average), 2) if average is not None else None,
        not_resolved=not_resolved,
    )
