"""The only place a fault changes state.

Nothing else in this codebase may write ``faults.state``. Every transition goes
through :func:`transition`, which runs these steps in order, inside one
transaction, with the fault row locked:

1. Open a transaction.
2. ``SELECT ... FOR UPDATE`` on the fault row. This is not optional — without it
   two concurrent requests can both read ``accepted`` and both write ``triaged``.
3. Check the move against ``LEGAL``.
4. Check the actor's role may make this specific move (and, for the technician's
   moves, that the fault is assigned to them).
5. Apply the state change.
6. Insert the ``fault_transitions`` audit row.
7. Insert any ``notification_outbox`` rows **in the same transaction**.
8. ``NOTIFY`` on the channels the event belongs to.
9. Commit.

Invariant 1 lives in step 3: ``triaged`` is reachable only from ``accepted``,
``assigned`` and ``reopened``, so a quote the client never accepted cannot
become a job. Checked server-side, never in the client. Reporting now ends with
that acceptance — see :mod:`zds.domain.states` — so a fault short of
``accepted`` is an unfinished report rather than work waiting to be scheduled.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.domain.errors import IllegalTransition, NotFound, NotPermitted
from zds.domain.states import Role, State, is_legal, requires_assignment, roles_for
from zds.models import Fault, FaultTransition, Installation, Site
from zds.services import outbox

SideEffect = Callable[[AsyncSession, Fault], Awaitable[None]]
"""Extra writes a caller needs in the same transaction as the state change.

