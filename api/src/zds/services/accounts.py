"""Client accounts, sites and systems.

Two ways in, one set of rows:

- A client signs up themselves (Phase 13). Their systems are ``source=client``
  and may not have an install date.
- A technician enrols them after an installation (Phase 14). Those systems are
  ``source=zds`` and carry the day they were installed.

Either way a client account is a ``clients`` row plus one ``users`` row with the
``client`` role. Nothing here commits: the caller owns the transaction.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.domain.classification import InstallationKind
from zds.domain.errors import InvalidRequest
from zds.domain.states import Role
from zds.models import Client, Installation, InstallationSource, Site, User

EMAIL_TAKEN = "that email already has a ZDS account"


def normalise_email(email: str) -> str:
    return email.strip().lower()


async def user_by_email(session: AsyncSession, email: str) -> User | None:
    return await session.scalar(select(User).where(User.email == normalise_email(email)))


@dataclass(frozen=True, slots=True)
class NewAccount:
    client: Client
    user: User


async def create_client_account(
    session: AsyncSession,
    *,
    person: str,
    email: str,
    phone: str | None,
    organisation: str | None,
) -> NewAccount:
    """A client and the person who signs in for them.

    The caller has already checked the address is free; the unique index on
    ``users.email`` still refuses a race.
    """
    client = Client(
        name=(organisation or person).strip(),
        contact_name=person.strip(),
        contact_email=normalise_email(email),
        contact_phone=(phone or "").strip() or None,
    )
    session.add(client)
    await session.flush()
    user = User(
        email=normalise_email(email),
        name=person.strip(),
        role=Role.client,
        client_id=client.id,
    )
    session.add(user)
    await session.flush()
    return NewAccount(client=client, user=user)


def _distinct(kinds: Iterable[InstallationKind]) -> list[InstallationKind]:
    seen: list[InstallationKind] = []
    for kind in kinds:
        if kind not in seen:
            seen.append(kind)
    return seen


async def add_systems(
    session: AsyncSession,
    *,
    site: Site,
    kinds: Iterable[InstallationKind],
    source: InstallationSource,
    installed_on: date | None,
    notes: str | None = None,
) -> list[Installation]:
    """Add systems to a site. A kind the site already has is refused."""
    wanted = _distinct(kinds)
    if not wanted:
        raise InvalidRequest("choose at least one system")
    existing = set(
        (
            await session.scalars(select(Installation.kind).where(Installation.site_id == site.id))
        ).all()
    )
    clash = [kind for kind in wanted if kind in existing]
    if clash:
        names = ", ".join(k.value.replace("_", " ") for k in clash)
        raise InvalidRequest(f"this site already has: {names}")
    rows = [
        Installation(
            site_id=site.id, kind=kind, installed_on=installed_on, notes=notes, source=source
        )
        for kind in wanted
    ]
    session.add_all(rows)
    await session.flush()
    return rows


async def add_site(
    session: AsyncSession,
    *,
    client_id: object,
    name: str,
    address: str,
    kinds: Iterable[InstallationKind],
    source: InstallationSource,
    installed_on: date | None,
    notes: str | None = None,
) -> tuple[Site, list[Installation]]:
    site = Site(
        client_id=client_id, name=name.strip(), address=address.strip(), installed_on=installed_on
    )
    session.add(site)
    await session.flush()
    systems = await add_systems(
        session, site=site, kinds=kinds, source=source, installed_on=installed_on, notes=notes
    )
    return site, systems


async def tell_office(
    session: AsyncSession,
    *,
    kind: str,
    client_id: uuid.UUID,
    site: Site,
    kinds: list[InstallationKind],
) -> None:
    """The admin hears about every client who signs up or adds systems themselves."""
    from zds.services import outbox

    client = await session.scalar(select(Client.name).where(Client.id == client_id))
    words = {"cctv": "CCTV", "gate": "gate motor", "intercom": "intercom", "alarm": "alarm"}
    payload = {
        "type": kind,
        "client": client,
        "site": site.name,
        "systems": ", ".join(words.get(str(k), str(k)) for k in kinds),
    }
    await outbox.enqueue_for_office(session, kind=kind, payload=payload)
