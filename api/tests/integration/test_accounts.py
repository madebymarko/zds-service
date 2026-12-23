"""Phase 13: a client without an account signs up, with their site and systems."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from tests.integration.test_api import app_client, log_fault, sign_in

pytestmark = pytest.mark.usefixtures("clean_faults")

NEW_EMAIL = "thandi@signup.example"


def signup_body(email: str = NEW_EMAIL, **site: Any) -> dict[str, Any]:
    return {
        "name": "Thandi Moyo",
        "email": email,
        "phone": "+263 77 000 0000",
        "organisation": None,
        "site": {
            "name": site.get("name", "Home"),
            "address": site.get("address", "12 Jacaranda Road, Borrowdale"),
            "systems": site.get("systems", ["gate", "intercom"]),
        },
    }


async def live_codes(sessions, email: str) -> int:  # type: ignore[no-untyped-def]
    async with sessions() as session:
        return int(
            await session.scalar(
                text("SELECT count(*) FROM otp_codes WHERE email = :e AND code_hash <> ''"),
                {"e": email},
            )
            or 0
        )


class TestSignUp:
    async def test_creates_the_client_site_and_systems_then_sends_a_code(
        self, api: AsyncClient, sessions
    ) -> None:  # type: ignore[no-untyped-def]
        response = await api.post("/auth/signup", json=signup_body())
        assert response.status_code == 200, response.text
        assert response.json()["sent"] is True
        assert await live_codes(sessions, NEW_EMAIL) == 1

        await sign_in(api, NEW_EMAIL, sessions)
        me = (await api.get("/auth/me")).json()
        assert me["role"] == "client"
        assert me["name"] == "Thandi Moyo"

        sites = (await api.get("/sites")).json()
        assert len(sites) == 1
        site = sites[0]
        assert site["name"] == "Home"
        assert site["installed_on"] is None
        assert sorted(s["kind"] for s in site["systems"]) == ["gate", "intercom"]
        assert {s["source"] for s in site["systems"]} == {"client"}
        assert {s["installed_on"] for s in site["systems"]} == {None}

    async def test_a_new_client_can_log_a_fault_and_it_is_assigned(
        self, api: AsyncClient, sessions
    ) -> None:  # type: ignore[no-untyped-def]
        await api.post("/auth/signup", json=signup_body(systems=["intercom"]))
        await sign_in(api, NEW_EMAIL, sessions)
        systems = (await api.get("/faults/installations/mine")).json()
        assert [s["kind"] for s in systems] == ["intercom"]

        fault = await log_fault(api, systems[0]["id"], "The indoor monitor stays dark.")
        assert fault["state"] == "assigned"  # Tendai is the one who does intercoms

    async def test_an_address_with_an_account_gets_a_code_and_nothing_else(
        self, api: AsyncClient, sessions
    ) -> None:  # type: ignore[no-untyped-def]
        existing = "caretaker@bluestone.example"
        async with sessions() as session:
            clients_before = await session.scalar(text("SELECT count(*) FROM clients"))

        fresh = await api.post("/auth/signup", json=signup_body())
        known = await api.post("/auth/signup", json=signup_body(email=existing))
        assert known.status_code == fresh.status_code == 200
        assert known.json() == fresh.json()

        async with sessions() as session:
            clients_after = await session.scalar(text("SELECT count(*) FROM clients"))
            sites = await session.scalar(
                text("SELECT count(*) FROM sites WHERE address = '12 Jacaranda Road, Borrowdale'")
            )
        assert clients_after == clients_before + 1  # only the fresh address
        assert sites == 1
        assert await live_codes(sessions, existing) == 1

    async def test_the_ip_limit_stops_account_creation(self, sessions) -> None:  # type: ignore[no-untyped-def]
        async with app_client() as api:
            api.zds_settings.otp_requests_per_ip_per_hour = 1  # type: ignore[attr-defined]
            first = await api.post("/auth/signup", json=signup_body())
            second = await api.post("/auth/signup", json=signup_body(email="other@signup.example"))
        assert first.json() == second.json()
        async with sessions() as session:
            made = await session.scalar(
                text("SELECT count(*) FROM users WHERE email = 'other@signup.example'")
            )
        assert made == 0

    async def test_a_site_needs_at_least_one_system(self, api: AsyncClient) -> None:
        response = await api.post("/auth/signup", json=signup_body(systems=[]))
        assert response.status_code == 422


class TestTheClientsOwnSites:
    async def test_adds_a_site_and_a_system(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await api.post("/auth/signup", json=signup_body(systems=["cctv"]))
        await sign_in(api, NEW_EMAIL, sessions)

        added = await api.post(
            "/sites",
            json={"name": "Shop", "address": "4 Samora Machel Ave", "systems": ["alarm"]},
        )
        assert added.status_code == 201, added.text
        home = next(s for s in (await api.get("/sites")).json() if s["name"] == "Home")

        more = await api.post(f"/sites/{home['id']}/systems", json={"systems": ["gate"]})
        assert more.status_code == 201, more.text
        assert sorted(s["kind"] for s in more.json()["systems"]) == ["cctv", "gate"]

        again = await api.post(f"/sites/{home['id']}/systems", json={"systems": ["cctv"]})
        assert again.status_code == 422
        assert "already has" in again.json()["detail"]

        assert len((await api.get("/sites")).json()) == 2

    async def test_another_clients_site_is_not_found(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, "ops@acme.example", sessions)
        acme_site = (await api.get("/sites")).json()[0]

        await api.post("/auth/signup", json=signup_body())
        async with app_client() as other:
            await sign_in(other, NEW_EMAIL, sessions)
            assert all(s["id"] != acme_site["id"] for s in (await other.get("/sites")).json())
            stolen = await other.post(
                f"/sites/{acme_site['id']}/systems", json={"systems": ["alarm"]}
            )
        assert stolen.status_code == 404

    async def test_only_a_client_adds_sites_this_way(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, "office@zds.example", sessions)
        response = await api.post(
            "/sites", json={"name": "X", "address": "1 Some Road", "systems": ["cctv"]}
        )
        assert response.status_code == 403
        assert len((await api.get("/sites")).json()) >= 3  # the office reads every site


async def test_the_office_hears_about_a_sign_up(api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
    """Every client who signs up is announced to the admin, with what they listed."""
    assert (await api.post("/auth/signup", json=signup_body())).status_code == 200
    async with sessions() as session:
        payloads = (
            await session.scalars(
                text(
                    "SELECT o.payload FROM notification_outbox o "
                    "JOIN users u ON u.id = o.target_user_id "
                    "WHERE o.kind = 'client.signed_up' AND u.role = 'office'"
                )
            )
        ).all()
    body = signup_body()
    assert [p["site"] for p in payloads] == [body["site"]["name"]]
    assert payloads[0]["client"]
