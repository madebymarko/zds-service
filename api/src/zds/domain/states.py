"""The fault state machine, expressed as data.

Invariant 1 — a fault is not reported until the client has agreed the call-out
charge — is this module's reason to exist, and it is two facts in this table.

First, reporting itself ends with the charge: the server quotes the fault in the
same request that creates it, so a report walks ``reported`` -> ``quoted`` ->
``accepted`` and the client's acceptance is the last step of reporting, not a
later errand. A fault left at ``quoted`` is an unfinished report.

Second, dispatch stays structurally impossible before that acceptance.
``triaged`` is the first state in which a technician is working the job, and it
appears as a target of only three states: ``accepted``, ``assigned`` and
``reopened``. A quote that was never accepted cannot become a job, and no amount
of UI can route around it.

Keep the rules here as tables. Scattering them through ``if`` statements is how
an invariant quietly stops holding.
"""

from __future__ import annotations

from enum import StrEnum


class State(StrEnum):
    reported = "reported"
    quoted = "quoted"
    accepted = "accepted"
    declined = "declined"
    assigned = "assigned"
    triaged = "triaged"
    resolved = "resolved"
    closed = "closed"
    reopened = "reopened"
    cancelled = "cancelled"


class Role(StrEnum):
    client = "client"
    office = "office"
    technician = "technician"


#: The only legal moves. Every transition is checked against this table inside
#: ``zds.services.transitions``, with the fault row locked.
LEGAL: dict[State, frozenset[State]] = {
    State.reported: frozenset({State.quoted, State.cancelled}),
    State.quoted: frozenset({State.accepted, State.declined, State.cancelled}),
    State.accepted: frozenset({State.assigned, State.triaged, State.cancelled}),
    State.declined: frozenset({State.quoted, State.cancelled}),
    State.assigned: frozenset({State.triaged, State.cancelled}),
    State.triaged: frozenset({State.resolved, State.cancelled}),
    State.resolved: frozenset({State.closed}),
    State.closed: frozenset({State.reopened}),
    State.reopened: frozenset({State.triaged, State.assigned, State.cancelled}),
    State.cancelled: frozenset(),
}

#: States from which a technician may begin work. Named so that the invariant is
#: greppable and testable rather than implied by the table above.
DISPATCHABLE_FROM: frozenset[State] = frozenset({State.accepted, State.assigned, State.reopened})

#: Which role may make which move, as ``(from_state, to_state) -> roles``.
#:
#: - A client reports: ``reported``->``quoted`` is the server pricing the report
#:   on the client's behalf, and ``quoted``->``accepted`` is the client agreeing
#:   it, which is what finishes the report. A client may also decline, and may
#:   reopen a closed fault. A client may **never** close their own fault.
#: - The office quotes, assigns, cancels and closes.
#: - A technician triages and resolves, and only faults assigned to them — the
#:   assignment check is enforced in the service, which has the row to hand.
ROLE_PERMISSIONS: dict[tuple[State, State], frozenset[Role]] = {
    (State.reported, State.quoted): frozenset({Role.client, Role.office}),
    (State.reported, State.cancelled): frozenset({Role.client, Role.office}),
    (State.quoted, State.accepted): frozenset({Role.client}),
    (State.quoted, State.declined): frozenset({Role.client}),
    (State.quoted, State.cancelled): frozenset({Role.office}),
    (State.accepted, State.assigned): frozenset({Role.office}),
    (State.accepted, State.triaged): frozenset({Role.technician}),
    (State.accepted, State.cancelled): frozenset({Role.office}),
    (State.declined, State.quoted): frozenset({Role.office}),
    (State.declined, State.cancelled): frozenset({Role.office}),
    (State.assigned, State.triaged): frozenset({Role.technician}),
    (State.assigned, State.cancelled): frozenset({Role.office}),
    (State.triaged, State.resolved): frozenset({Role.technician}),
    (State.triaged, State.cancelled): frozenset({Role.office}),
    (State.resolved, State.closed): frozenset({Role.office}),
    (State.closed, State.reopened): frozenset({Role.client, Role.office}),
    (State.reopened, State.triaged): frozenset({Role.technician}),
    (State.reopened, State.assigned): frozenset({Role.office}),
    (State.reopened, State.cancelled): frozenset({Role.office}),
}

#: Transitions only a technician assigned to the fault may make.
REQUIRES_ASSIGNMENT: frozenset[tuple[State, State]] = frozenset(
    {
        (State.accepted, State.triaged),
        (State.assigned, State.triaged),
        (State.reopened, State.triaged),
        (State.triaged, State.resolved),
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
