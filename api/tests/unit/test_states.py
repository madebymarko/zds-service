"""The state machine, with Revision 2's rules asserted against the tables themselves."""

from itertools import product

import pytest

from zds.domain.states import (
    LEGAL,
    REQUIRES_ASSIGNMENT,
    RETIRED,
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
    """The illegal set is generated from the full state product, not hand-picked."""
    assert not is_legal(src, dst)
    assert roles_for(src, dst) == frozenset()


def test_the_retired_states_are_unreachable_and_inert() -> None:
    """Pre-Revision-2 history names these; no fault may enter or leave them."""
    for state in RETIRED:
        assert LEGAL[state] == frozenset(), state
        assert not any(state in targets for targets in LEGAL.values()), state


def test_terminal_states() -> None:
    assert LEGAL[State.cancelled] == frozenset()
    # The parent of a reopen is finished; its child carries the work.
    assert LEGAL[State.reopened] == frozenset()


def test_role_permissions_cover_exactly_the_legal_moves() -> None:
    assert set(ROLE_PERMISSIONS) == LEGAL_MOVES


def test_only_the_assigned_technician_works_a_fault() -> None:
    """Starting and closing are the technician's, and only on their own faults."""
    for dst in (State.in_progress, State.closed):
        moves = {(s, d) for (s, d) in LEGAL_MOVES if d == dst}
        assert moves, dst
        for move in moves:
            assert ROLE_PERMISSIONS[move] == frozenset({Role.technician}), move
            assert requires_assignment(*move)
    assert REQUIRES_ASSIGNMENT <= LEGAL_MOVES


def test_work_starts_only_once_someone_is_assigned() -> None:
    reaches_in_progress = {src for src, targets in LEGAL.items() if State.in_progress in targets}
    assert reaches_in_progress == {State.assigned}


def test_a_client_may_never_close_or_cancel() -> None:
    for (_src, dst), roles in ROLE_PERMISSIONS.items():
        if dst in {State.closed, State.cancelled, State.assigned, State.in_progress}:
            assert Role.client not in roles, (dst, roles)


def test_a_client_may_reopen() -> None:
    assert Role.client in roles_for(State.closed, State.reopened)


def test_the_system_only_assigns() -> None:
    """Auto-assignment is the system actor's one move. It never overrides the admin."""
    system_moves = {move for move, roles in ROLE_PERMISSIONS.items() if Role.system in roles}
    assert system_moves == {(State.reported, State.assigned)}


def test_only_the_admin_overrides_an_assignment() -> None:
    assert roles_for(State.assigned, State.assigned) == frozenset({Role.office})
