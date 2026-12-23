"""The only place a fault changes state.

Nothing else in this codebase may write ``faults.state``. Every transition goes
through :func:`transition` (or, for a new fault, :func:`report_fault`), which
runs these steps in order, inside one transaction, with the fault row locked:

1. Open a transaction.
2. ``SELECT ... FOR UPDATE`` on the fault row. This is not optional: without it
   two concurrent requests can both read ``in_progress`` and both close it.
3. Check the move against ``LEGAL``.
4. Check the actor's role may make this specific move (and, for the technician's
   moves, that the fault is assigned to them).
5. Apply the state change.
6. Insert the ``fault_transitions`` audit row.
7. Insert any ``notification_outbox`` rows **in the same transaction**.
8. ``NOTIFY`` on the channels the event belongs to.
9. Commit.

Revision 2: a fault is assigned in the same transaction that logs it, by the
``system`` actor, so the admin and the technician hear about it together and an
unassignable fault is announced as such rather than left silent.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.domain.errors import IllegalTransition, InvalidRequest, NotFound, NotPermitted
from zds.domain.states import Role, State, is_legal, requires_assignment, roles_for
from zds.models import Client, Fault, FaultTransition, Installation, Site, User
from zds.services import outbox

SideEffect = Callable[[AsyncSession, Fault], Awaitable[None]]
"""Extra writes a caller needs in the same transaction as the state change.

