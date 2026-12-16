"""Quoting, and the client's acceptance — the gate in front of dispatch."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select

from zds.auth.deps import CurrentUser, ScopedFault, SessionDep, SettingsDep, actor_for, require_role
from zds.domain.errors import NotFound
from zds.domain.states import Role
from zds.models import Quote
from zds.schemas.billing import QuoteOut
from zds.schemas.faults import ReasonIn
from zds.services import quoting

router = APIRouter(tags=["quotes"])


@router.post(
    "/faults/{fault_id}/quote",
    response_model=QuoteOut,
    status_code=201,
    dependencies=[Depends(require_role(Role.office))],
)
async def issue_quote(
    fault: ScopedFault,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> QuoteOut:
    """Quote the call-out and state the warranty condition.

    The fee schedule version in force today is pinned on the quote, so a later
    fee change cannot rewrite this amount.
    """
    quote = await quoting.issue_quote(
        session, fault=fault, actor=actor_for(user), settings=settings
    )
    return QuoteOut.model_validate(quote)


@router.get("/faults/{fault_id}/quote", response_model=QuoteOut)
async def latest_quote(fault: ScopedFault, session: SessionDep) -> QuoteOut:
    quote = await session.scalar(
        select(Quote).where(Quote.fault_id == fault.id).order_by(Quote.issued_at.desc()).limit(1)
    )
    if quote is None:
        raise NotFound("this fault has not been quoted yet")
    return QuoteOut.model_validate(quote)


@router.post(
    "/faults/{fault_id}/quote/accept",
    response_model=QuoteOut,
    dependencies=[Depends(require_role(Role.client))],
)
async def accept(fault: ScopedFault, user: CurrentUser, session: SessionDep) -> QuoteOut:
    """The client agrees the charge. Only now can a technician be dispatched."""
    await quoting.accept_quote(session, fault=fault, actor=actor_for(user))
    return await latest_quote(fault, session)


@router.post(
    "/faults/{fault_id}/quote/decline",
    response_model=QuoteOut,
    dependencies=[Depends(require_role(Role.client))],
)
async def decline(
    body: ReasonIn, fault: ScopedFault, user: CurrentUser, session: SessionDep
) -> QuoteOut:
    await quoting.decline_quote(session, fault=fault, actor=actor_for(user), reason=body.reason)
    return await latest_quote(fault, session)
