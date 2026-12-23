"""Phase 15: the worker writes a job card for every resolved fault and installation."""

from __future__ import annotations

import os
from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from worker import main as worker

from tests.integration.test_api import app_client, closed_fault, sign_in
from tests.integration.test_installations import TECH, report_body
from zds.config import Settings, get_settings
from zds.domain.job_card import JobFacts

pytestmark = pytest.mark.usefixtures("clean_faults")


def settings(**overrides: Any) -> Settings:
    return Settings(database_url=os.environ["DATABASE_URL"], anthropic_api_key=None, **overrides)


async def no_model(_facts: JobFacts, _settings: Settings) -> str | None:
    return None


async def a_model(facts: JobFacts, _settings: Settings) -> str | None:
    return f"{facts.technician} sorted out the {facts.systems[0]} for {facts.client}."


async def queued(sessions) -> list[tuple[str, Any]]:  # type: ignore[no-untyped-def]
    async with sessions() as session:
        rows = await session.execute(
            text(
                "SELECT kind, target_user_id FROM notification_outbox "
                "WHERE kind LIKE 'job_card%' AND delivered_at IS NULL ORDER BY created_at"
            )
        )
        return [(k, t) for k, t in rows.all()]


async def cards(sessions) -> list[dict[str, Any]]:  # type: ignore[no-untyped-def]
    async with sessions() as session:
        rows = await session.execute(
            text("SELECT subject_kind::text, generator, model, summary, parts FROM job_cards")
        )
        return [dict(r._mapping) for r in rows.all()]


@pytest.fixture(autouse=True)
def _worker_uses_test_settings() -> None:
    get_settings.cache_clear()


class TestWriting:
    async def test_closing_a_job_queues_a_card_and_the_worker_writes_it(self, sessions) -> None:  # type: ignore[no-untyped-def]
        await closed_fault(sessions, parts=[("Gate motor capacitor", 12_500)])
        assert await queued(sessions) == [("job_card", None)]

        assert await worker.write_job_card_once(settings(), no_model) == 1
        assert await worker.write_job_card_once(settings(), no_model) == 0

        [card] = await cards(sessions)
        assert card["subject_kind"] == "fault"
        assert card["generator"] == "template"
        assert card["model"] is None
        assert card["parts"] == [
            {"description": "Gate motor capacitor", "amount": 12_500, "currency": "USD"}
        ]
        assert "Replaced the capacitor" in card["summary"]
        assert "Time on the job: 50 min." in card["summary"]

        async with sessions() as session:
            told = await session.scalar(
                text(
                    "SELECT count(*) FROM notification_outbox o JOIN users u "
                    "ON u.id = o.target_user_id WHERE o.kind = 'job_card.ready' "
                    "AND u.role = 'office'"
                )
            )
        assert told == 1

    async def test_the_model_writes_the_text_when_it_can(self, sessions) -> None:  # type: ignore[no-untyped-def]
        await closed_fault(sessions)
        await worker.write_job_card_once(settings(job_card_model="claude-opus-5-5"), a_model)
        [card] = await cards(sessions)
        assert card["generator"] == "model"
        assert card["model"] == "claude-opus-5-5"
        assert card["summary"].endswith("for Bluestone Estate.")

    async def test_an_installation_report_gets_a_card_too(self, sessions) -> None:  # type: ignore[no-untyped-def]
        async with app_client() as tech:
            await sign_in(tech, TECH, sessions)
            filed = await tech.post("/installation-reports", json=report_body())
            assert filed.status_code == 201
        await worker.write_job_card_once(settings(), no_model)
        [card] = await cards(sessions)
        assert card["subject_kind"] == "installation"
        assert "enrolled them as a new client" in card["summary"]

    async def test_a_failure_is_retried_not_lost(self, sessions) -> None:  # type: ignore[no-untyped-def]
        await closed_fault(sessions)

        async def broken(_facts: JobFacts, _settings: Settings) -> str | None:
            raise RuntimeError("database hiccup")

        assert await worker.write_job_card_once(settings(), broken) == 1
        assert await cards(sessions) == []
        async with sessions() as session:
            attempts, error = (
                await session.execute(
                    text(
                        "SELECT attempts, last_error FROM notification_outbox "
                        "WHERE kind = 'job_card'"
                    )
                )
            ).one()
            await session.execute(
                text("UPDATE notification_outbox SET available_at = now() WHERE kind = 'job_card'")
            )
            await session.commit()
        assert attempts == 1
        assert "database hiccup" in error

        assert await worker.write_job_card_once(settings(), no_model) == 1
        assert len(await cards(sessions)) == 1

    async def test_the_push_loop_leaves_job_cards_alone(self, sessions) -> None:  # type: ignore[no-untyped-def]
        await closed_fault(sessions)
        await worker.drain_once(settings())
        assert ("job_card", None) in await queued(sessions)


class TestReading:
    async def test_the_admin_sees_every_card_and_the_week(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await closed_fault(sessions)
        await worker.write_job_card_once(settings(), no_model)

        await sign_in(api, "office@zds.example", sessions)
        listed = (await api.get("/job-cards")).json()
        assert len(listed) == 1
        assert listed[0]["client_name"] == "Bluestone Estate"
        assert listed[0]["technician_name"] in {"Farai", "Tendai"}

        week = (await api.get("/job-cards/week")).json()
        assert date.fromisoformat(week["week_of"]).weekday() == 0
        [row] = week["technicians"]
        assert (row["faults"], row["installations"], row["minutes"]) == (1, 0, 50)
        assert len(week["cards"]) == 1

        last_year = (await api.get("/job-cards/week?of=2025-01-06")).json()
        assert last_year["technicians"] == [] and last_year["cards"] == []

    async def test_a_technician_sees_only_their_own_and_a_client_none(self, sessions) -> None:  # type: ignore[no-untyped-def]
        _fault_id, tech, _ = await closed_fault(sessions)
        await worker.write_job_card_once(settings(), no_model)
        other = "tendai@zds.example" if tech == "farai@zds.example" else "farai@zds.example"

        async with app_client() as mine:
            await sign_in(mine, tech, sessions)
            assert len((await mine.get("/job-cards")).json()) == 1
        async with app_client() as theirs:
            await sign_in(theirs, other, sessions)
            assert (await theirs.get("/job-cards")).json() == []
        async with app_client() as client:
            await sign_in(client, "caretaker@bluestone.example", sessions)
            assert (await client.get("/job-cards")).status_code == 403