Issuing the invoice when a job closes must either happen with the transition or
not at all, so it runs here.
"""


@dataclass(frozen=True, slots=True)
class Actor:
    """Who is making the transition."""

    id: uuid.UUID | None
    """``None`` only for :data:`SYSTEM`."""
    role: Role
    client_id: uuid.UUID | None = None


SYSTEM = Actor(id=None, role=Role.system)
"""The server acting on its own: assigning a fault as it is logged."""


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
    extra_payload: dict[str, Any] | None = None,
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
        fault = await _lock_and_check(
            session, fault_id=fault_id, to_state=to_state, actor=actor, assign_to=assign_to
        )
        from_state = fault.state

        # Steps 5 to 8.
        await _apply(
            session,
            fault,
            to_state=to_state,
            actor=actor,
            reason=reason,
            assign_to=assign_to,
            side_effect=side_effect,
            extra_payload=extra_payload,
        )

        result = TransitionResult(
            fault_id=fault.id,
            from_state=from_state,
            to_state=to_state,
            assigned_to=fault.assigned_to,
        )
    # Step 9 — committed on leaving the block.
    return result


async def _lock_and_check(
    session: AsyncSession,
    *,
    fault_id: uuid.UUID,
    to_state: State,
    actor: Actor,
    assign_to: uuid.UUID | None = None,
) -> Fault:
    """Steps 2 to 4: lock the fault row and refuse a move that is not allowed."""
    # Step 2 — lock the row. Everything below reads a state nobody else can
    # change until this transaction ends.
    fault = await session.scalar(select(Fault).where(Fault.id == fault_id).with_for_update())
    if fault is None:
        raise NotFound(f"fault {fault_id} does not exist")

    from_state = fault.state

    # Step 3 — is the move legal at all? Retired states and a reopened
    # parent have no way out, so this also refuses to work either.
    if not is_legal(from_state, to_state):
        raise IllegalTransition(f"a fault cannot move from {from_state} to {to_state}")

    # Step 4 — may this actor make it?
    permitted = roles_for(from_state, to_state)
    if actor.role not in permitted:
        raise NotPermitted(f"a {actor.role} may not move a fault from {from_state} to {to_state}")
    if actor.role is Role.client and fault.client_id != actor.client_id:
        # Should be unreachable: the route's scoping dependency has already
        # 404'd. Belt and braces, since this function is the chokepoint.
        raise NotFound(f"fault {fault_id} does not exist")
    if requires_assignment(from_state, to_state) and fault.assigned_to != actor.id:
        raise NotPermitted("a technician may only work faults assigned to them")
    if to_state is State.assigned and assign_to is None:
        raise InvalidRequest("say which technician to assign")
    if to_state is State.assigned:
        if from_state is State.assigned and assign_to == fault.assigned_to:
            raise InvalidRequest("that technician is already assigned")
        is_technician = await session.scalar(
            select(User.id).where(
                User.id == assign_to,
                User.role == Role.technician,
                User.is_active.is_(True),
            )
        )
        if is_technician is None:
            raise InvalidRequest("that is not an active technician")
    return fault


async def _apply(
    session: AsyncSession,
    fault: Fault,
    *,
    to_state: State,
    actor: Actor,
    reason: str | None,
    assign_to: uuid.UUID | None = None,
    side_effect: SideEffect | None = None,
    extra_payload: dict[str, Any] | None = None,
) -> None:
    """Steps 5 to 8, on a fault the caller has locked (or just created) and checked."""
    from_state = fault.state
    previous_technician = fault.assigned_to

    # Step 5 — apply.
    now = datetime.now(UTC)
    fault.state = to_state
    if to_state is State.assigned:
        fault.assigned_to = assign_to
    if to_state is State.in_progress:
        fault.started_at = now
    if to_state is State.closed:
        fault.closed_at = now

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
        **(extra_payload or {}),
    }
    # Names, so a notification can say who without the phone looking anything up.
    payload["client"] = await session.scalar(
        select(Client.name).where(Client.id == fault.client_id)
    )
    if fault.assigned_to is not None:
        payload["technician"] = await session.scalar(
            select(User.name).where(User.id == fault.assigned_to)
        )
    await _enqueue_notifications(session, fault, from_state, to_state, payload, previous_technician)

    # Step 8 — live update. Delivered on commit. A technician who has just been
    # taken off the job is told too, so their list drops it.
    channels = [outbox.OFFICE_CHANNEL, outbox.client_channel(fault.client_id)]
    for technician in {fault.assigned_to, previous_technician} - {None}:
        assert technician is not None
        channels.append(outbox.technician_channel(technician))
    await outbox.notify(session, channels, payload)


async def _enqueue_notifications(
    session: AsyncSession,
    fault: Fault,
    from_state: State,
    to_state: State,
    payload: dict[str, Any],
    previous_technician: uuid.UUID | None,
) -> None:
    """Who needs telling, by transition."""
    client_kinds = {
        State.assigned: "fault.technician_assigned",
        State.in_progress: "fault.started",
        State.closed: "invoice.issued",
        State.cancelled: "fault.cancelled",
    }
    office_kinds = {
        State.in_progress: "job.started",
        State.closed: "job.closed",
        State.reopened: "fault.reopened",
        State.cancelled: "office.fault_cancelled",
    }
    if to_state is State.assigned:
        office_kinds[State.assigned] = (
            "fault.reassigned" if from_state is State.assigned else "fault.assigned"
        )

    # A reassignment is the admin's business; the client heard when it was first assigned.
    reassigned = from_state is State.assigned and to_state is State.assigned
    if (kind := client_kinds.get(to_state)) is not None and not reassigned:
        await outbox.enqueue_for_client(
            session, client_id=fault.client_id, kind=kind, payload=payload
        )
    if (kind := office_kinds.get(to_state)) is not None:
        await outbox.enqueue_for_office(session, kind=kind, payload=payload)

    if to_state is State.assigned and fault.assigned_to is not None:
        await outbox.enqueue(
            session, kind="job.assigned", payload=payload, target_user_id=fault.assigned_to
        )
    taken_off = previous_technician is not None and previous_technician != fault.assigned_to
    if taken_off and to_state in {State.assigned, State.cancelled}:
        assert previous_technician is not None
        await outbox.enqueue(
            session,
            kind="job.unassigned" if to_state is State.assigned else "job.cancelled",
            payload=payload,
            target_user_id=previous_technician,
        )
    elif to_state is State.cancelled and fault.assigned_to is not None:
        await outbox.enqueue(
            session, kind="job.cancelled", payload=payload, target_user_id=fault.assigned_to
        )


async def report_fault(
    session: AsyncSession,
    *,
    installation_id: uuid.UUID,
    actor: Actor,
    description: str,
    charge_notice_text: str,
    classification: str | None = None,
) -> Fault:
    """Log a fault and assign it, in one transaction.

    The caller has checked ``charge_notice_text`` is the notice the server
    shows (Revision 2, rule 1). The fault is created at ``reported``; if an
    active technician has the skill, the system assigns the least-loaded one at
    once. Either way the admin is told now: "assigned to X", or "unassigned".
    """
    await _own_the_transaction(session)
    async with session.begin():
        return await _create_and_assign(
            session,
            installation_id=installation_id,
            actor=actor,
            description=description,
            charge_notice_text=charge_notice_text,
            classification=classification,
        )


ReopenSideEffect = Callable[[AsyncSession, Fault, Fault], Awaitable[None]]
"""Extra writes for a reopen, given the parent and the new child."""


async def reopen_fault(
    session: AsyncSession,
    *,
    parent_id: uuid.UUID,
    actor: Actor,
    description: str,
    charge_notice_text: str,
    side_effect: ReopenSideEffect | None = None,
) -> Fault:
    """The client says a closed fault is not fixed: one transaction, parent locked.

    The child is logged and assigned like any new fault, carries
    ``parent_call_out_waived``, and the parent moves to ``reopened``. Because
    the parent is locked first, two concurrent reopens make one child, not two.
    The caller has checked ``charge_notice_text`` is the return-visit notice.
    """
    await _own_the_transaction(session)
    async with session.begin():
        parent = await _lock_and_check(
            session, fault_id=parent_id, to_state=State.reopened, actor=actor
        )
        child = await _create_and_assign(
            session,
            installation_id=parent.installation_id,
            actor=actor,
            description=description,
            charge_notice_text=charge_notice_text,
            reopened_from=parent.id,
        )
        await _apply(
            session,
            parent,
            to_state=State.reopened,
            actor=actor,
            reason=f"reopened as {child.id}",
        )
        if side_effect is not None:
            await side_effect(session, parent, child)
    return child


async def _create_and_assign(
    session: AsyncSession,
    *,
    installation_id: uuid.UUID,
    actor: Actor,
    description: str,
    charge_notice_text: str,
    classification: str | None = None,
    reopened_from: uuid.UUID | None = None,
) -> Fault:
    """Create a fault at ``reported`` and assign it, inside the caller's transaction.

    A reopened fault carries ``parent_call_out_waived``: no second call-out fee.
    """
    from zds.services import assignment

    row = await session.execute(
        select(Installation.id, Installation.kind, Site.client_id)
        .join(Site, Site.id == Installation.site_id)
        .where(Installation.id == installation_id)
    )
    found = row.first()
    if found is None:
        raise NotFound(f"installation {installation_id} does not exist")
    kind, client_id = found[1], found[2]

    if actor.role is Role.client and client_id != actor.client_id:
        raise NotFound(f"installation {installation_id} does not exist")

    now = datetime.now(UTC)
    fault = Fault(
        installation_id=installation_id,
        client_id=client_id,
        state=State.reported,
        reported_by=actor.id,
        description=description,
        classification=classification,
        reopened_from=reopened_from,
        parent_call_out_waived=reopened_from is not None,
        charge_notice_text=charge_notice_text,
        charge_notice_shown_at=now,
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
            reason="fault logged after the charge notice was shown",
            occurred_at=now,
        )
    )

    technician = await assignment.pick_technician(session, kind)
    if technician is not None:
        await _apply(
            session,
            fault,
            to_state=State.assigned,
            actor=SYSTEM,
            reason="assigned automatically: capable and least loaded",
            assign_to=technician,
        )
    else:
        payload: dict[str, Any] = {
            "type": "fault.reported",
            "fault_id": str(fault.id),
            "to_state": str(State.reported),
            "occurred_at": now.isoformat(),
        }
        await outbox.enqueue_for_office(session, kind="fault.unassigned", payload=payload)
        await outbox.notify(
            session,
            [outbox.OFFICE_CHANNEL, outbox.client_channel(client_id)],
            payload,
        )
    return fault
