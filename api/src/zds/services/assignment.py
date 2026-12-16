"""Choosing a technician.

By capability first — a technician is only given work they have the skill for —
then by current load, so the person with the fewest open jobs gets the next one.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.domain.classification import InstallationKind
from zds.domain.states import Role, State
from zds.models import Fault, TechnicianSkill, User

OPEN_STATES = (State.assigned, State.triaged, State.reopened)


async def capable_technicians(
    session: AsyncSession, kind: InstallationKind
) -> list[tuple[uuid.UUID, str, int]]:
    """Active technicians with the skill, as ``(id, name, open_job_count)``.

    Ordered by open jobs ascending, then name, so the choice is deterministic.
    """
    open_jobs = (
        select(Fault.assigned_to, func.count().label("open_jobs"))
        .where(Fault.state.in_(OPEN_STATES), Fault.assigned_to.is_not(None))
        .group_by(Fault.assigned_to)
        .subquery()
    )
    rows = await session.execute(
        select(User.id, User.name, func.coalesce(open_jobs.c.open_jobs, 0))
        .join(TechnicianSkill, TechnicianSkill.user_id == User.id)
        .outerjoin(open_jobs, open_jobs.c.assigned_to == User.id)
        .where(
            User.role == Role.technician,
            User.is_active.is_(True),
            TechnicianSkill.kind == kind,
        )
        .order_by(func.coalesce(open_jobs.c.open_jobs, 0), User.name)
    )
    return [(row[0], row[1], row[2]) for row in rows.all()]


async def pick_technician(session: AsyncSession, kind: InstallationKind) -> uuid.UUID | None:
    """The least-loaded technician capable of this kind of work, if any."""
    candidates = await capable_technicians(session, kind)
    return candidates[0][0] if candidates else None
