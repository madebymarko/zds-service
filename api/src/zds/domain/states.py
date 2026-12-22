"""The fault state machine, expressed as data.

Revision 2 of the plan (2026-12-22) replaced the quote-and-accept gate with the
owner's workflow: a fault is logged once the client has been shown the charge
notice, assigned to a technician in the same transaction, worked, and closed by
that technician with a report and the invoice they wrote.

    reported    -> assigned, cancelled
    assigned    -> assigned (the admin's override), in_progress, cancelled
    in_progress -> closed, cancelled
    closed      -> reopened
    reopened    -> nothing; the child fault carries the work
    cancelled   -> nothing

``reported`` is a fault nobody could be assigned to: no active technician had
the skill. The admin assigns it by hand.

``quoted``, ``accepted``, ``declined`` and ``resolved`` are **retired**. They
stay in the enum because ``fault_transitions`` rows from before Revision 2 name
them and must still read back, but no state reaches them and none leaves them.
The migration moved every live fault out of them.

Keep the rules here as tables. Scattering them through ``if`` statements is how
a rule quietly stops holding.
"""

from __future__ import annotations

from enum import StrEnum


class State(StrEnum):
    reported = "reported"
    assigned = "assigned"
    in_progress = "in_progress"
    closed = "closed"
    reopened = "reopened"
    cancelled = "cancelled"
    # Retired by Revision 2. Kept only so history reads back.
    quoted = "quoted"
    accepted = "accepted"
    declined = "declined"
    resolved = "resolved"


#: States no fault may be in any more. Unreachable, and with no way out.
RETIRED: frozenset[State] = frozenset(
    {State.quoted, State.accepted, State.declined, State.resolved}
)


class Role(StrEnum):
    client = "client"
    office = "office"
    """The admin. The UI calls this role "Admin"; the stored value predates that."""
    technician = "technician"
    system = "system"
    """The server acting on its own: auto-assignment on logging a fault, and the
    Revision 2 migration. Never a user's role (a check constraint forbids it)."""


#: The only legal moves. Every transition is checked against this table inside
#: ``zds.services.transitions``, with the fault row locked.
LEGAL: dict[State, frozenset[State]] = {
    State.reported: frozenset({State.assigned, State.cancelled}),
    State.assigned: frozenset({State.assigned, State.in_progress, State.cancelled}),
    State.in_progress: frozenset({State.closed, State.cancelled}),
    State.closed: frozenset({State.reopened}),
    State.reopened: frozenset(),
    State.cancelled: frozenset(),
    State.quoted: frozenset(),
    State.accepted: frozenset(),
    State.declined: frozenset(),
    State.resolved: frozenset(),
}

#: States a fault is open in: on someone's list, counted as their load.
OPEN: frozenset[State] = frozenset({State.reported, State.assigned, State.in_progress})

#: Which role may make which move, as ``(from_state, to_state) -> roles``.
#:
#: - The system assigns a fault as it is logged. The admin assigns one the
#:   system could not, and overrides any assignment before work is closed.
#: - The technician starts and closes, and only faults assigned to them.
#: - A client reopens a closed fault of their own ("it is not fixed"). A client
#:   may **never** close a fault.
ROLE_PERMISSIONS: dict[tuple[State, State], frozenset[Role]] = {
    (State.reported, State.assigned): frozenset({Role.system, Role.office}),
    (State.reported, State.cancelled): frozenset({Role.office}),
    (State.assigned, State.assigned): frozenset({Role.office}),
    (State.assigned, State.in_progress): frozenset({Role.technician}),
    (State.assigned, State.cancelled): frozenset({Role.office}),
    (State.in_progress, State.closed): frozenset({Role.technician}),
    (State.in_progress, State.cancelled): frozenset({Role.office}),
    (State.closed, State.reopened): frozenset({Role.client, Role.office}),
}

#: Transitions only the technician assigned to the fault may make.
REQUIRES_ASSIGNMENT: frozenset[tuple[State, State]] = frozenset(
    {
        (State.assigned, State.in_progress),
        (State.in_progress, State.closed),
    }
)


def is_legal(from_state: State, to_state: State) -> bool:
    """Whether the state machine permits this move at all."""
    return to_state in LEGAL[from_state]


def roles_for(from_state: State, to_state: State) -> frozenset[Role]:
    """Which roles may make this move. Empty if the move is illegal."""
    return ROLE_PERMISSIONS.get((from_state, to_state), frozenset())


def requires_assignment(from_state: State, to_state: State) -> bool:
    """Whether this move is restricted to the technician assigned to the fault."""
    return (from_state, to_state) in REQUIRES_ASSIGNMENT
