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

**Job cards** ride the same table as ``job_card`` rows with no target user. A
second loop in this process claims those one at a time and writes the card
(Claude, or the template), so a slow model call never holds up a push.

**Emails** (invitations) are ``email.*`` rows, sent by a third loop for the same
reason: a slow mail server holds up nothing else.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
import signal
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from pywebpush import WebPushException, webpush
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from zds import email as mailer
from zds.auth import unsubscribe
from zds.chat.job_card import summarise
from zds.config import Settings, get_settings
from zds.db import dispose_engine, get_sessionmaker
from zds.services import job_cards, outbox

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s worker  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("zds.worker")

BATCH_SIZE = 20
IDLE_SLEEP_SECONDS = 2.0
MAX_ATTEMPTS = outbox.MAX_ATTEMPTS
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
    "feedback.received": (
        "Client confirmed the fix",
        "{client} says it is fixed and rated the job {rating} out of 5.",
    ),
    "feedback.not_fixed": (
        "Client says not fixed",
        "{client} says the fault is not fixed and rated the job {rating} out of 5.",
    ),
    "office.fault_cancelled": ("Fault cancelled", "A fault for {client} was cancelled."),
    "client.signed_up": (
        "New client",
        "{client} signed up and listed their {systems} at {site}.",
    ),
    "client.systems_added": (
        "Client added systems",
        "{client} added their {systems} at {site}.",
    ),
    "job_card.ready": ("Job card", "{technician}'s job card for {client} is ready."),
    "installation.filed": (
        "Installation filed",
        "{technician} installed the {systems} for {client}.",
    ),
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
    "installation.done": (
        "How did the installation go?",
        "{technician} has finished installing your {systems}. Tell us how it went.",
    ),
}


def url_for(payload: dict[str, Any]) -> str:
    """Where tapping the notification opens."""
    if payload.get("fault_id"):
        return f"/faults/{payload['fault_id']}"
    if payload.get("installation_report_id"):
        return f"/installations/{payload['installation_report_id']}"
    if payload.get("job_card_id"):
        return "/job-cards"
    return "/"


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
                  AND kind <> 'job_card'
                  AND kind NOT LIKE 'email.%'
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


async def claim_job_card(session: AsyncSession) -> Claimed | None:
    """Take one due ``job_card`` row, skipping any another worker holds."""
    row = (
        await session.execute(
            text(
                """
                SELECT id, payload, attempts
                FROM notification_outbox
                WHERE delivered_at IS NULL
                  AND available_at <= now()
                  AND attempts < :max_attempts
                  AND kind = 'job_card'
                ORDER BY available_at
                LIMIT 1
                FOR UPDATE SKIP LOCKED
                """
            ),
            {"max_attempts": MAX_ATTEMPTS},
        )
    ).first()
    if row is None:
        return None
    return Claimed(
        id=str(row[0]),
        kind="job_card",
        payload=row[1] if isinstance(row[1], dict) else json.loads(row[1]),
        target_user_id="",
        attempts=row[2],
    )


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
        return {"technician": "A technician", "client": "A client"}.get(key, "")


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
            "url": url_for(message.payload),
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
        # Urgency: high, so Android delivers it straight away even when the phone
        # is idle (Doze) rather than batching it. Every ZDS push is something a
        # person should act on.
        headers={"Topic": message_id[:32], "Urgency": "high"},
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
    sent = 0
    transient: list[str] = []
    permanent: list[str] = []

    for target in targets:
        try:
            await asyncio.to_thread(send_one, target, body, message.id, settings)
            sent += 1
        except WebPushException as exc:
            status = getattr(exc.response, "status_code", None)
            if status in (404, 410):
                log.info("subscription %s is gone (%s); retiring it", target.id, status)
                await retire_endpoint(session, target.id)
                continue
            reason = getattr(exc.response, "text", "") or ""
            line = f"{target.endpoint[:40]}…: {status or exc} {reason[:80]}".rstrip()
            # 429 and 5xx may pass; any other 4xx (a bad VAPID token, say) will
            # fail the same way every time, so retrying only repeats the alert.
            if status is None or status == 429 or status >= 500:
                transient.append(line)
            else:
                permanent.append(line)
                log.warning("push refused for subscription %s: %s", target.id, line)
        except Exception as exc:
            transient.append(f"{target.endpoint[:40]}…: {exc}")

    # Retry only when nothing got through and trying again could help. Once any
    # device has it, a retry would resend to that device too: a repeat alert.
    if transient and not sent:
        await schedule_retry(session, message, "; ".join(transient + permanent))
    else:
        failed = transient + permanent
        await mark_delivered(session, message.id, note="; ".join(failed) if failed else None)


def placeholder_subject(subject: str | None) -> bool:
    """A VAPID contact on a reserved domain, which Apple's push service refuses."""
    host = (subject or "").removeprefix("mailto:").removeprefix("https://").split("/")[0]
    host = host.rsplit("@", 1)[-1].split(":")[0].lower()
    reserved = (".example", ".test", ".invalid", ".localhost", ".local")
    return (
        not host
        or host in {"localhost", "example.com"}
        or host.endswith(reserved)
        or ("." not in host)
    )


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


