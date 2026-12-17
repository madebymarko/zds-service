"""The state machine, including Invariant 1 asserted against the table itself."""

from itertools import product

import pytest

from zds.domain.states import (
    DISPATCHABLE_FROM,
    LEGAL,
    REQUIRES_ASSIGNMENT,
    ROLE_PERMISSIONS,
    Role,
    State,
    is_legal,
    requires_assignment,
    roles_for,
)

ALL_MOVES = set(product(State, State))
LEGAL_MOVES = {(src, dst) for src, targets in LEGAL.items() for dst in targets}
ILLEGAL_MOVES = ALL_MOVES - LEGAL_MOVES


def test_every_state_has_a_row() -> None:
    assert set(LEGAL) == set(State)


@pytest.mark.parametrize(("src", "dst"), sorted(LEGAL_MOVES))
def test_legal_moves_are_legal(src: State, dst: State) -> None:
    assert is_legal(src, dst)


@pytest.mark.parametrize(("src", "dst"), sorted(ILLEGAL_MOVES))
def test_every_illegal_move_is_rejected(src: State, dst: State) -> None:
    """The illegal set is generated from the full state product, not hand-picked.

    100 moves in, 19 legal, so this asserts the other 81 are refused.
    """
    assert not is_legal(src, dst)
    assert roles_for(src, dst) == frozenset()


def test_invariant_1_dispatch_requires_client_acceptance() -> None:
    """Invariant 1, asserted by inspecting the table.

    ``triaged`` is where a technician starts work. It is reachable only from
    ``accepted``, ``assigned`` and ``reopened`` — each of which sits downstream of
    a quote the client accepted. A future edit that widens this fails here.
    """
    reaches_triaged = {src for src, targets in LEGAL.items() if State.triaged in targets}
    assert reaches_triaged == {State.accepted, State.assigned, State.reopened}
    assert reaches_triaged == set(DISPATCHABLE_FROM)
    assert State.triaged not in LEGAL[State.reported]
    assert State.triaged not in LEGAL[State.quoted]
    assert State.triaged not in LEGAL[State.declined]


def test_a_quote_that_was_never_accepted_cannot_become_a_job() -> None:
    """No path from ``reported`` to ``triaged`` avoids ``accepted``."""
    seen: set[State] = set()
    stack = [(State.reported, frozenset({State.reported}))]
    paths_to_triaged = []
    while stack:
        state, path = stack.pop()
        for nxt in LEGAL[state]:
            if nxt == State.triaged:
                paths_to_triaged.append(path)
                continue
            if nxt not in path:
                stack.append((nxt, path | {nxt}))
        seen.add(state)
    assert paths_to_triaged, "expected at least one route to triaged"
    for path in paths_to_triaged:
        assert State.accepted in path, f"route to triaged skipping acceptance: {sorted(path)}"


def test_invariant_1_only_the_client_finishes_a_report() -> None:
    """``accepted`` has exactly one way in, and only the client may use it.

    Reporting ends with the charge: the server prices the fault, and the
    client agreeing that price is what files the report. If another state
    could reach ``accepted``, or another role could make the move, a report
    could be filed over the client's head.
    """
    ways_in = {src for src, targets in LEGAL.items() if State.accepted in targets}
    assert ways_in == {State.quoted}, f"accepted is reachable from {ways_in}"
    assert roles_for(State.quoted, State.accepted) == frozenset({Role.client})


def test_cancelled_is_terminal() -> None:
    assert LEGAL[State.cancelled] == frozenset()


def test_role_permissions_cover_exactly_the_legal_moves() -> None:
    assert set(ROLE_PERMISSIONS) == LEGAL_MOVES


def test_a_client_may_never_close_their_own_fault() -> None:
    assert Role.client not in roles_for(State.resolved, State.closed)
    assert roles_for(State.resolved, State.closed) == frozenset({Role.office})
    closing_moves = {(src, dst) for (src, dst) in LEGAL_MOVES if dst == State.closed}
    for move in closing_moves:
        assert Role.client not in ROLE_PERMISSIONS[move]


def test_only_a_technician_triages_or_resolves() -> None:
    for (src, dst), roles in ROLE_PERMISSIONS.items():
        if dst in {State.triaged, State.resolved}:
            assert roles == frozenset({Role.technician}), (src, dst, roles)
            assert requires_assignment(src, dst)
    assert REQUIRES_ASSIGNMENT <= LEGAL_MOVES


def test_a_client_may_accept_decline_and_reopen() -> None:
    assert Role.client in roles_for(State.quoted, State.accepted)
    assert Role.client in roles_for(State.quoted, State.declined)
    assert Role.client in roles_for(State.closed, State.reopened)
