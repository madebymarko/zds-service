"""Phase 17: the admin adds technicians, sets their skills and deactivates them."""

from __future__ import annotations

import smtplib
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from worker import main as worker

from tests.integration.conftest import make_settings
from tests.integration.test_api import app_client, installation_for, log_fault, sign_in

pytestmark = pytest.mark.usefixtures("clean_faults")

OFFICE = "office@zds.example"
CLIENT = "caretaker@bluestone.example"
NEW = "rudo@signup.example"


def body(**changes: Any) -> dict[str, Any]:
    return {"name": "Rudo Dube", "email": NEW, "skills": ["gate", "cctv"], **changes}


@pytest.fixture(autouse=True)
def worker_database(sessions, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(worker, "get_sessionmaker", lambda: sessions)


async def email_rows(sessions) -> list[Any]:  # type: ignore[no-untyped-def]
    async with sessions() as session:
        rows = await session.execute(
            text(
                "SELECT kind, delivered_at IS NOT NULL AS done, attempts, last_error "
                "FROM notification_outbox WHERE kind LIKE 'email.%'"
            )
        )
        return list(rows.all())


class Outgoing:
    def __init__(self, fail: Exception | None = None) -> None:
        self.mails: list[Any] = []
        self.fail = fail

    async def __call__(self, mail: Any, _settings: Any) -> None:
        if self.fail:
            raise self.fail
        self.mails.append(mail)


class TestAdding:
    async def test_they_are_invited_and_can_sign_in(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, OFFICE, sessions)
        made = await api.post("/technicians", json=body(email="Rudo@Signup.example"))
        assert made.status_code == 201, made.text
        assert made.json()["email"] == NEW
        assert made.json()["skills"] == ["cctv", "gate"]
        assert made.json()["open_jobs"] == 0

        outgoing = Outgoing()
        assert await worker.send_email_once(make_settings(), outgoing) == 1
        assert [m.to for m in outgoing.mails] == [NEW]
        assert "technician" in outgoing.mails[0].subject
        assert await worker.send_email_once(make_settings(), outgoing) == 0  # once only

        async with app_client() as tech:
            await sign_in(tech, NEW, sessions)
            assert (await tech.get("/auth/me")).json()["role"] == "technician"
            assert (await tech.get("/jobs/mine")).json() == []

    async def test_an_address_in_use_is_refused(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, OFFICE, sessions)
        refused = await api.post("/technicians", json=body(email=CLIENT))
        assert refused.status_code == 422
        assert "already has a ZDS account" in refused.json()["detail"]
        assert await email_rows(sessions) == []

    @pytest.mark.parametrize("bad", [{"skills": []}, {"name": "  "}, {"email": "nope"}])
    async def test_bad_details_are_refused(
        self, api: AsyncClient, sessions, bad: dict[str, Any]
    ) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, OFFICE, sessions)
        assert (await api.post("/technicians", json=body(**bad))).status_code == 422

    @pytest.mark.parametrize("email", [CLIENT, "farai@zds.example"])
    async def test_only_the_admin_may(self, api: AsyncClient, sessions, email: str) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, email, sessions)
        assert (await api.get("/technicians")).status_code == 403
        assert (await api.post("/technicians", json=body())).status_code == 403


class TestChanging:
    async def test_skills_decide_who_gets_the_next_fault(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, OFFICE, sessions)
        made = (await api.post("/technicians", json=body(name="Aaron", skills=["alarm"]))).json()
        changed = await api.patch(f"/technicians/{made['id']}", json={"skills": ["gate", "cctv"]})
        assert changed.json()["skills"] == ["cctv", "gate"]
        assert changed.json()["name"] == "Aaron"

        async with app_client() as client:
            await sign_in(client, CLIENT, sessions)
            gate = await installation_for(sessions, "Bluestone Estate", recent=True)
            await log_fault(client, gate, "The gate stops halfway.")
        # Nobody is busy, so the tie goes to the first name: Aaron.
        listed = {t["name"]: t for t in (await api.get("/technicians")).json()}
        assert listed["Aaron"]["open_jobs"] == 1

        refused = await api.patch(f"/technicians/{made['id']}", json={"is_active": False})
        assert refused.status_code == 422
        assert "1 open job" in refused.json()["detail"]

    async def test_deactivating_signs_them_out_until_reactivated(
        self, api: AsyncClient, sessions
    ) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, OFFICE, sessions)
        made = (await api.post("/technicians", json=body())).json()
        async with app_client() as tech:
            await sign_in(tech, NEW, sessions)
            off = await api.patch(f"/technicians/{made['id']}", json={"is_active": False})
            assert off.json()["is_active"] is False
            assert (await tech.get("/auth/me")).status_code == 401
            await api.patch(f"/technicians/{made['id']}", json={"is_active": True})
            assert (await tech.get("/auth/me")).status_code == 200

    async def test_only_technicians_can_be_changed(
        self, api: AsyncClient, sessions, seeded
    ) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, OFFICE, sessions)
        for email in (CLIENT, OFFICE):
            changed = await api.patch(
                f"/technicians/{seeded['users'][email]}", json={"is_active": False}
            )
            assert changed.status_code == 404


class TestDelivery:
    async def queue_one(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, OFFICE, sessions)
        await api.post("/technicians", json=body())

    async def test_an_outage_is_retried(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await self.queue_one(api, sessions)
        await worker.send_email_once(make_settings(), Outgoing(fail=TimeoutError("no answer")))
        [row] = await email_rows(sessions)
        assert (row.done, row.attempts) == (False, 1)
        assert "no answer" in row.last_error

    async def test_a_refused_address_is_not(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await self.queue_one(api, sessions)
        refusal = smtplib.SMTPRecipientsRefused({NEW: (550, b"no such user")})
        await worker.send_email_once(make_settings(), Outgoing(fail=refusal))
        [row] = await email_rows(sessions)
        assert row.done is True
        assert "refused" in row.last_error

    async def test_the_push_loop_leaves_email_alone(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await self.queue_one(api, sessions)
        assert await worker.drain_once(make_settings()) == 0
        assert (await email_rows(sessions))[0].done is False
