"""Filing an installation report, which is also how ZDS enrols a client.

One transaction does all of it: the client and their sign-in (if new), the site
(if new), the installed systems, the report, and the notices to the admin and
the client. The invitation email goes after the commit, so a rolled-back report
never invites anyone.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.domain.classification import InstallationKind
from zds.domain.errors import InvalidRequest, NotFound, NotPermitted
from zds.domain.states import Role
from zds.models import (
    Client,
    Installation,
    InstallationReport,
    InstallationSource,
    Site,
    User,
)
from zds.services import accounts, job_cards, outbox


@dataclass(frozen=True, slots=True)
class NewClient:
    person: str
    email: str
    phone: str | None
    organisation: str | None


@dataclass(frozen=True, slots=True)
class NewSite:
    name: str
    address: str


@dataclass(frozen=True, slots=True)
class Filed:
    report: InstallationReport
    client: Client
    site: Site
    systems: list[Installation]


def _kind_words(kinds: list[InstallationKind]) -> str:
    words = {"cctv": "CCTV", "gate": "gate motor", "intercom": "intercom", "alarm": "alarm"}
    return ", ".join(words.get(k.value, k.value) for k in kinds)


async def _install_on_site(
    session: AsyncSession,
    *,
    site: Site,
    kinds: list[InstallationKind],
    installed_on: date,
    report: InstallationReport,
) -> list[Installation]:
    """Add the systems, taking over any the client had listed themselves.

    A client who signed up with "gate motor" and then had ZDS install one has
    one gate motor, not two: their row becomes ZDS's, with the install date.
    One ZDS already installed is refused.
    """
    existing = {
        row.kind: row
        for row in (
            await session.scalars(select(Installation).where(Installation.site_id == site.id))
        ).all()
    }
    taken_over: list[Installation] = []
    fresh: list[InstallationKind] = []
    for kind in dict.fromkeys(kinds):
        row = existing.get(kind)
        if row is None:
            fresh.append(kind)
        elif row.source is InstallationSource.zds:
            raise InvalidRequest(
                f"ZDS has already installed the {_kind_words([kind])} at this site"
            )
        else:
            row.source = InstallationSource.zds
            row.installed_on = installed_on
            row.installation_report_id = report.id
            taken_over.append(row)
    added = []
    if fresh:
        added = await accounts.add_systems(
            session,
            site=site,
            kinds=fresh,
            source=InstallationSource.zds,
            installed_on=installed_on,
        )
        for row in added:
            row.installation_report_id = report.id
    await session.flush()
    return taken_over + added


async def file_report(
    session: AsyncSession,
    *,
    technician: User,
    client_id: uuid.UUID | None,
    new_client: NewClient | None,
    site_id: uuid.UUID | None,
    new_site: NewSite | None,
    systems: list[InstallationKind],
    installed_on: date,
    work_done: str,
    minutes_spent: int,
    timezone: str,
) -> Filed:
    if technician.role is not Role.technician:
        raise NotPermitted("installation reports are filed by the technician")
    if (client_id is None) == (new_client is None):
        raise InvalidRequest("pick an existing client or enrol a new one, not both")
    if (site_id is None) == (new_site is None):
        raise InvalidRequest("pick one of the client's sites or add a new one, not both")
    if new_client is not None and site_id is not None:
        raise InvalidRequest("a new client has no sites yet: add the site")
    if not systems:
        raise InvalidRequest("list at least one system you installed")
    if installed_on > datetime.now(ZoneInfo(timezone)).date():
        raise InvalidRequest("the installation date cannot be in the future")

    invite: User | None = None
    if new_client is not None:
        if await accounts.user_by_email(session, new_client.email) is not None:
            raise InvalidRequest(
                "that email already has a ZDS account: pick the client from the list instead"
            )
        account = await accounts.create_client_account(
            session,
            person=new_client.person,
            email=new_client.email,
            phone=new_client.phone,
            organisation=new_client.organisation,
        )
        client, invite = account.client, account.user
    else:
        found = await session.scalar(select(Client).where(Client.id == client_id))
        if found is None:
            raise NotFound("no such client")
        client = found

    if new_site is not None:
        site = Site(
            client_id=client.id,
            name=new_site.name.strip(),
            address=new_site.address.strip(),
            installed_on=installed_on,
        )
        session.add(site)
        await session.flush()
    else:
        found_site = await session.scalar(
            select(Site).where(Site.id == site_id, Site.client_id == client.id)
        )
        if found_site is None:
            raise NotFound("that site does not belong to this client")
        site = found_site

    report = InstallationReport(
        technician_id=technician.id,
        client_id=client.id,
        site_id=site.id,
        installed_on=installed_on,
        work_done=work_done.strip(),
        minutes_spent=minutes_spent,
        enrolled_client=new_client is not None,
    )
    session.add(report)
    await session.flush()

    installed = await _install_on_site(
        session, site=site, kinds=systems, installed_on=installed_on, report=report
    )

    payload = {
        "kind": "installation.filed",
        "installation_report_id": str(report.id),
        "client_id": str(client.id),
        "client": client.name,
        "site": site.name,
        "technician": technician.name,
        "systems": _kind_words([row.kind for row in installed]),
        "enrolled": new_client is not None,
    }
    await outbox.enqueue_for_office(session, kind="installation.filed", payload=payload)
    await outbox.enqueue_for_client(
        session, client_id=client.id, kind="installation.done", payload=payload
    )
    await outbox.notify(session, [outbox.OFFICE_CHANNEL, outbox.client_channel(client.id)], payload)
    job_cards.enqueue(session, subject_kind="installation", subject_id=report.id)
    if invite is not None:
        await outbox.enqueue(
            session,
            kind=outbox.EMAIL_CLIENT_INVITE,
            payload={"technician": technician.name},
            target_user_id=invite.id,
        )
    return Filed(report=report, client=client, site=site, systems=installed)
