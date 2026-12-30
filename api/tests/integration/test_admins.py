"""Phase 18: an admin adds other admins. Also: setting up an empty database."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from worker import main as worker

from tests.integration.conftest import make_settings
from tests.integration.test_api import app_client, sign_in
from zds.setup import set_up

pytestmark = pytest.mark.usefixtures("clean_faults")

OFFICE = "office@zds.example"
CLIENT = "caretaker@bluestone.example"
NEW = "chipo@signup.example"
BODY = {"name": "Chipo Moyo", "email": NEW}


async def test_they_are_invited_and_become_an_admin(
    api: AsyncClient, sessions, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(worker, "get_sessionmaker", lambda: sessions)
    await sign_in(api, OFFICE, sessions)
    made = await api.post("/admins", json={**BODY, "email": "Chipo@Signup.example"})
    assert made.status_code == 201, made.text
    assert made.json()["email"] == NEW

    mails: list[Any] = []

    async def outgoing(mail: Any, _settings: Any) -> None:
        mails.append(mail)

    assert await worker.send_email_once(make_settings(), outgoing) == 1
    assert [m.to for m in mails] == [NEW]
    assert "admin" in mails[0].subject

    async with app_client() as other:
        await sign_in(other, NEW, sessions)
        assert (await other.get("/auth/me")).json()["role"] == "office"
        assert NEW in {a["email"] for a in (await other.get("/admins")).json()}


async def test_an_address_in_use_is_refused(api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
    await sign_in(api, OFFICE, sessions)
    refused = await api.post("/admins", json={**BODY, "email": CLIENT})
    assert refused.status_code == 422
    assert "already has a ZDS account" in refused.json()["detail"]


@pytest.mark.parametrize("email", [CLIENT, "farai@zds.example"])
async def test_only_an_admin_may(api: AsyncClient, sessions, seeded, email: str) -> None:  # type: ignore[no-untyped-def]
    await sign_in(api, email, sessions)
    me = seeded["users"][email]
    assert (await api.get("/admins")).status_code == 403
    assert (await api.post("/admins", json=BODY)).status_code == 403
    assert (await api.patch(f"/admins/{me}", json={"name": "Boss"})).status_code == 403


async def test_deactivating_another_but_never_yourself(api: AsyncClient, sessions, seeded) -> None:  # type: ignore[no-untyped-def]
    await sign_in(api, OFFICE, sessions)
    me = seeded["users"][OFFICE]
    refused = await api.patch(f"/admins/{me}", json={"is_active": False})
    assert refused.status_code == 422
    assert "yourself" in refused.json()["detail"]

    made = (await api.post("/admins", json=BODY)).json()
    async with app_client() as other:
        await sign_in(other, NEW, sessions)
        off = await api.patch(f"/admins/{made['id']}", json={"is_active": False})
        assert off.json()["is_active"] is False
        assert (await other.get("/auth/me")).status_code == 401
        await api.patch(f"/admins/{made['id']}", json={"is_active": True, "name": "Chipo M"})
        assert (await other.get("/auth/me")).json()["name"] == "Chipo M"


async def test_only_admins_can_be_changed_here(api: AsyncClient, sessions, seeded) -> None:  # type: ignore[no-untyped-def]
    await sign_in(api, OFFICE, sessions)
    for email in (CLIENT, "farai@zds.example"):
        changed = await api.patch(f"/admins/{seeded['users'][email]}", json={"is_active": False})
        assert changed.status_code == 404


async def test_setup_adds_the_admin_and_is_safe_to_repeat(sessions) -> None:  # type: ignore[no-untyped-def]
    async with sessions() as session:
        first = await set_up(session, email="Boss@Signup.example", name="Boss")
        again = await set_up(session, email="boss@signup.example", name="Boss")
        role = await session.scalar(
            text("SELECT role FROM users WHERE email = 'boss@signup.example'")
        )
        fees = await session.scalar(text("SELECT count(*) FROM fee_schedules"))
        await session.rollback()
    assert first == ["admin boss@signup.example added"]  # the seed already set a fee
    assert again == ["boss@signup.example already exists, as office"]
    assert (role, fees) == ("office", 1)