Issuing the invoice when a job closes, stamping a quote as accepted: these must
either both happen with the transition or neither, so they run here.
"""


@dataclass(frozen=True, slots=True)
class Actor:
    """Who is making the transition."""

    id: uuid.UUID
    role: Role
    client_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class TransitionResult:
    fault_id: uuid.UUID
    from_state: State
    to_state: State
    assigned_to: uuid.UUID | None


async def _own_the_transaction(session: AsyncSession) -> None:
    """Close the implicit read transaction the request's dependencies opened.

    SQLAlchemy autobegins on the first read, so by the time a route calls in
    here, ``current_user`` and ``scoped_fault`` have already started a
    transaction. This function owns its transaction — that is the whole point of
    it — so that one has to be closed first.

    It is closed with a commit rather than a rollback. A rollback would expire
    every object the session holds, including the fault the route is about to
    return, and the next attribute read would then try to load it outside the
    async greenlet. A commit on a read-only transaction writes nothing and,
    with ``expire_on_commit=False``, leaves those objects usable.

    Pending writes are refused rather than committed: callers pass their extra
    writes in as ``side_effect``, which is what keeps them atomic with the state
    change.
    """
    if not session.in_transaction():
        return
    if session.new or session.dirty or session.deleted:
        raise RuntimeError(
            "a transition was called with unsaved changes on the session; "
            "pass them as side_effect so they are atomic with the state change"
        )
    await session.commit()


async def transition(
    session: AsyncSession,
    *,
    fault_id: uuid.UUID,
    to_state: State,
    actor: Actor,
    reason: str | None = None,
    assign_to: uuid.UUID | None = None,
    side_effect: SideEffect | None = None,
) -> TransitionResult:
    """Move a fault to ``to_state``, or raise.

    Raises:
        NotFound: No such fault.
        IllegalTransition: The state machine forbids the move.
        NotPermitted: The actor's role may not make it, or a technician tried to
            work a fault that is not assigned to them.
    """
    await _own_the_transaction(session)

    async with session.begin():
        # Step 2 — lock the row. Everything below reads a state nobody else can
        # change until this transaction ends.
        fault = await session.scalar(select(Fault).where(Fault.id == fault_id).with_for_update())
        if fault is None:
            raise NotFound(f"fault {fault_id} does not exist")

        from_state = fault.state

        # Step 3 — is the move legal at all?
        if not is_legal(from_state, to_state):
            raise IllegalTransition(f"a fault cannot move from {from_state} to {to_state}")

        # Step 3b — a fault that was reopened as a *new* fault is finished.
        #
        # Reopening creates a child (``reopened_from``) that carries the work
        # and the waived call-out; the parent moves to ``reopened`` only to
        # record that it happened. The state table still allows
        # ``reopened -> assigned/triaged``, so without this the parent could be
        # worked a second time and would collide on its own invoice.
        if from_state is State.reopened:
            child_id = await session.scalar(
                select(Fault.id).where(Fault.reopened_from == fault.id).limit(1)
            )
            if child_id is not None:
                raise IllegalTransition(
                    f"fault {fault.id} was reopened as fault {child_id}; work that one"
                )

        # Step 4 — may this actor make it?
        permitted = roles_for(from_state, to_state)
        if actor.role not in permitted:
            raise NotPermitted(
                f"a {actor.role} may not move a fault from {from_state} to {to_state}"
            )
        if actor.role is Role.client and fault.client_id != actor.client_id:
            # Should be unreachable: the route's scoping dependency has already
            # 404'd. Belt and braces, since this function is the chokepoint.
            raise NotFound(f"fault {fault_id} does not exist")
        if requires_assignment(from_state, to_state) and fault.assigned_to != actor.id:
            raise NotPermitted("a technician may only work faults assigned to them")

        # Step 5 — apply.
        now = datetime.now(UTC)
        fault.state = to_state
        if assign_to is not None:
            fault.assigned_to = assign_to
        if to_state is State.resolved:
            fault.resolved_on = now
        if to_state is State.closed:
            fault.closed_at = now
        if to_state is State.reopened:
            # A reopened fault goes back out for work; who takes it is decided
            # again, so clear the previous assignment.
            fault.assigned_to = assign_to

        if side_effect is not None:
            await side_effect(session, fault)

        # Step 6 — the audit row. Every transition writes one. No exceptions.
        session.add(
            FaultTransition(
                fault_id=fault.id,
                from_state=from_state,
                to_state=to_state,
                actor_id=actor.id,
                actor_role=actor.role,
                reason=reason,
                occurred_at=now,
            )
        )

        # Step 7 — outbox rows, in this same transaction.
        payload: dict[str, Any] = {
            "type": "fault.transitioned",
            "fault_id": str(fault.id),
            "from_state": str(from_state),
            "to_state": str(to_state),
            "occurred_at": now.isoformat(),
        }
        await _enqueue_notifications(session, fault, from_state, to_state, payload)

        # Step 8 — live update. Delivered on commit.
        channels = [outbox.OFFICE_CHANNEL, outbox.client_channel(fault.client_id)]
        if fault.assigned_to is not None:
            channels.append(outbox.technician_channel(fault.assigned_to))
        await outbox.notify(session, channels, payload)

        result = TransitionResult(
            fault_id=fault.id,
            from_state=from_state,
            to_state=to_state,
            assigned_to=fault.assigned_to,
        )
    # Step 9 — committed on leaving the block.
    return result


async def _enqueue_notifications(
    session: AsyncSession,
    fault: Fault,
    from_state: State,
    to_state: State,
    payload: dict[str, Any],
) -> None:
    """Who needs telling, by transition."""
    client_kinds = {
        State.quoted: "quote.issued",
        State.assigned: "job.assigned",
        State.resolved: "fault.resolved",
        State.closed: "invoice.issued",
    }
    office_kinds = {
        # Not State.reported: nothing transitions *to* it, and reporting itself
        # deliberately sends the office nothing until the client has accepted.
        State.accepted: "quote.accepted",
        State.declined: "quote.declined",
        State.triaged: "job.started",
        State.resolved: "job.resolved",
        State.reopened: "fault.reopened",
    }

    if (kind := client_kinds.get(to_state)) is not None:
        await outbox.enqueue_for_client(
            session, client_id=fault.client_id, kind=kind, payload=payload
        )
    if (kind := office_kinds.get(to_state)) is not None:
        await outbox.enqueue_for_office(session, kind=kind, payload=payload)
    if to_state is State.assigned and fault.assigned_to is not None:
        await outbox.enqueue(
            session,
            kind="job.assigned",
            payload=payload,
            target_user_id=fault.assigned_to,
        )


async def report_fault(
    session: AsyncSession,
    *,
    installation_id: uuid.UUID,
    actor: Actor,
    description: str,
    classification: str | None = None,
    reopened_from: uuid.UUID | None = None,
) -> Fault:
    """Create a fault in ``reported``, with its opening audit row.

    A reopened fault carries ``parent_call_out_waived``: no second call-out fee.
    """
    await _own_the_transaction(session)

    async with session.begin():
        row = await session.execute(
            select(Installation.id, Site.client_id)
            .join(Site, Site.id == Installation.site_id)
            .where(Installation.id == installation_id)
        )
        found = row.first()
        if found is None:
            raise NotFound(f"installation {installation_id} does not exist")
        client_id = found[1]

        if actor.role is Role.client and client_id != actor.client_id:
            raise NotFound(f"installation {installation_id} does not exist")

        fault = Fault(
            installation_id=installation_id,
            client_id=client_id,
            state=State.reported,
            reported_by=actor.id,
            description=description,
            classification=classification,
            reopened_from=reopened_from,
            parent_call_out_waived=reopened_from is not None,
        )
        session.add(fault)
        await session.flush()

        session.add(
            FaultTransition(
                fault_id=fault.id,
                from_state=None,
                to_state=State.reported,
                actor_id=actor.id,
                actor_role=actor.role,
                reason="fault reported",
            )
        )
        payload: dict[str, Any] = {
            "type": "fault.reported",
            "fault_id": str(fault.id),
            "to_state": str(State.reported),
        }
        # No office notification here. Creating the row is the *start* of
        # reporting; the client has not yet seen the charge, let alone agreed
        # it, and an abandoned report must not page anyone. The office is told
        # when the client accepts ("quote.accepted"), which is when there is a
        # job to schedule. The NOTIFY below is only a live board refresh.
        await outbox.notify(
            session,
            [outbox.OFFICE_CHANNEL, outbox.client_channel(client_id)],
            payload,
        )
    return fault
