"""Phase 3: the transitions service, and Invariant 1 against a real database."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from zds.domain.errors import IllegalTransition, NotFound, NotPermitted
from zds.domain.states import Role, State
from zds.models import Fault, FaultTransition, NotificationOutbox
from zds.services.transitions import Actor, report_fault, transition

pytestmark = pytest.mark.usefixtures("clean_faults")


def actors(seeded: dict[str, Any]) -> dict[str, Actor]:
    users = seeded["users"]
    bluestone = seeded["clients"]["Bluestone Estate"]
    return {
        "caretaker": Actor(
            id=users["caretaker@bluestone.example"], role=Role.client, client_id=bluestone
        ),
        "acme": Actor(
            id=users["ops@acme.example"],
            role=Role.client,
            client_id=seeded["clients"]["Acme Logistics"],
        ),
        "office": Actor(id=users["office@zds.example"], role=Role.office),
        "tendai": Actor(id=users["tendai@zds.example"], role=Role.technician),
        "farai": Actor(id=users["farai@zds.example"], role=Role.technician),
    }


def bluestone_installation(seeded: dict[str, Any]) -> uuid.UUID:
    bluestone = seeded["clients"]["Bluestone Estate"]
    for install_id, _kind, _site, client_id, _installed_on in seeded["installations"]:
        if client_id == bluestone:
            return install_id
    raise AssertionError("no Bluestone installation in the seed data")


async def a_reported_fault(
    sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
) -> uuid.UUID:
    async with sessions() as session:
        fault = await report_fault(
            session,
            installation_id=bluestone_installation(seeded),
            actor=actors(seeded)["caretaker"],
            description="The gate opens but will not close.",
        )
        return fault.id


class TestInvariantOne:
    """Nobody is dispatched until the client has agreed the charge."""

    async def test_dispatch_is_unreachable_from_reported(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        fault_id = await a_reported_fault(sessions, seeded)
        async with sessions() as session:
            with pytest.raises(IllegalTransition):
                await transition(
                    session,
                    fault_id=fault_id,
                    to_state=State.triaged,
                    actor=actors(seeded)["tendai"],
                )

    async def test_dispatch_is_unreachable_from_quoted(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        """A quote the client has not accepted cannot become a job."""
        fault_id = await a_reported_fault(sessions, seeded)
        async with sessions() as session:
            await transition(
                session, fault_id=fault_id, to_state=State.quoted, actor=actors(seeded)["office"]
            )
        async with sessions() as session:
            with pytest.raises(IllegalTransition):
                await transition(
                    session,
                    fault_id=fault_id,
                    to_state=State.triaged,
                    actor=actors(seeded)["tendai"],
                )
        async with sessions() as session:
            state = await session.scalar(select(Fault.state).where(Fault.id == fault_id))
            assert state == State.quoted

    async def test_dispatch_is_unreachable_from_declined(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        fault_id = await a_reported_fault(sessions, seeded)
        who = actors(seeded)
        async with sessions() as session:
            await transition(session, fault_id=fault_id, to_state=State.quoted, actor=who["office"])
        async with sessions() as session:
            await transition(
                session, fault_id=fault_id, to_state=State.declined, actor=who["caretaker"]
            )
        async with sessions() as session:
            with pytest.raises(IllegalTransition):
                await transition(
                    session, fault_id=fault_id, to_state=State.triaged, actor=who["tendai"]
                )

    async def test_dispatch_works_once_the_client_accepts(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        fault_id = await a_reported_fault(sessions, seeded)
        who = actors(seeded)
        async with sessions() as session:
            await transition(session, fault_id=fault_id, to_state=State.quoted, actor=who["office"])
        async with sessions() as session:
            await transition(
                session, fault_id=fault_id, to_state=State.accepted, actor=who["caretaker"]
            )
        async with sessions() as session:
            await transition(
                session,
                fault_id=fault_id,
                to_state=State.assigned,
                actor=who["office"],
                assign_to=who["tendai"].id,
            )
        async with sessions() as session:
            result = await transition(
                session, fault_id=fault_id, to_state=State.triaged, actor=who["tendai"]
            )
        assert result.to_state == State.triaged


class TestRolePermissions:
    async def test_a_client_cannot_close_their_own_fault(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        fault_id = await a_reported_fault(sessions, seeded)
        who = actors(seeded)
        for to_state, actor in [
            (State.quoted, who["office"]),
            (State.accepted, who["caretaker"]),
            (State.assigned, who["office"]),
            (State.triaged, who["tendai"]),
            (State.resolved, who["tendai"]),
        ]:
            async with sessions() as session:
                await transition(
                    session,
                    fault_id=fault_id,
                    to_state=to_state,
                    actor=actor,
                    assign_to=who["tendai"].id if to_state is State.assigned else None,
                )
        async with sessions() as session:
            with pytest.raises(NotPermitted):
                await transition(
                    session, fault_id=fault_id, to_state=State.closed, actor=who["caretaker"]
                )
        async with sessions() as session:
            await transition(session, fault_id=fault_id, to_state=State.closed, actor=who["office"])
            state = await session.scalar(select(Fault.state).where(Fault.id == fault_id))
        assert state == State.closed

    async def test_a_technician_cannot_work_a_fault_assigned_to_someone_else(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        fault_id = await a_reported_fault(sessions, seeded)
        who = actors(seeded)
        for to_state, actor in [(State.quoted, who["office"]), (State.accepted, who["caretaker"])]:
            async with sessions() as session:
                await transition(session, fault_id=fault_id, to_state=to_state, actor=actor)
        async with sessions() as session:
            await transition(
                session,
                fault_id=fault_id,
                to_state=State.assigned,
                actor=who["office"],
                assign_to=who["tendai"].id,
            )
        async with sessions() as session:
            with pytest.raises(NotPermitted, match="assigned to them"):
                await transition(
                    session, fault_id=fault_id, to_state=State.triaged, actor=who["farai"]
                )

    async def test_the_office_cannot_triage(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        fault_id = await a_reported_fault(sessions, seeded)
        who = actors(seeded)
        for to_state, actor in [(State.quoted, who["office"]), (State.accepted, who["caretaker"])]:
            async with sessions() as session:
                await transition(session, fault_id=fault_id, to_state=to_state, actor=actor)
        async with sessions() as session:
            with pytest.raises(NotPermitted):
                await transition(
                    session, fault_id=fault_id, to_state=State.triaged, actor=who["office"]
                )

    async def test_another_clients_fault_is_not_found(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        """Not 403, and not someone else's data."""
        fault_id = await a_reported_fault(sessions, seeded)
        who = actors(seeded)
        async with sessions() as session:
            await transition(session, fault_id=fault_id, to_state=State.quoted, actor=who["office"])
        async with sessions() as session:
            with pytest.raises(NotFound):
                await transition(
                    session, fault_id=fault_id, to_state=State.accepted, actor=who["acme"]
                )

    async def test_an_unknown_fault_id_is_not_found(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        async with sessions() as session:
            with pytest.raises(NotFound):
                await transition(
                    session,
                    fault_id=uuid.uuid4(),
                    to_state=State.quoted,
                    actor=actors(seeded)["office"],
                )


class TestAudit:
    async def test_every_transition_writes_exactly_one_row(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        fault_id = await a_reported_fault(sessions, seeded)
        who = actors(seeded)
        for to_state, actor in [
            (State.quoted, who["office"]),
            (State.accepted, who["caretaker"]),
            (State.triaged, who["tendai"]),
        ]:
            async with sessions() as session:
                if to_state is State.triaged:
                    # accepted -> triaged needs the fault assigned to the actor
                    await session.execute(
                        text("UPDATE faults SET assigned_to = :t WHERE id = :f"),
                        {"t": who["tendai"].id, "f": fault_id},
                    )
                    await session.commit()
                await transition(session, fault_id=fault_id, to_state=to_state, actor=actor)

        async with sessions() as session:
            rows = (
                await session.execute(
                    select(FaultTransition.from_state, FaultTransition.to_state)
                    .where(FaultTransition.fault_id == fault_id)
                    .order_by(FaultTransition.occurred_at)
                )
            ).all()
        assert rows == [
            (None, State.reported),
            (State.reported, State.quoted),
            (State.quoted, State.accepted),
            (State.accepted, State.triaged),
        ]

    async def test_a_rejected_transition_writes_nothing(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        fault_id = await a_reported_fault(sessions, seeded)
        async with sessions() as session:
            with pytest.raises(IllegalTransition):
                await transition(
                    session,
                    fault_id=fault_id,
                    to_state=State.resolved,
                    actor=actors(seeded)["tendai"],
                )
        async with sessions() as session:
            count = await session.scalar(
                select(func.count())
                .select_from(FaultTransition)
                .where(FaultTransition.fault_id == fault_id)
            )
            state = await session.scalar(select(Fault.state).where(Fault.id == fault_id))
        assert count == 1, "only the reporting row should exist"
        assert state == State.reported

    async def test_outbox_rows_land_with_the_transition(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        """Written in the same transaction as the state change, not sent from the handler."""
        fault_id = await a_reported_fault(sessions, seeded)
        async with sessions() as session:
            await transition(
                session, fault_id=fault_id, to_state=State.quoted, actor=actors(seeded)["office"]
            )
        async with sessions() as session:
            kinds = (
                await session.scalars(
                    select(NotificationOutbox.kind).order_by(NotificationOutbox.created_at)
                )
            ).all()
        assert "quote.issued" in kinds
        assert all(k is not None for k in kinds)

    async def test_reporting_alone_tells_the_office_nothing(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        """An unfinished report must not page anybody.

        Creating the fault row is the *start* of reporting: the client has not
        seen the charge yet, let alone agreed it. The office is told when the
        client accepts, which is when there is a job to schedule.
        """
        await a_reported_fault(sessions, seeded)
        async with sessions() as session:
            kinds = (await session.scalars(select(NotificationOutbox.kind))).all()
        assert list(kinds) == [], f"reporting queued a notification: {kinds}"


class TestConcurrency:
    async def test_two_concurrent_transitions_produce_one_state_change(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        """Without the row lock, both would read ``accepted`` and both write ``triaged``."""
        fault_id = await a_reported_fault(sessions, seeded)
        who = actors(seeded)
        async with sessions() as session:
            await transition(session, fault_id=fault_id, to_state=State.quoted, actor=who["office"])
        async with sessions() as session:
            await transition(
                session, fault_id=fault_id, to_state=State.accepted, actor=who["caretaker"]
            )
        async with sessions() as session:
            await transition(
                session,
                fault_id=fault_id,
                to_state=State.assigned,
                actor=who["office"],
                assign_to=who["tendai"].id,
            )

        # Hold each transaction open after it has read the fault, so the two
        # genuinely overlap. Scheduling alone does not guarantee that: without
        # this pause one coroutine runs to commit before the other reads, and
        # the test would pass even with the row lock removed.
        async def pause(_session: AsyncSession, _fault: Fault) -> None:
            await asyncio.sleep(0.05)

        async def attempt() -> str:
            async with sessions() as session:
                try:
                    await transition(
                        session,
                        fault_id=fault_id,
                        to_state=State.triaged,
                        actor=who["tendai"],
                        side_effect=pause,
                    )
                except IllegalTransition:
                    return "rejected"
                return "applied"

        outcomes = await asyncio.gather(attempt(), attempt())

        assert sorted(outcomes) == ["applied", "rejected"], (
            f"expected exactly one to win, got {outcomes}"
        )

        async with sessions() as session:
            state = await session.scalar(select(Fault.state).where(Fault.id == fault_id))
            audit_rows = await session.scalar(
                select(func.count())
                .select_from(FaultTransition)
                .where(
                    FaultTransition.fault_id == fault_id,
                    FaultTransition.to_state == State.triaged,
                )
            )
        assert state == State.triaged
        assert audit_rows == 1, "exactly one audit row for the one state change"

    async def test_five_concurrent_attempts_still_produce_one_state_change(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        fault_id = await a_reported_fault(sessions, seeded)
        who = actors(seeded)
        for to_state, actor, assign in [
            (State.quoted, who["office"], None),
            (State.accepted, who["caretaker"], None),
            (State.assigned, who["office"], who["tendai"].id),
        ]:
            async with sessions() as session:
                await transition(
                    session,
                    fault_id=fault_id,
                    to_state=to_state,
                    actor=actor,
                    assign_to=assign,
                )

        async def pause(_session: AsyncSession, _fault: Fault) -> None:
            await asyncio.sleep(0.05)

        async def attempt() -> str:
            async with sessions() as session:
                try:
                    await transition(
                        session,
                        fault_id=fault_id,
                        to_state=State.triaged,
                        actor=who["tendai"],
                        side_effect=pause,
                    )
                except IllegalTransition:
                    return "rejected"
                return "applied"

        outcomes = await asyncio.gather(*(attempt() for _ in range(5)))
        assert outcomes.count("applied") == 1, outcomes
        assert outcomes.count("rejected") == 4, outcomes

        async with sessions() as session:
            audit_rows = await session.scalar(
                select(func.count())
                .select_from(FaultTransition)
                .where(
                    FaultTransition.fault_id == fault_id,
                    FaultTransition.to_state == State.triaged,
                )
            )
        assert audit_rows == 1
