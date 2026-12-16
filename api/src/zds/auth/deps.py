"""Authentication and access-scoping dependencies.

**Access is scoped in the query, never in the UI.** :func:`scoped_fault` is the
one place that happens, and every fault-scoped route depends on it. A client's
lookup filters by their own ``client_id``; a technician's by assignment. A miss
raises 404 — not 403, and never someone else's row — so a guessed fault id tells
the caller nothing.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.auth import session as session_cookie
from zds.config import Settings, get_settings
from zds.db import session_dependency
from zds.domain.errors import NotAuthenticated, NotFound, NotPermitted
from zds.domain.states import Role
from zds.models import Fault, User
from zds.services.transitions import Actor

SettingsDep = Annotated[Settings, Depends(get_settings)]
SessionDep = Annotated[AsyncSession, Depends(session_dependency)]


async def current_user(request: Request, session: SessionDep, settings: SettingsDep) -> User:
    """The signed-in user, or 401."""
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise NotAuthenticated("sign in to continue")
    user_id = session_cookie.read(token, settings)
    if user_id is None:
        raise NotAuthenticated("your session has expired")
    user = await session.scalar(select(User).where(User.id == user_id, User.is_active.is_(True)))
    if user is None:
        raise NotAuthenticated("your session has expired")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def require_role(*roles: Role):  # noqa: ANN201 - a FastAPI dependency factory
    """Restrict a route to these roles."""

    async def dependency(user: CurrentUser) -> User:
        if user.role not in roles:
            raise NotPermitted("your account cannot do that")
        return user

    return dependency


def actor_for(user: User) -> Actor:
    return Actor(id=user.id, role=user.role, client_id=user.client_id)


async def scoped_fault(fault_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Fault:
    """Fetch a fault the caller is entitled to, or 404.

    The scope is part of the query. There is no variant of this that fetches
    first and checks afterwards.
    """
    query = select(Fault).where(Fault.id == fault_id)
    if user.role is Role.client:
        query = query.where(Fault.client_id == user.client_id)
    elif user.role is Role.technician:
        query = query.where(Fault.assigned_to == user.id)
    # Office sees every fault, by design.

    fault = await session.scalar(query)
    if fault is None:
        raise NotFound("no such fault")
    return fault


ScopedFault = Annotated[Fault, Depends(scoped_fault)]


def fault_scope_filter(user: User):  # noqa: ANN201 - SQLAlchemy clause list
    """The same scope, for list queries."""
    if user.role is Role.client:
        return [Fault.client_id == user.client_id]
    if user.role is Role.technician:
        return [Fault.assigned_to == user.id]
    return []