async def write_job_card_once(settings: Settings, summariser: Any = summarise) -> int:
    """Write at most one job card. Returns 1 if a row was handled, else 0.

    The model call happens with the row locked, so a second worker skips it.
    A failure that is not the model's (the model's own failures fall back to
    the template inside ``summarise``) is retried with backoff.
    """
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session, session.begin():
        message = await claim_job_card(session)
        if message is None:
            return 0
        try:
            async with session.begin_nested():
                card = await job_cards.write(
                    session,
                    subject_kind=message.payload["subject_kind"],
                    subject_id=uuid.UUID(message.payload["subject_id"]),
                    settings=settings,
                    summarise=summariser,
                )
        except Exception as exc:
            log.exception("job card %s failed", message.id)
            await schedule_retry(session, message, f"job card: {exc}")
            return 1
        await mark_delivered(
            session, message.id, note=None if card else "already written, or the subject is gone"
        )
        if card is not None:
            log.info("job card %s written by the %s", card.id, card.generator)
    return 1


async def claim_email(session: AsyncSession) -> tuple[Claimed, str, str, bool] | None:
    """Take one due ``email.*`` row: the address, the name, and whether they left the list."""
    row = (
        await session.execute(
            text(
                """
                SELECT o.id, o.kind, o.payload, o.target_user_id, o.attempts, u.email, u.name,
                       c.unsubscribed_at IS NOT NULL
                FROM notification_outbox o
                JOIN users u ON u.id = o.target_user_id
                LEFT JOIN clients c ON c.id = u.client_id
                WHERE o.delivered_at IS NULL
                  AND o.available_at <= now()
                  AND o.attempts < :max_attempts
                  AND o.kind LIKE 'email.%'
                ORDER BY o.available_at
                LIMIT 1
                FOR UPDATE OF o SKIP LOCKED
                """
            ),
            {"max_attempts": MAX_ATTEMPTS},
        )
    ).first()
    if row is None:
        return None
    message = Claimed(
        id=str(row[0]),
        kind=row[1],
        payload=row[2] if isinstance(row[2], dict) else json.loads(row[2]),
        target_user_id=str(row[3]),
        attempts=row[4],
    )
    return message, row[5], row[6], row[7]


def compose_email(message: Claimed, address: str, name: str, settings: Settings) -> mailer.Mail:
    if message.kind == outbox.EMAIL_CLIENT_INVITE:
        technician = message.payload.get("technician") or "ZDS"
        return mailer.client_invitation(
            address, name=name, technician=technician, settings=settings
        )
    if message.kind == outbox.EMAIL_TECHNICIAN_INVITE:
        return mailer.technician_invitation(address, name=name, settings=settings)
    if message.kind == outbox.EMAIL_ADMIN_INVITE:
        return mailer.admin_invitation(address, name=name, settings=settings)
    if message.kind == outbox.EMAIL_CLIENT_MESSAGE:
        payload = message.payload
        return mailer.client_message(
            address,
            subject=payload["subject"],
            body=payload["body"],
            unsubscribe_token=(
                unsubscribe.issue(payload["client_id"], settings) if payload["to_all"] else None
            ),
            settings=settings,
        )
    raise ValueError(f"no email is written for {message.kind}")


async def send_email_once(settings: Settings, sender: Any = mailer.send) -> int:
    """Send at most one email. Returns 1 if a row was handled, else 0."""
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session, session.begin():
        claimed = await claim_email(session)
        if claimed is None:
            return 0
        message, address, name, unsubscribed = claimed
        if unsubscribed and message.payload.get("to_all"):
            await mark_delivered(session, message.id, note=outbox.UNSUBSCRIBED)
            return 1
        try:
            await sender(compose_email(message, address, name, settings), settings)
        except Exception as exc:
            if mailer.is_permanent(exc):
                log.warning("email %s to %s was refused: %s", message.id, address, exc)
                await mark_delivered(session, message.id, note=f"refused: {exc}"[:2000])
            else:
                await schedule_retry(session, message, f"email: {exc}")
            return 1
        await mark_delivered(session, message.id)
    return 1


async def _loop(name: str, once: Any, stopping: asyncio.Event) -> None:
    while not stopping.is_set():
        try:
            handled = await once()
        except Exception:
            log.exception("the %s pass failed; backing off", name)
            handled = 0
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stopping.wait(), timeout=5)
            continue
        if handled:
            log.info("%s: handled %s", name, handled)
        else:
            # Sleep, but wake immediately on a stop signal.
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stopping.wait(), timeout=IDLE_SLEEP_SECONDS)


async def run() -> None:
    settings = get_settings()

    log.info("outbox worker starting")
    log.info("  database  %s", settings.database_url.split("@")[-1])
    if not settings.push_enabled:
        log.warning(
            "  VAPID keys are not set, so pushes cannot be delivered. The loop still runs "
            "and rows stay queued; generate keys with `npx web-push generate-vapid-keys`."
        )

    if settings.push_enabled and placeholder_subject(settings.vapid_subject):
        log.warning(
            "  VAPID_SUBJECT is %s. Apple rejects a placeholder domain with 403 "
            "BadJwtToken, so iPhones get nothing. Set it to your real site "
            "(https://...) or a real mailto: address.",
            settings.vapid_subject,
        )

    stopping = asyncio.Event()

    def stop(*_: object) -> None:
        log.info("stop requested; finishing the current batch")
        stopping.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop)

    if not settings.anthropic_api_key:
        log.info("  ANTHROPIC_API_KEY is not set, so job cards use the template")

    try:
        await asyncio.gather(
            _loop("push", lambda: drain_once(settings), stopping),
            _loop("job cards", lambda: write_job_card_once(settings), stopping),
            _loop("email", lambda: send_email_once(settings), stopping),
        )
    finally:
        await dispose_engine()
        log.info("outbox worker stopped")


def main() -> int:
    asyncio.run(run())
    return 0


if __name__ == "__main__":
    sys.exit(main())
