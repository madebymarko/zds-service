"""Admins: one admin adds, renames or deactivates another.

Nobody can deactivate themselves, so there is always at least one admin left who
can sign in. Nothing here commits: the caller owns the transaction.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.domain.errors import InvalidRequest, NotFound, NotPermitted
from zds.domain.states import Role
from zds.models import User
from zds.services import accounts, outbox


async def list_admins(session: AsyncSession) -> list[User]:
    """Active admins first, then by name."""
    query = select(User).where(User.role == Role.office).order_by(User.is_active.desc(), User.name)
    return list((await session.scalars(query)).all())


async def add_admin(session: AsyncSession, *, name: str, email: str) -> User:
    """Create the account and queue the invitation, in the caller's transaction."""
    if await accounts.user_by_email(session, email) is not None:
        raise InvalidRequest(accounts.EMAIL_TAKEN)
    user = User(email=accounts.normalise_email(email), name=name, role=Role.office)
    session.add(user)
    await session.flush()
    await outbox.enqueue(
        session, kind=outbox.EMAIL_ADMIN_INVITE, payload={}, target_user_id=user.id
    )
    return user


async def update_admin(
    session: AsyncSession,
    admin_id: uuid.UUID,
    *,
    actor_id: uuid.UUID,
    name: str | None,
    is_active: bool | None,
) -> User:
    """Change what was given. Deactivating signs them out at once.

    Every admin's row is locked, in one order, so two admins deactivating each
    other take turns: the second finds itself deactivated and is refused.
    """
    query = (
        select(User)
        .where(User.role == Role.office)
        .order_by(User.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    admins = {user.id: user for user in await session.scalars(query)}
    actor = admins.get(actor_id)
    if actor is None or not actor.is_active:
        raise NotPermitted("your account cannot do that")
    user = admins.get(admin_id)
    if user is None:
        raise NotFound("no such admin")
    if is_active is False and user.id == actor_id:
        raise InvalidRequest("you cannot deactivate yourself: ask another admin")

    if name is not None:
        user.name = name
    if is_active is not None:
        user.is_active = is_active
    await session.flush()
    return user
