"""The transitions service against a real database, under Revision 2's rules.

Seed facts these tests lean on: Farai and Tendai both do gates, and only Tendai
does intercoms. With equal load the tie goes by name, so Farai gets the first
gate fault.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from zds.domain.errors import IllegalTransition, InvalidRequest, NotFound, NotPermitted
from zds.domain.states import Role, State
from zds.models import Fault, FaultTransition, NotificationOutbox
from zds.services.transitions import Actor, report_fault, transition

pytestmark = pytest.mark.usefixtures("clean_faults")

NOTICE = "A call-out fee may be charged, plus the cost of any spare parts installed."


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


def bluestone_installation(seeded: dict[str, Any], kind: str = "gate") -> uuid.UUID:
    bluestone = seeded["clients"]["Bluestone Estate"]
    for install_id, install_kind, _site, client_id, _installed_on in seeded["installations"]:
        if client_id == bluestone and install_kind == kind:
            return install_id
    raise AssertionError(f"no Bluestone {kind} installation in the seed data")


async def a_logged_fault(
    sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any], kind: str = "gate"
) -> Fault:
    async with sessions() as session:
        return await report_fault(
            session,
            installation_id=bluestone_installation(seeded, kind),
            actor=actors(seeded)["caretaker"],
            description="The gate opens but will not close.",
            charge_notice_text=NOTICE,
        )


async def outbox_kinds(
    sessions: async_sessionmaker[AsyncSession], target: uuid.UUID | None = None
) -> list[str]:
    async with sessions() as session:
        query = select(NotificationOutbox.kind).order_by(NotificationOutbox.created_at)
        if target is not None:
            query = query.where(NotificationOutbox.target_user_id == target)
        return list((await session.scalars(query)).all())


@pytest_asyncio.fixture
async def tendai_off(
    sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
) -> AsyncIterator[None]:
    """Nobody active can take an intercom fault. Seed data is restored after."""
    tendai = seeded["users"]["tendai@zds.example"]
    async with sessions() as session:
        await session.execute(
            text("UPDATE users SET is_active = false WHERE id = :id"), {"id": tendai}
        )
        await session.commit()
    try:
        yield
    finally:
        async with sessions() as session:
            await session.execute(
                text("UPDATE users SET is_active = true WHERE id = :id"), {"id": tendai}
            )
            await session.commit()


class TestLoggingAssigns:
    """A logged fault is assigned in the same transaction, and the admin hears of it."""

    async def test_the_least_loaded_capable_technician_gets_it(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        who = actors(seeded)
        first = await a_logged_fault(sessions, seeded)
        second = await a_logged_fault(sessions, seeded)

        assert first.state is State.assigned
        assert first.assigned_to == who["farai"].id, "tie on load goes by name"
        assert second.assigned_to == who["tendai"].id, "Farai now has one open job"
        assert first.charge_notice_text == NOTICE
        assert first.charge_notice_shown_at is not None

    async def test_only_a_capable_technician_is_chosen(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        fault = await a_logged_fault(sessions, seeded, kind="intercom")
        assert fault.assigned_to == actors(seeded)["tendai"].id

    async def test_the_audit_names_the_system_as_the_assigner(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        fault = await a_logged_fault(sessions, seeded)
        async with sessions() as session:
            rows = (
                await session.execute(
                    select(
                        FaultTransition.from_state,
                        FaultTransition.to_state,
                        FaultTransition.actor_role,
                        FaultTransition.actor_id,
                    )
                    .where(FaultTransition.fault_id == fault.id)
                    .order_by(FaultTransition.occurred_at, FaultTransition.from_state.nullsfirst())
                )
            ).all()
        assert [(r[0], r[1], r[2]) for r in rows] == [
            (None, State.reported, Role.client),
            (State.reported, State.assigned, Role.system),
        ]
        assert rows[1][3] is None, "the system is not a user"

    async def test_admin_and_technician_and_client_are_notified_together(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        who = actors(seeded)
        await a_logged_fault(sessions, seeded)
        assert await outbox_kinds(sessions, who["office"].id) == ["fault.assigned"]
        assert await outbox_kinds(sessions, who["farai"].id) == ["job.assigned"]
        assert await outbox_kinds(sessions, who["caretaker"].id) == ["fault.technician_assigned"]

    @pytest.mark.usefixtures("tendai_off")
    async def test_with_nobody_capable_it_waits_and_the_admin_is_told(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        fault = await a_logged_fault(sessions, seeded, kind="intercom")
        assert fault.state is State.reported
        assert fault.assigned_to is None
        assert await outbox_kinds(sessions) == ["fault.unassigned"]


class TestOverride:
    async def test_the_admin_reassigns_and_both_technicians_hear(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        who = actors(seeded)
        fault = await a_logged_fault(sessions, seeded)
        assert fault.assigned_to == who["farai"].id

        async with sessions() as session:
            result = await transition(
                session,
                fault_id=fault.id,
                to_state=State.assigned,
                actor=who["office"],
                assign_to=who["tendai"].id,
                reason="Tendai is already on site",
            )
        assert result.assigned_to == who["tendai"].id

        assert await outbox_kinds(sessions, who["farai"].id) == ["job.assigned", "job.unassigned"]
        assert await outbox_kinds(sessions, who["tendai"].id) == ["job.assigned"]
        assert "fault.reassigned" in await outbox_kinds(sessions, who["office"].id)
        # The client heard once, when it was first assigned.
        assert await outbox_kinds(sessions, who["caretaker"].id) == ["fault.technician_assigned"]

        async with sessions() as session:
            reason = await session.scalar(
                select(FaultTransition.reason).where(
                    FaultTransition.fault_id == fault.id,
                    FaultTransition.from_state == State.assigned,
                    FaultTransition.to_state == State.assigned,
                )
            )
        assert reason == "Tendai is already on site"

    async def test_reassigning_to_the_same_technician_is_refused(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        who = actors(seeded)
        fault = await a_logged_fault(sessions, seeded)
        async with sessions() as session:
            with pytest.raises(InvalidRequest, match="already assigned"):
                await transition(
                    session,
                    fault_id=fault.id,
                    to_state=State.assigned,
                    actor=who["office"],
                    assign_to=who["farai"].id,
                )

    async def test_only_an_active_technician_can_be_assigned(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        who = actors(seeded)
        fault = await a_logged_fault(sessions, seeded)
        async with sessions() as session:
            with pytest.raises(InvalidRequest, match="not an active technician"):
                await transition(
                    session,
                    fault_id=fault.id,
                    to_state=State.assigned,
                    actor=who["office"],
                    assign_to=who["caretaker"].id,
                )

    async def test_a_technician_cannot_reassign(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        who = actors(seeded)
        fault = await a_logged_fault(sessions, seeded)
        async with sessions() as session:
            with pytest.raises(NotPermitted):
                await transition(
                    session,
                    fault_id=fault.id,
                    to_state=State.assigned,
                    actor=who["farai"],
                    assign_to=who["tendai"].id,
                )

    async def test_the_old_technician_can_no_longer_start_it(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        who = actors(seeded)
        fault = await a_logged_fault(sessions, seeded)
        async with sessions() as session:
            await transition(
                session,
                fault_id=fault.id,
                to_state=State.assigned,
                actor=who["office"],
                assign_to=who["tendai"].id,
            )
        async with sessions() as session:
            with pytest.raises(NotPermitted, match="assigned to them"):
                await transition(
                    session, fault_id=fault.id, to_state=State.in_progress, actor=who["farai"]
                )


class TestRolePermissions:
    async def test_a_technician_cannot_work_a_fault_assigned_to_someone_else(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        fault = await a_logged_fault(sessions, seeded)
        async with sessions() as session:
            with pytest.raises(NotPermitted, match="assigned to them"):
                await transition(
                    session,
                    fault_id=fault.id,
                    to_state=State.in_progress,
                    actor=actors(seeded)["tendai"],
                )

    async def test_a_client_cannot_close_their_own_fault(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        who = actors(seeded)
        fault = await a_logged_fault(sessions, seeded)
        async with sessions() as session:
            await transition(
                session, fault_id=fault.id, to_state=State.in_progress, actor=who["farai"]
            )
        for actor in (who["caretaker"], who["office"]):
            async with sessions() as session:
                with pytest.raises(NotPermitted):
                    await transition(session, fault_id=fault.id, to_state=State.closed, actor=actor)
        async with sessions() as session:
            await transition(session, fault_id=fault.id, to_state=State.closed, actor=who["farai"])
            state = await session.scalar(select(Fault.state).where(Fault.id == fault.id))
        assert state == State.closed

    async def test_another_clients_fault_is_not_found(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        """Not 403, and not someone else's data."""
        who = actors(seeded)
        fault = await a_logged_fault(sessions, seeded)
        async with sessions() as session:
            await transition(
                session, fault_id=fault.id, to_state=State.in_progress, actor=who["farai"]
            )
        async with sessions() as session:
            await transition(session, fault_id=fault.id, to_state=State.closed, actor=who["farai"])
        async with sessions() as session:
            with pytest.raises(NotFound):
                await transition(
                    session, fault_id=fault.id, to_state=State.reopened, actor=who["acme"]
                )

    async def test_an_unknown_fault_id_is_not_found(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        async with sessions() as session:
            with pytest.raises(NotFound):
                await transition(
                    session,
                    fault_id=uuid.uuid4(),
                    to_state=State.cancelled,
                    actor=actors(seeded)["office"],
                )

    @pytest.mark.parametrize("retired", ["quoted", "accepted", "declined", "resolved"])
    async def test_no_fault_can_enter_a_retired_state(
        self,
        sessions: async_sessionmaker[AsyncSession],
        seeded: dict[str, Any],
        retired: str,
    ) -> None:
        who = actors(seeded)
        fault = await a_logged_fault(sessions, seeded)
        for actor in who.values():
            async with sessions() as session:
                with pytest.raises((IllegalTransition, NotPermitted)):
                    await transition(
                        session, fault_id=fault.id, to_state=State(retired), actor=actor
                    )


class TestAudit:
    async def test_every_transition_writes_exactly_one_row(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        who = actors(seeded)
        fault = await a_logged_fault(sessions, seeded)
        for to_state in (State.in_progress, State.closed):
            async with sessions() as session:
                await transition(session, fault_id=fault.id, to_state=to_state, actor=who["farai"])

        async with sessions() as session:
            rows = (
                await session.execute(
                    select(FaultTransition.from_state, FaultTransition.to_state)
                    .where(FaultTransition.fault_id == fault.id)
                    .order_by(FaultTransition.occurred_at, FaultTransition.from_state.nullsfirst())
                )
            ).all()
        assert rows == [
            (None, State.reported),
            (State.reported, State.assigned),
            (State.assigned, State.in_progress),
            (State.in_progress, State.closed),
        ]

    async def test_a_rejected_transition_writes_nothing(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        fault = await a_logged_fault(sessions, seeded)
        async with sessions() as session:
            with pytest.raises(IllegalTransition):
                await transition(
                    session,
                    fault_id=fault.id,
                    to_state=State.closed,
                    actor=actors(seeded)["farai"],
                )
        async with sessions() as session:
            count = await session.scalar(
                select(func.count())
                .select_from(FaultTransition)
                .where(FaultTransition.fault_id == fault.id)
            )
            state = await session.scalar(select(Fault.state).where(Fault.id == fault.id))
        assert count == 2, "only the logging and assignment rows should exist"
        assert state == State.assigned

    async def test_starting_stamps_the_time_and_tells_client_and_admin(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        who = actors(seeded)
        fault = await a_logged_fault(sessions, seeded)
        async with sessions() as session:
            await transition(
                session, fault_id=fault.id, to_state=State.in_progress, actor=who["farai"]
            )
            started_at = await session.scalar(select(Fault.started_at).where(Fault.id == fault.id))
        assert started_at is not None
        assert "fault.started" in await outbox_kinds(sessions, who["caretaker"].id)
        assert "job.started" in await outbox_kinds(sessions, who["office"].id)

    async def test_cancelling_tells_the_client_and_the_technician(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        who = actors(seeded)
        fault = await a_logged_fault(sessions, seeded)
        async with sessions() as session:
            await transition(
                session, fault_id=fault.id, to_state=State.cancelled, actor=who["office"]
            )
        assert "fault.cancelled" in await outbox_kinds(sessions, who["caretaker"].id)
        assert "job.cancelled" in await outbox_kinds(sessions, who["farai"].id)


class TestConcurrency:
    async def _attempts(
        self,
        sessions: async_sessionmaker[AsyncSession],
        fault_id: uuid.UUID,
        actor: Actor,
        to_state: State,
        n: int,
    ) -> list[str]:
        # Hold each transaction open after it has read the fault, so the attempts
        # genuinely overlap. Without this pause one coroutine runs to commit
        # before the other reads, and the test would pass with the lock removed.
        async def pause(_session: AsyncSession, _fault: Fault) -> None:
            await asyncio.sleep(0.05)

        async def attempt() -> str:
            async with sessions() as session:
                try:
                    await transition(
                        session,
                        fault_id=fault_id,
                        to_state=to_state,
                        actor=actor,
                        side_effect=pause,
                    )
                except IllegalTransition:
                    return "rejected"
                return "applied"

        return list(await asyncio.gather(*(attempt() for _ in range(n))))

    async def _audit_rows(
        self, sessions: async_sessionmaker[AsyncSession], fault_id: uuid.UUID, to_state: State
    ) -> int:
        async with sessions() as session:
            return (
                await session.scalar(
                    select(func.count())
                    .select_from(FaultTransition)
                    .where(
                        FaultTransition.fault_id == fault_id, FaultTransition.to_state == to_state
                    )
                )
                or 0
            )

    async def test_two_concurrent_starts_produce_one_state_change(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        fault = await a_logged_fault(sessions, seeded)
        outcomes = await self._attempts(
            sessions, fault.id, actors(seeded)["farai"], State.in_progress, 2
        )
        assert sorted(outcomes) == ["applied", "rejected"], outcomes
        assert await self._audit_rows(sessions, fault.id, State.in_progress) == 1

    async def test_five_concurrent_closes_produce_one_state_change(
        self, sessions: async_sessionmaker[AsyncSession], seeded: dict[str, Any]
    ) -> None:
        who = actors(seeded)
        fault = await a_logged_fault(sessions, seeded)
        async with sessions() as session:
            await transition(
                session, fault_id=fault.id, to_state=State.in_progress, actor=who["farai"]
            )
        outcomes = await self._attempts(sessions, fault.id, who["farai"], State.closed, 5)
        assert outcomes.count("applied") == 1, outcomes
        assert await self._audit_rows(sessions, fault.id, State.closed) == 1
