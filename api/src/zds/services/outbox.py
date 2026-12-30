"""The notification outbox, and live-update channels.

Two layers, two different problems:

- **Outbox rows** are durable background notifications (Web Push). A request
  handler writes them in the *same transaction* as the state change; a separate
  worker drains them. Push is never sent from a request handler — the delivery
  would die with the process and the notification would be lost.
- **``NOTIFY``** is the live in-app update. It is best-effort by design: a
  browser that is not connected simply misses it, which is what the outbox is
  for.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from zds.models import NotificationOutbox, User


def client_channel(client_id: uuid.UUID) -> str:
    return f"zds:client:{client_id}"


def technician_channel(user_id: uuid.UUID) -> str:
    return f"zds:tech:{user_id}"


OFFICE_CHANNEL = "zds:office"

#: Outbox kinds the worker sends as email, to ``target_user_id``. Every kind that
#: starts ``email.`` is skipped by the push loop.
EMAIL_CLIENT_INVITE = "email.client_invite"
EMAIL_TECHNICIAN_INVITE = "email.technician_invite"
EMAIL_ADMIN_INVITE = "email.admin_invite"
EMAIL_CLIENT_MESSAGE = "email.client_message"

#: The note on a mailing-list email skipped because the client had left the list.
UNSUBSCRIBED = "unsubscribed"

#: After this many failures the worker gives up on a row.
MAX_ATTEMPTS = 8


async def enqueue(
    session: AsyncSession,
    *,
    kind: str,
    payload: dict[str, Any],
    target_user_id: uuid.UUID,
    available_at: datetime | None = None,
) -> NotificationOutbox:
    """Add one row to the outbox. Call inside the caller's transaction."""
    row = NotificationOutbox(
        kind=kind,
        payload=payload,
        target_user_id=target_user_id,
    )
    if available_at is not None:
        row.available_at = available_at
    session.add(row)
    return row


async def enqueue_for_client(
    session: AsyncSession, *, client_id: uuid.UUID, kind: str, payload: dict[str, Any]
) -> int:
    """Queue a notification for every active user of a client."""
    user_ids = (
        await session.scalars(
            select(User.id).where(
                User.client_id == client_id,
                User.is_active.is_(True),
            )
        )
    ).all()
    for user_id in user_ids:
        await enqueue(session, kind=kind, payload=payload, target_user_id=user_id)
    return len(user_ids)


async def enqueue_for_office(session: AsyncSession, *, kind: str, payload: dict[str, Any]) -> int:
    from zds.domain.states import Role

    user_ids = (
        await session.scalars(
            select(User.id).where(User.role == Role.office, User.is_active.is_(True))
        )
    ).all()
    for user_id in user_ids:
        await enqueue(session, kind=kind, payload=payload, target_user_id=user_id)
    return len(user_ids)


async def notify(session: AsyncSession, channels: list[str], payload: dict[str, Any]) -> None:
    """``pg_notify`` on each channel, inside the caller's transaction.

    ``pg_notify`` takes the channel as text, so channel names may contain the
    colons and UUIDs above without quoting. Notifications are only delivered on
    commit, which is what makes this safe to call before the transaction ends.
    """
    body = json.dumps(payload, default=str)
    for channel in channels:
        await session.execute(
            text("SELECT pg_notify(:channel, :payload)"),
            {"channel": channel, "payload": body},
        )
