"""Job cards: the admin reads every one; a technician reads their own."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.auth.deps import CurrentUser, SessionDep, SettingsDep, require_role
from zds.domain.states import Role
from zds.models import Client, FeedbackSubject, JobCard, User
from zds.schemas.job_cards import JobCardOut, TechnicianWeekOut, WeekOut

router = APIRouter(
    prefix="/job-cards",
    tags=["job-cards"],
    dependencies=[Depends(require_role(Role.office, Role.technician))],
)


def _scope(query: Any, user: User, technician_id: uuid.UUID | None) -> Any:
    if user.role is Role.technician:
        return query.where(JobCard.technician_id == user.id)
    if technician_id is not None:
        return query.where(JobCard.technician_id == technician_id)
    return query


async def _cards(session: AsyncSession, query: Any) -> list[JobCardOut]:
    rows = await session.execute(
        query.add_columns(User.name, Client.name)
        .join(User, User.id == JobCard.technician_id)
        .join(Client, Client.id == JobCard.client_id)
        .order_by(JobCard.work_date.desc(), JobCard.generated_at.desc())
    )
    out = []
    for card, technician_name, client_name in rows.all():
        item = JobCardOut.model_validate(card)
        item.technician_name, item.client_name = technician_name, client_name
        out.append(item)
    return out


@router.get("", response_model=list[JobCardOut])
async def list_cards(
    user: CurrentUser,
    session: SessionDep,
    technician_id: uuid.UUID | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> list[JobCardOut]:
    query = _scope(select(JobCard), user, technician_id).limit(limit)
    return await _cards(session, query)


@router.get("/week", response_model=WeekOut)
async def week(
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    of: date | None = Query(default=None, description="Any day in the week; default this week."),
    technician_id: uuid.UUID | None = None,
) -> WeekOut:
    """One week, Monday to Sunday: totals per technician, and the cards."""
    day = of or datetime.now(ZoneInfo(settings.timezone)).date()
    monday = day - timedelta(days=day.weekday())
    in_week = (JobCard.work_date >= monday, JobCard.work_date < monday + timedelta(days=7))

    totals = await session.execute(
        _scope(
            select(
                JobCard.technician_id,
                User.name,
                func.count().filter(JobCard.subject_kind == FeedbackSubject.fault),
                func.count().filter(JobCard.subject_kind == FeedbackSubject.installation),
                func.coalesce(func.sum(JobCard.minutes_spent), 0),
            )
            .join(User, User.id == JobCard.technician_id)
            .where(*in_week)
            .group_by(JobCard.technician_id, User.name)
            .order_by(User.name),
            user,
            technician_id,
        )
    )
    return WeekOut(
        week_of=monday,
        technicians=[
            TechnicianWeekOut(
                technician_id=tid, technician_name=name, faults=f, installations=i, minutes=m
            )
            for tid, name, f, i, m in totals.all()
        ],
        cards=await _cards(session, _scope(select(JobCard).where(*in_week), user, technician_id)),
    )


__all__ = ["router"]
