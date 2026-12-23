"""The client's answer after a job: was it fixed, a rating, a comment.

"No" reopens the fault in the same transaction the answer is recorded in, so
a client never ends up with a reopened fault and no record of why, or an
answer saying "not fixed" and nothing reopened. Every answer tells the admin.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from zds.domain.errors import InvalidRequest, NotPermitted
from zds.domain.states import Role, State
from zds.models import Client, Fault, Feedback, FeedbackSubject, Installation
from zds.services import outbox
from zds.services.transitions import Actor, reopen_fault

ALREADY = "you have already given feedback on this job"


async def for_fault(session: AsyncSession, fault_id: uuid.UUID) -> Feedback | None:
    return await session.scalar(
        select(Feedback).where(
            Feedback.subject_kind == FeedbackSubject.fault, Feedback.subject_id == fault_id
        )
    )


async def on_fault(
    session: AsyncSession,
    *,
    fault: Fault,
    actor: Actor,
    resolved: bool,
    rating: int,
    comment: str | None,
    still_wrong: str | None = None,
    charge_notice_text: str | None = None,
) -> tuple[Feedback, Fault | None]:
    """Record the client's answer on a closed fault. Returns it, and the child if reopened.

    ``still_wrong`` and ``charge_notice_text`` are needed only for "No": what
    the fault is doing now, and the return-visit notice the client was shown
    (the caller has checked it).
    """
    if actor.role is not Role.client or actor.id is None:
        raise NotPermitted("feedback comes from the client")
    if fault.state is not State.closed:
        raise InvalidRequest("feedback is given once the job is closed")
    if not 1 <= rating <= 5:
        raise InvalidRequest("a rating is from 1 to 5")
    if await for_fault(session, fault.id) is not None:
        raise InvalidRequest(ALREADY)

    kind = await session.scalar(
        select(Installation.kind).where(Installation.id == fault.installation_id)
    )
    row = Feedback(
        client_id=fault.client_id,
        subject_kind=FeedbackSubject.fault,
        subject_id=fault.id,
        technician_id=fault.assigned_to,
        system_kind=kind,
        resolved=resolved,
        rating=rating,
        comment=(comment or "").strip() or None,
        submitted_by=actor.id,
    )
    payload: dict[str, Any] = {
        "type": "feedback.received",
        "fault_id": str(fault.id),
        "rating": rating,
        "resolved": resolved,
        "client": await session.scalar(select(Client.name).where(Client.id == fault.client_id)),
    }

    async def record(session: AsyncSession) -> None:
        session.add(row)
        await session.flush()
        payload["feedback_id"] = str(row.id)
        await outbox.enqueue_for_office(
            session,
            kind="feedback.received" if resolved else "feedback.not_fixed",
            payload=payload,
        )
        await outbox.notify(session, [outbox.OFFICE_CHANNEL], payload)

    try:
        if resolved:
            if session.in_transaction():
                await session.commit()
            async with session.begin():
                # Lock the fault so a concurrent "No" cannot reopen it underneath this "Yes".
                locked = await session.scalar(
                    select(Fault.state).where(Fault.id == fault.id).with_for_update()
                )
                if locked is not State.closed:
                    raise InvalidRequest("feedback is given once the job is closed")
                await record(session)
            return row, None

        if not still_wrong or len(still_wrong.strip()) < 3:
            raise InvalidRequest("say what the fault is doing now")
        if not charge_notice_text:
            raise InvalidRequest("show the client the return-visit notice first")

        async def record_with_child(session: AsyncSession, _parent: Fault, child: Fault) -> None:
            payload["child_fault_id"] = str(child.id)
            await record(session)

        child = await reopen_fault(
            session,
            parent_id=fault.id,
            actor=actor,
            description=still_wrong.strip(),
            charge_notice_text=charge_notice_text,
            side_effect=record_with_child,
        )
        return row, child
    except IntegrityError as exc:
        # Two answers at once: the unique constraint lets one through.
        raise InvalidRequest(ALREADY) from exc
