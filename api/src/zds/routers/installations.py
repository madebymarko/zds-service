"""Installation reports: filed by the technician, read by the admin and the client.

Scoped in the query like faults: a client sees their own reports, a technician
the ones they filed, the office every one. Anything else is a 404.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from zds.auth.deps import CurrentUser, SessionDep, SettingsDep, require_role
from zds.domain.errors import InvalidRequest, NotFound, NotPermitted
from zds.domain.states import Role
from zds.email import send_invitation
from zds.models import (
    Client,
    Feedback,
    FeedbackSubject,
    Installation,
    InstallationReport,
    Site,
    User,
)
from zds.schemas.accounts import SystemOut
from zds.schemas.feedback import FeedbackOut
from zds.schemas.installations import (
    ClientSummaryOut,
    InstallationFeedbackIn,
    InstallationReportIn,
    InstallationReportOut,
)
from zds.services import installations, outbox
from zds.services.feedback import ALREADY

router = APIRouter(tags=["installations"])


def _scope(query: Any, user: User) -> Any:
    if user.role is Role.client:
        return query.where(InstallationReport.client_id == user.client_id)
    if user.role is Role.technician:
        return query.where(InstallationReport.technician_id == user.id)
    return query


async def _out(
    session: AsyncSession, reports: list[InstallationReport]
) -> list[InstallationReportOut]:
    if not reports:
        return []
    ids = [r.id for r in reports]
    systems: dict[uuid.UUID, list[SystemOut]] = defaultdict(list)
    for row in await session.scalars(
        select(Installation)
        .where(Installation.installation_report_id.in_(ids))
        .order_by(Installation.kind)
    ):
        assert row.installation_report_id is not None
        systems[row.installation_report_id].append(SystemOut.model_validate(row))
    names: dict[uuid.UUID, str] = dict(
        (
            await session.execute(
                select(User.id, User.name).where(User.id.in_({r.technician_id for r in reports}))
            )
        ).all()
    )
    clients: dict[uuid.UUID, str] = dict(
        (
            await session.execute(
                select(Client.id, Client.name).where(Client.id.in_({r.client_id for r in reports}))
            )
        ).all()
    )
    sites = {
        s.id: s
        for s in await session.scalars(
            select(Site).where(Site.id.in_({r.site_id for r in reports}))
        )
    }
    feedback = {
        f.subject_id: f
        for f in await session.scalars(
            select(Feedback).where(
                Feedback.subject_kind == FeedbackSubject.installation,
                Feedback.subject_id.in_(ids),
            )
        )
    }
    out = []
    for report in reports:
        item = InstallationReportOut.model_validate(report)
        item.technician_name = names.get(report.technician_id, "")
        item.client_name = clients.get(report.client_id, "")
        site = sites.get(report.site_id)
        if site is not None:
            item.site_name, item.address = site.name, site.address
        item.systems = systems[report.id]
        given = feedback.get(report.id)
        if given is not None:
            item.rating, item.comment = given.rating, given.comment
        out.append(item)
    return out


async def _scoped(report_id: uuid.UUID, user: User, session: AsyncSession) -> InstallationReport:
    query = _scope(select(InstallationReport).where(InstallationReport.id == report_id), user)
    report: InstallationReport | None = await session.scalar(query)
    if report is None:
        raise NotFound("no such installation report")
    return report


@router.get(
    "/clients",
    response_model=list[ClientSummaryOut],
    dependencies=[Depends(require_role(Role.technician, Role.office))],
)
async def list_clients(session: SessionDep) -> list[ClientSummaryOut]:
    rows = await session.scalars(select(Client).order_by(Client.name))
    return [ClientSummaryOut.model_validate(c) for c in rows]


@router.post(
    "/installation-reports",
    response_model=InstallationReportOut,
    status_code=201,
    dependencies=[Depends(require_role(Role.technician))],
)
async def file_report(
    body: InstallationReportIn, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> InstallationReportOut:
    """The technician files the report; a new client is enrolled and invited."""
    new_client = (
        installations.NewClient(
            person=body.new_client.name,
            email=str(body.new_client.email),
            phone=body.new_client.phone,
            organisation=body.new_client.organisation,
        )
        if body.new_client
        else None
    )
    new_site = (
        installations.NewSite(name=body.new_site.name, address=body.new_site.address)
        if body.new_site
        else None
    )
    try:
        filed = await installations.file_report(
            session,
            technician=user,
            client_id=body.client_id,
            new_client=new_client,
            site_id=body.site_id,
            new_site=new_site,
            systems=body.systems,
            installed_on=body.installed_on,
            work_done=body.work_done,
            minutes_spent=body.minutes_spent,
            timezone=settings.timezone,
        )
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise InvalidRequest(
            "that email already has a ZDS account: pick the client from the list instead"
        ) from exc
    if filed.invite is not None:
        await send_invitation(
            filed.invite.email, name=filed.invite.name, technician=user.name, settings=settings
        )
    return (await _out(session, [filed.report]))[0]


@router.get("/installation-reports", response_model=list[InstallationReportOut])
async def list_reports(user: CurrentUser, session: SessionDep) -> list[InstallationReportOut]:
    query = _scope(select(InstallationReport), user).order_by(InstallationReport.filed_at.desc())
    return await _out(session, list((await session.scalars(query)).all()))


@router.get("/installation-reports/{report_id}", response_model=InstallationReportOut)
async def get_report(
    report_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> InstallationReportOut:
    return (await _out(session, [await _scoped(report_id, user, session)]))[0]


@router.post(
    "/installation-reports/{report_id}/feedback",
    response_model=FeedbackOut,
    status_code=201,
)
async def give_feedback(
    report_id: uuid.UUID, body: InstallationFeedbackIn, user: CurrentUser, session: SessionDep
) -> FeedbackOut:
    """The client rates the installation. Once; the admin is told."""
    report = await _scoped(report_id, user, session)
    if user.role is not Role.client:
        raise NotPermitted("feedback comes from the client")
    kinds = list(
        (
            await session.scalars(
                select(Installation.kind).where(Installation.installation_report_id == report.id)
            )
        ).all()
    )
    row = Feedback(
        client_id=report.client_id,
        subject_kind=FeedbackSubject.installation,
        subject_id=report.id,
        technician_id=report.technician_id,
        system_kind=kinds[0] if len(kinds) == 1 else None,
        resolved=None,
        rating=body.rating,
        comment=(body.comment or "").strip() or None,
        submitted_by=user.id,
    )
    session.add(row)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise InvalidRequest(ALREADY) from exc
    payload = {
        "kind": "feedback.received",
        "feedback_id": str(row.id),
        "installation_report_id": str(report.id),
        "rating": body.rating,
    }
    await outbox.enqueue_for_office(session, kind="feedback.received", payload=payload)
    await outbox.notify(session, [outbox.OFFICE_CHANNEL], payload)
    await session.commit()
    return FeedbackOut.model_validate(row)


__all__ = ["router"]
