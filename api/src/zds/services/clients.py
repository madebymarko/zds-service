"""The admin's view of clients: find one, correct their details, email one or all.

Each recipient gets their own email, through the outbox, so nobody sees anyone
else's address. Mail to the whole list is spread out: the mail account is the
one that sends sign-in codes, and a burst could get it blocked for everyone.

Nothing here commits: the caller owns the transaction.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from zds.domain.errors import InvalidRequest, NotFound
from zds.domain.states import Role
from zds.models import Client, ClientMessage, Fault, Site, User
from zds.services import accounts, outbox
from zds.services.assignment import OPEN_STATES


@dataclass(frozen=True, slots=True)
class ClientRow:
    id: uuid.UUID
    name: str
    contact_name: str | None
    email: str | None
    phone: str | None
    on_mailing_list: bool
    sites: int
    open_faults: int
    created_at: datetime


@dataclass(frozen=True, slots=True)
class MessageRow:
    id: uuid.UUID
    subject: str
    body: str
    to_all: bool
    sent_by: str
    created_at: datetime
    sent: int
    waiting: int
    failed: int


async def _people(
    session: AsyncSession, client_id: uuid.UUID | None = None
) -> dict[uuid.UUID, User]:
    """The person who signs in for each client: the first, if there are several."""
    query = (
        select(User)
        .where(User.role == Role.client, User.is_active.is_(True), User.client_id.is_not(None))
        .order_by(User.created_at, User.id)
    )
    if client_id is not None:
        query = query.where(User.client_id == client_id)
    people: dict[uuid.UUID, User] = {}
    for user in await session.scalars(query):
        assert user.client_id is not None
        people.setdefault(user.client_id, user)
    return people


async def list_clients(
    session: AsyncSession, client_id: uuid.UUID | None = None
) -> list[ClientRow]:
    query = select(Client).order_by(func.lower(Client.name), Client.id)
    if client_id is not None:
        query = query.where(Client.id == client_id)
    clients = list((await session.scalars(query)).all())
    people = await _people(session, client_id)
    site_rows = await session.execute(select(Site.client_id, func.count()).group_by(Site.client_id))
    sites = {row[0]: row[1] for row in site_rows}
    fault_rows = await session.execute(
        select(Fault.client_id, func.count())
        .where(Fault.state.in_(OPEN_STATES))
        .group_by(Fault.client_id)
    )
    faults = {row[0]: row[1] for row in fault_rows}
    return [
        ClientRow(
            id=client.id,
            name=client.name,
            contact_name=client.contact_name,
            email=people[client.id].email if client.id in people else client.contact_email,
            phone=client.contact_phone,
            on_mailing_list=client.unsubscribed_at is None,
            sites=sites.get(client.id, 0),
            open_faults=faults.get(client.id, 0),
            created_at=client.created_at,
        )
        for client in clients
    ]


async def get_client(session: AsyncSession, client_id: uuid.UUID) -> ClientRow:
    rows = await list_clients(session, client_id)
    if not rows:
        raise NotFound("no such client")
    return rows[0]


async def update_client(
    session: AsyncSession, client_id: uuid.UUID, changes: dict[str, Any]
) -> None:
    """Apply only the fields in ``changes``.

    The email is also how they sign in, so the two change together. Whoever is
    signed in stays signed in.
    """
    client = await session.scalar(select(Client).where(Client.id == client_id).with_for_update())
    if client is None:
        raise NotFound("no such client")
    person = (await _people(session, client_id)).get(client_id)

    if changes.get("name") is not None:
        client.name = changes["name"]
    if changes.get("contact_name") is not None:
        client.contact_name = changes["contact_name"]
        if person is not None:
            person.name = changes["contact_name"]
    if changes.get("email") is not None:
        email = accounts.normalise_email(str(changes["email"]))
        owner = await accounts.user_by_email(session, email)
        if owner is not None and (person is None or owner.id != person.id):
            raise InvalidRequest(accounts.EMAIL_TAKEN)
        client.contact_email = email
        if person is not None:
            person.email = email
    if "phone" in changes:
        client.contact_phone = changes["phone"] or None
    if changes.get("on_mailing_list") is True:
        client.unsubscribed_at = None
    elif changes.get("on_mailing_list") is False and client.unsubscribed_at is None:
        client.unsubscribed_at = datetime.now(UTC)
    await session.flush()


async def update_site(
    session: AsyncSession, site_id: uuid.UUID, *, name: str | None, address: str | None
) -> Site:
    site = await session.scalar(select(Site).where(Site.id == site_id).with_for_update())
    if site is None:
        raise NotFound("no such site")
    if name is not None:
        site.name = name
    if address is not None:
        site.address = address
    await session.flush()
    return site


async def unsubscribe(session: AsyncSession, client_id: uuid.UUID) -> None:
    client = await session.get(Client, client_id)
    if client is not None and client.unsubscribed_at is None:
        client.unsubscribed_at = datetime.now(UTC)
        await session.flush()


async def _next_slot(session: AsyncSession, interval: timedelta) -> datetime:
    """After anything already queued for the list, so two mailings do not overlap."""
    last = await session.scalar(
        text(
            "SELECT max(available_at) FROM notification_outbox "
            "WHERE kind = :kind AND delivered_at IS NULL AND attempts = 0 "
            "AND (payload->>'to_all')::boolean"
        ),
        {"kind": outbox.EMAIL_CLIENT_MESSAGE},
    )
    now = datetime.now(UTC)
    return max(now, last + interval) if last is not None else now


async def send_message(
    session: AsyncSession,
    *,
    message_id: uuid.UUID,
    client_id: uuid.UUID | None,
    subject: str,
    body: str,
    sent_by: uuid.UUID,
    interval_seconds: int,
) -> None:
    """Queue an email to one client, or to everyone on the list if none is named.

    The same ``message_id`` again does nothing: a phone that lost its signal and
    tried again must not email everybody twice.
    """
    # One mailing at a time, so neither the id check nor the spacing can race.
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('zds.client_message'))"))
    if await session.get(ClientMessage, message_id) is not None:
        return

    to_all = client_id is None
    people = await _people(session, client_id)
    if client_id is not None:
        await get_client(session, client_id)
        if not people:
            raise InvalidRequest("this client has no account to email")
    else:
        listed = set(
            await session.scalars(select(Client.id).where(Client.unsubscribed_at.is_(None)))
        )
        people = {key: user for key, user in people.items() if key in listed}
        if not people:
            raise InvalidRequest("there is nobody on the mailing list")

    session.add(
        ClientMessage(
            id=message_id, client_id=client_id, subject=subject, body=body, sent_by=sent_by
        )
    )
    interval = timedelta(seconds=interval_seconds)
    at = await _next_slot(session, interval) if to_all else None
    for key, user in people.items():
        await outbox.enqueue(
            session,
            kind=outbox.EMAIL_CLIENT_MESSAGE,
            payload={
                "message_id": str(message_id),
                "client_id": str(key),
                "to_all": to_all,
                "subject": subject,
                "body": body,
            },
            target_user_id=user.id,
            available_at=at,
        )
        if at is not None:
            at += interval
    await session.flush()


async def list_messages(
    session: AsyncSession, client_id: uuid.UUID | None = None, limit: int = 50
) -> list[MessageRow]:
    """Mailings to everyone, or the emails written to one client. Newest first."""
    query = (
        select(ClientMessage, User.name)
        .join(User, User.id == ClientMessage.sent_by)
        .where(
            ClientMessage.client_id.is_(None)
            if client_id is None
            else ClientMessage.client_id == client_id
        )
        .order_by(ClientMessage.created_at.desc())
        .limit(limit)
    )
    rows: Sequence[Any] = (await session.execute(query)).all()
    counts = {
        row.message_id: row
        for row in await session.execute(
            text(
                """
                SELECT payload->>'message_id' AS message_id,
                  count(*) FILTER (
                    WHERE delivered_at IS NOT NULL AND last_error IS NULL) AS sent,
                  count(*) FILTER (
                    WHERE delivered_at IS NULL AND attempts < :max) AS waiting,
                  count(*) FILTER (
                    WHERE (delivered_at IS NULL AND attempts >= :max)
                       OR (delivered_at IS NOT NULL AND last_error <> :skipped)) AS failed
                FROM notification_outbox
                WHERE kind = :kind AND payload->>'message_id' = ANY(:ids)
                GROUP BY 1
                """
            ),
            {
                "kind": outbox.EMAIL_CLIENT_MESSAGE,
                "max": outbox.MAX_ATTEMPTS,
                "skipped": outbox.UNSUBSCRIBED,
                "ids": [str(message.id) for message, _ in rows],
            },
        )
    }
    out = []
    for message, sender in rows:
        count = counts.get(str(message.id))
        out.append(
            MessageRow(
                id=message.id,
                subject=message.subject,
                body=message.body,
                to_all=message.client_id is None,
                sent_by=sender,
                created_at=message.created_at,
                sent=count.sent if count else 0,
                waiting=count.waiting if count else 0,
                failed=count.failed if count else 0,
            )
        )
    return out
