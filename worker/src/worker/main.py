"""The outbox drain loop.

There is no broker. ``notification_outbox`` is the queue: request handlers write
rows to it in the same transaction as the state change, and this process — a
separate process, so it does not die with a request — delivers them.

Claiming uses ``SELECT ... FOR UPDATE SKIP LOCKED``, so any number of workers can
run at once without two of them taking the same row.

**On duplicates.** Delivery is at-least-once: a worker killed after the push has
left but before the row is marked delivered will send it again on restart. Every
push therefore carries a ``Topic`` header and a notification ``tag``, both the
outbox row's id, so the push service collapses the repeat and the service worker
replaces the notification rather than stacking a second one. The client sees it
once.

A ``410 Gone`` from the push service means the subscription is dead: the
endpoint is marked ``failed_at`` and never tried again.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
import signal
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from pywebpush import WebPushException, webpush
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from zds.config import Settings, get_settings
from zds.db import dispose_engine, get_sessionmaker

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s worker  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("zds.worker")

BATCH_SIZE = 20
IDLE_SLEEP_SECONDS = 2.0
MAX_ATTEMPTS = 8
BACKOFF_CAP_SECONDS = 3600

#: Human-readable text per outbox kind. The payload carries the ids; this is
#: what the person actually reads on their phone.
TITLES: dict[str, tuple[str, str]] = {
    # The admin.
    "fault.assigned": ("New fault, assigned", "A client logged a fault. Assigned to {technician}."),
    "fault.unassigned": (
        "New fault, unassigned",
        "A client logged a fault and no technician with the skill is free. Assign it.",
    ),
    "fault.reassigned": ("Fault reassigned", "Now assigned to {technician}."),
    "job.started": ("Work started", "{technician} has started a job."),
    "job.closed": ("Fault resolved", "{technician} resolved a fault. Invoice {total}."),
    "fault.reopened": ("Fault reopened", "A client says a closed fault is not fixed."),
    "feedback.received": ("New feedback", "A client rated a job {rating} out of 5."),
    # The technician.
    "job.assigned": ("New job", "A fault has been assigned to you."),
    "job.unassigned": ("Job reassigned", "The admin has given one of your jobs to someone else."),
    "job.cancelled": ("Job cancelled", "One of your jobs has been cancelled."),
    "invoice.voided": (
        "Invoice reissued",
        "The admin voided an invoice you wrote and issued a replacement for {total}.",
    ),
    # The client.
    "fault.technician_assigned": (
        "Technician assigned",
        "{technician} will attend to your fault.",
    ),
    "fault.started": ("Technician at work", "{technician} has started on your fault."),
    "invoice.issued": (
        "Was it fixed?",
        "Your fault is resolved and the invoice is ready ({total}). Tell us if it is fixed.",
    ),
    "invoice.reissued": (
        "Your invoice was corrected",
        "ZDS replaced an invoice of yours. The new total is {total}.",
    ),
    "fault.cancelled": ("Fault cancelled", "ZDS has cancelled one of your fault reports."),
}


@dataclass(frozen=True, slots=True)
class Claimed:
    id: str
    kind: str
    payload: dict[str, Any]
    target_user_id: str
    attempts: int


@dataclass(frozen=True, slots=True)
class Endpoint:
    id: str
    endpoint: str
    p256dh: str
    auth: str


def backoff_seconds(attempts: int) -> float:
    """Exponential, capped, with jitter so retries do not synchronise."""
    base = min(2**attempts, BACKOFF_CAP_SECONDS)
    return base * (0.75 + random.random() * 0.5)


async def claim(session: AsyncSession, limit: int = BATCH_SIZE) -> list[Claimed]:
    """Take up to ``limit`` due rows, skipping any another worker holds."""
    rows = (
        await session.execute(
            text(
                """
                SELECT id, kind, payload, target_user_id, attempts
                FROM notification_outbox
                WHERE delivered_at IS NULL
                  AND available_at <= now()
                  AND attempts < :max_attempts
                ORDER BY available_at
                LIMIT :limit
                FOR UPDATE SKIP LOCKED
                """
            ),
            {"limit": limit, "max_attempts": MAX_ATTEMPTS},
        )
    ).all()

    claimed = [
        Claimed(
            id=str(row[0]),
            kind=row[1],
            payload=row[2] if isinstance(row[2], dict) else json.loads(row[2]),
            target_user_id=str(row[3]),
            attempts=row[4],
        )
        for row in rows
    ]
    if claimed:
        await session.execute(
            text(
                "UPDATE notification_outbox SET locked_at = now() "
                "WHERE id = ANY(CAST(:ids AS uuid[]))"
            ),
            {"ids": [c.id for c in claimed]},
        )
    return claimed


async def endpoints_for(session: AsyncSession, user_id: str) -> list[Endpoint]:
    rows = (
        await session.execute(
            text(
                "SELECT id, endpoint, p256dh, auth FROM push_subscriptions "
                "WHERE user_id = CAST(:user_id AS uuid) AND failed_at IS NULL"
            ),
            {"user_id": user_id},
        )
    ).all()
    return [Endpoint(id=str(r[0]), endpoint=r[1], p256dh=r[2], auth=r[3]) for r in rows]


class _Fields(dict[str, object]):
    """Payload fields for the text above, with a plain word for anything missing."""

    def __missing__(self, key: str) -> str:
        return "A technician" if key == "technician" else ""


def notification_body(message: Claimed) -> str:
    title, body = TITLES.get(message.kind, ("ZDS", "There is an update on your fault."))
    body = body.format_map(_Fields({k: v for k, v in message.payload.items() if v is not None}))
    return json.dumps(
        {
            "title": title,
            "body": body,
            # The outbox id, so a duplicate replaces rather than stacks.
            "tag": message.id,
            "kind": message.kind,
            "fault_id": message.payload.get("fault_id"),
            "url": f"/faults/{message.payload.get('fault_id', '')}",
        }
    )


def send_one(endpoint: Endpoint, body: str, message_id: str, settings: Settings) -> None:
    """Deliver one push. Blocking — call it in a thread.

    Raises:
        WebPushException: Including 410 Gone for a dead subscription.
    """
    webpush(
        subscription_info={
            "endpoint": endpoint.endpoint,
            "keys": {"p256dh": endpoint.p256dh, "auth": endpoint.auth},
        },
        data=body,
        vapid_private_key=settings.vapid_private_key,
        vapid_claims={"sub": settings.vapid_subject},
        headers={"Topic": message_id[:32]},
        ttl=86400,
    )


async def deliver(session: AsyncSession, message: Claimed, settings: Settings) -> None:
    """Deliver one outbox row, then mark it delivered or schedule a retry."""
    targets = await endpoints_for(session, message.target_user_id)

    if not targets:
        # Nowhere to send it. That is not a failure — the person simply has no
        # device registered — so the row is done rather than retried forever.
        await mark_delivered(session, message.id, note="no registered device")
        return

    body = notification_body(message)
    errors: list[str] = []

    for target in targets:
        try:
            await asyncio.to_thread(send_one, target, body, message.id, settings)
        except WebPushException as exc:
            status = getattr(exc.response, "status_code", None)
            if status in (404, 410):
                log.info("subscription %s is gone (%s); retiring it", target.id, status)
                await retire_endpoint(session, target.id)
                continue
            errors.append(f"{target.endpoint[:40]}…: {status or exc}")
        except Exception as exc:
            errors.append(f"{target.endpoint[:40]}…: {exc}")

    if errors:
        await schedule_retry(session, message, "; ".join(errors))
    else:
        await mark_delivered(session, message.id)


async def mark_delivered(session: AsyncSession, message_id: str, note: str | None = None) -> None:
    await session.execute(
        text(
            "UPDATE notification_outbox "
            "SET delivered_at = now(), locked_at = NULL, last_error = :note "
            "WHERE id = CAST(:id AS uuid)"
        ),
        {"id": message_id, "note": note},
    )


async def retire_endpoint(session: AsyncSession, subscription_id: str) -> None:
    await session.execute(
        text("UPDATE push_subscriptions SET failed_at = now() WHERE id = CAST(:id AS uuid)"),
        {"id": subscription_id},
    )


async def schedule_retry(session: AsyncSession, message: Claimed, error: str) -> None:
    delay = backoff_seconds(message.attempts + 1)
    next_attempt = datetime.now(UTC) + timedelta(seconds=delay)
    await session.execute(
        text(
            "UPDATE notification_outbox "
            "SET attempts = attempts + 1, available_at = :next_at, "
            "    locked_at = NULL, last_error = :error "
            "WHERE id = CAST(:id AS uuid)"
        ),
        {"id": message.id, "next_at": next_attempt, "error": error[:2000]},
    )
    log.warning(
        "delivery of %s failed (attempt %s), retrying in %.0fs: %s",
        message.id,
        message.attempts + 1,
        delay,
        error,
    )


async def drain_once(settings: Settings) -> int:
    """One pass. Returns how many rows were handled."""
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session, session.begin():
        messages = await claim(session)
        for message in messages:
            await deliver(session, message, settings)
    return len(messages)


async def run() -> None:
    settings = get_settings()

    log.info("outbox worker starting")
    log.info("  database  %s", settings.database_url.split("@")[-1])
    if not settings.push_enabled:
        log.warning(
            "  VAPID keys are not set, so pushes cannot be delivered. The loop still runs "
            "and rows stay queued; generate keys with `npx web-push generate-vapid-keys`."
        )

    stopping = asyncio.Event()

    def stop(*_: object) -> None:
        log.info("stop requested; finishing the current batch")
        stopping.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop)

    try:
        while not stopping.is_set():
            try:
                handled = await drain_once(settings)
            except Exception:
                log.exception("the drain pass failed; backing off")
                handled = 0
                await asyncio.sleep(5)
                continue

            if handled:
                log.info("delivered %s notification(s)", handled)
            else:
                # Sleep, but wake immediately on a stop signal.
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stopping.wait(), timeout=IDLE_SLEEP_SECONDS)
    finally:
        await dispose_engine()
        log.info("outbox worker stopped")


def main() -> int:
    asyncio.run(run())
    return 0


if __name__ == "__main__":
    sys.exit(main())
