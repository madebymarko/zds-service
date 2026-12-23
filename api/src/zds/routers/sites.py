"""A client's sites and the systems on them.

A client sees and changes only their own sites; a guessed site id is a 404.
The office and technicians read every site (a technician picks one when filing
an installation report).
"""

from __future__ import annotations

import uuid
from collections import defaultdict

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.auth.deps import CurrentUser, SessionDep, require_role
from zds.domain.errors import NotFound
from zds.domain.states import Role
from zds.models import Installation, InstallationSource, Site, User
from zds.schemas.accounts import SiteIn, SiteOut, SystemOut, SystemsIn
from zds.services import accounts

router = APIRouter(prefix="/sites", tags=["sites"])


async def sites_out(session: AsyncSession, sites: list[Site]) -> list[SiteOut]:
    by_site: dict[uuid.UUID, list[SystemOut]] = defaultdict(list)
    if sites:
        rows = await session.scalars(
            select(Installation)
            .where(Installation.site_id.in_([s.id for s in sites]))
            .order_by(Installation.kind)
        )
        for row in rows:
            by_site[row.site_id].append(SystemOut.model_validate(row))
    out = []
    for site in sites:
        item = SiteOut.model_validate(site)
        item.systems = by_site[site.id]
        out.append(item)
    return out


async def scoped_site(site_id: uuid.UUID, user: User, session: AsyncSession) -> Site:
    query = select(Site).where(Site.id == site_id)
    if user.role is Role.client:
        query = query.where(Site.client_id == user.client_id)
    site = await session.scalar(query)
    if site is None:
        raise NotFound("no such site")
    return site


@router.get("", response_model=list[SiteOut])
async def list_sites(
    user: CurrentUser, session: SessionDep, client_id: uuid.UUID | None = None
) -> list[SiteOut]:
    query = select(Site).order_by(Site.name)
    if user.role is Role.client:
        query = query.where(Site.client_id == user.client_id)
    elif client_id is not None:
        query = query.where(Site.client_id == client_id)
    return await sites_out(session, list((await session.scalars(query)).all()))


@router.post(
    "",
    response_model=SiteOut,
    status_code=201,
    dependencies=[Depends(require_role(Role.client))],
)
async def add_site(body: SiteIn, user: CurrentUser, session: SessionDep) -> SiteOut:
    """A client adds another site of theirs, with the systems on it."""
    site, _ = await accounts.add_site(
        session,
        client_id=user.client_id,
        name=body.name,
        address=body.address,
        kinds=body.systems,
        source=InstallationSource.client,
        installed_on=None,
    )
    await accounts.tell_office(
        session,
        kind="client.systems_added",
        client_id=site.client_id,
        site=site,
        kinds=body.systems,
    )
    await session.commit()
    return (await sites_out(session, [site]))[0]


@router.post(
    "/{site_id}/systems",
    response_model=SiteOut,
    status_code=201,
    dependencies=[Depends(require_role(Role.client))],
)
async def add_systems(
    site_id: uuid.UUID, body: SystemsIn, user: CurrentUser, session: SessionDep
) -> SiteOut:
    site = await scoped_site(site_id, user, session)
    await accounts.add_systems(
        session,
        site=site,
        kinds=body.systems,
        source=InstallationSource.client,
        installed_on=None,
    )
    await accounts.tell_office(
        session,
        kind="client.systems_added",
        client_id=site.client_id,
        site=site,
        kinds=body.systems,
    )
    await session.commit()
    return (await sites_out(session, [site]))[0]


__all__ = ["router", "sites_out"]
