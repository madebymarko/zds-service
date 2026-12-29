"""The admin's view of technicians: add one, set their skills, deactivate them.

Skills drive assignment (``services/assignment.py``), so a change here decides
who gets the next fault. Nothing here commits: the caller owns the transaction.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.domain.classification import InstallationKind
from zds.domain.errors import InvalidRequest, NotFound
from zds.domain.states import Role
from zds.models import Fault, TechnicianSkill, User
from zds.services import accounts, outbox
from zds.services.assignment import OPEN_STATES

EMAIL_TAKEN = "that email already has a ZDS account"


@dataclass(frozen=True, slots=True)
class Technician:
    id: uuid.UUID
    name: str
    email: str
    is_active: bool
    skills: list[InstallationKind]
    open_jobs: int


async def list_technicians(
    session: AsyncSession, technician_id: uuid.UUID | None = None
) -> list[Technician]:
    """Active technicians first, then by name."""
    query = (
        select(User)
        .where(User.role == Role.technician)
        .order_by(User.is_active.desc(), User.name)
        .execution_options(populate_existing=True)
    )
    if technician_id is not None:
        query = query.where(User.id == technician_id)
    users = list((await session.scalars(query)).all())

    skills: dict[uuid.UUID, set[InstallationKind]] = defaultdict(set)
    for user_id, kind in await session.execute(
        select(TechnicianSkill.user_id, TechnicianSkill.kind)
    ):
        skills[user_id].add(kind)

    jobs = await session.execute(
        select(Fault.assigned_to, func.count())
        .where(Fault.state.in_(OPEN_STATES), Fault.assigned_to.is_not(None))
        .group_by(Fault.assigned_to)
    )
    open_jobs = {row[0]: row[1] for row in jobs}

    return [
        Technician(
            id=user.id,
            name=user.name,
            email=user.email,
            is_active=user.is_active,
            skills=[kind for kind in InstallationKind if kind in skills[user.id]],
            open_jobs=open_jobs.get(user.id, 0),
        )
        for user in users
    ]


async def _set_skills(
    session: AsyncSession, user_id: uuid.UUID, kinds: Iterable[InstallationKind]
) -> None:
    wanted = set(kinds)
    await session.execute(
        delete(TechnicianSkill).where(
            TechnicianSkill.user_id == user_id, TechnicianSkill.kind.not_in(wanted)
        )
    )
    have = set(
        await session.scalars(
            select(TechnicianSkill.kind).where(TechnicianSkill.user_id == user_id)
        )
    )
    session.add_all(TechnicianSkill(user_id=user_id, kind=kind) for kind in wanted - have)
    await session.flush()


async def add_technician(
    session: AsyncSession, *, name: str, email: str, skills: Iterable[InstallationKind]
) -> uuid.UUID:
    """Create the account and queue the invitation, in the caller's transaction.

    The unique index on ``users.email`` still refuses a race, with an
    ``IntegrityError`` the caller turns into the same message.
    """
    if await accounts.user_by_email(session, email) is not None:
        raise InvalidRequest(EMAIL_TAKEN)
    user = User(email=accounts.normalise_email(email), name=name, role=Role.technician)
    session.add(user)
    await session.flush()
    await _set_skills(session, user.id, skills)
    await outbox.enqueue(
        session, kind=outbox.EMAIL_TECHNICIAN_INVITE, payload={}, target_user_id=user.id
    )
    return user.id


async def update_technician(
    session: AsyncSession,
    technician_id: uuid.UUID,
    *,
    name: str | None,
    skills: Iterable[InstallationKind] | None,
    is_active: bool | None,
) -> None:
    """Change what was given.

    Deactivating signs them out at once and stops new work. It is refused while
    they hold open jobs, which would otherwise be stuck with someone who cannot
    sign in. Taking a skill away leaves the jobs they already have.
    """
    user = await session.scalar(
        select(User).where(User.id == technician_id, User.role == Role.technician).with_for_update()
    )
    if user is None:
        raise NotFound("no such technician")

    if is_active is False and user.is_active:
        held = await session.scalar(
            select(func.count())
            .select_from(Fault)
            .where(Fault.assigned_to == user.id, Fault.state.in_(OPEN_STATES))
        )
        if held:
            jobs = "1 open job" if held == 1 else f"{held} open jobs"
            raise InvalidRequest(f"{user.name} has {jobs}: reassign or finish them first")

    if name is not None:
        user.name = name
    if is_active is not None:
        user.is_active = is_active
    await session.flush()
    if skills is not None:
        await _set_skills(session, user.id, skills)
