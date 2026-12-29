"""Phase 14: the technician's installation report enrols the client."""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from worker import main as worker

from tests.integration.conftest import make_settings
from tests.integration.test_accounts import signup_body
from tests.integration.test_api import app_client, sign_in

pytestmark = pytest.mark.usefixtures("clean_faults")

TECH = "farai@zds.example"
NEW_CLIENT = "lindiwe@signup.example"


def report_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "new_client": {
            "name": "Lindiwe Ncube",
            "email": NEW_CLIENT,
            "phone": "+263 71 111 2222",
            "organisation": "Ncube Holdings",
        },
        "new_site": {"name": "Head office", "address": "88 Josiah Tongogara St, Bulawayo"},
        "systems": ["cctv", "alarm"],
        "installed_on": date.today().isoformat(),
        "work_done": "Mounted 8 cameras and an NVR; wired and armed a 6-zone alarm panel.",
        "minutes_spent": 420,
    }
    body.update(overrides)
    return body


async def outbox_kinds(sessions) -> list[tuple[str, str]]:  # type: ignore[no-untyped-def]
    async with sessions() as session:
        rows = await session.execute(
            text(
                "SELECT o.kind, u.role::text FROM notification_outbox o "
                "JOIN users u ON u.id = o.target_user_id ORDER BY o.kind"
            )
        )
        return [(kind, role) for kind, role in rows.all()]


class TestEnrolment:
    async def test_a_report_enrols_the_client_and_invites_them(
        self,
        api: AsyncClient,
        sessions,
        caplog: pytest.LogCaptureFixture,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, TECH, sessions)
        filed = await api.post("/installation-reports", json=report_body())
        assert filed.status_code == 201, filed.text
        report = filed.json()
        assert report["enrolled_client"] is True
        assert report["client_name"] == "Ncube Holdings"
        assert report["technician_name"] == "Farai"
        assert sorted(s["kind"] for s in report["systems"]) == ["alarm", "cctv"]
        assert {s["source"] for s in report["systems"]} == {"zds"}
        assert {s["installed_on"] for s in report["systems"]} == {date.today().isoformat()}

        monkeypatch.setattr(worker, "get_sessionmaker", lambda: sessions)
        with caplog.at_level(logging.WARNING, logger="zds.email"):
            assert await worker.send_email_once(make_settings()) == 1
        assert "Hello Lindiwe Ncube" in caplog.text
        assert "Farai has finished your installation" in caplog.text

        kinds = await outbox_kinds(sessions)
        assert ("installation.filed", "office") in kinds
        assert ("installation.done", "client") in kinds

        async with app_client() as client:
            await sign_in(client, NEW_CLIENT, sessions)
            mine = (await client.get("/installation-reports")).json()
            assert [r["id"] for r in mine] == [report["id"]]
            systems = (await client.get("/faults/installations/mine")).json()
            assert sorted(s["kind"] for s in systems) == ["alarm", "cctv"]

            rated = await client.post(
                f"/installation-reports/{report['id']}/feedback",
                json={"rating": 5, "comment": "Neat cabling, explained everything."},
            )
            assert rated.status_code == 201, rated.text
            again = await client.post(
                f"/installation-reports/{report['id']}/feedback", json={"rating": 1}
            )
            assert again.status_code == 422

        async with app_client() as office:
            await sign_in(office, "office@zds.example", sessions)
            listed = (await office.get("/feedback")).json()
            item = next(i for i in listed["items"] if i["subject_id"] == report["id"])
            assert item["subject_kind"] == "installation"
            assert item["resolved"] is None
            assert item["technician_name"] == "Farai"
            seen = (await office.get(f"/installation-reports/{report['id']}")).json()
            assert seen["rating"] == 5

    async def test_installing_what_the_client_listed_takes_their_row_over(
        self, api: AsyncClient, sessions
    ) -> None:  # type: ignore[no-untyped-def]
        email = "listed@signup.example"
        await api.post("/auth/signup", json=signup_body(email=email, systems=["gate"]))
        await sign_in(api, email, sessions)
        site = (await api.get("/sites")).json()[0]
        listed_gate = site["systems"][0]

        async with app_client() as tech:
            await sign_in(tech, TECH, sessions)
            body = report_body(
                new_client=None,
                new_site=None,
                client_id=site["client_id"],
                site_id=site["id"],
                systems=["gate", "cctv"],
            )
            filed = await tech.post("/installation-reports", json=body)
            assert filed.status_code == 201, filed.text
            assert filed.json()["enrolled_client"] is False

            twice = await tech.post("/installation-reports", json={**body, "systems": ["gate"]})
            assert twice.status_code == 422
            assert "already installed" in twice.json()["detail"]

        systems = {s["kind"]: s for s in (await api.get("/sites")).json()[0]["systems"]}
        assert set(systems) == {"gate", "cctv"}
        assert systems["gate"]["id"] == listed_gate["id"]
        assert systems["gate"]["source"] == "zds"
        assert systems["gate"]["installed_on"] == date.today().isoformat()


class TestRefusals:
    async def test_an_email_with_an_account_is_refused(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, TECH, sessions)
        body = report_body()
        body["new_client"]["email"] = "caretaker@bluestone.example"
        response = await api.post("/installation-reports", json=body)
        assert response.status_code == 422
        assert "pick the client" in response.json()["detail"]

    async def test_a_future_date_is_refused(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, TECH, sessions)
        tomorrow = (date.today() + timedelta(days=2)).isoformat()
        response = await api.post("/installation-reports", json=report_body(installed_on=tomorrow))
        assert response.status_code == 422

    async def test_another_clients_site_is_not_found(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, "ops@acme.example", sessions)
        acme_site = (await api.get("/sites")).json()[0]
        bluestone = "caretaker@bluestone.example"
        async with app_client() as other:
            await sign_in(other, bluestone, sessions)
            bluestone_client = (await other.get("/auth/me")).json()["client_id"]

        async with app_client() as tech:
            await sign_in(tech, TECH, sessions)
            response = await tech.post(
                "/installation-reports",
                json=report_body(
                    new_client=None,
                    new_site=None,
                    client_id=bluestone_client,
                    site_id=acme_site["id"],
                ),
            )
        assert response.status_code == 404

    async def test_only_a_technician_files_one(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, "office@zds.example", sessions)
        assert (await api.post("/installation-reports", json=report_body())).status_code == 403

    async def test_reports_are_scoped(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, TECH, sessions)
        report = (await api.post("/installation-reports", json=report_body())).json()

        async with app_client() as other_tech:
            await sign_in(other_tech, "tendai@zds.example", sessions)
            seen = await other_tech.get(f"/installation-reports/{report['id']}")
            assert seen.status_code == 404
            assert (await other_tech.get("/installation-reports")).json() == []

        async with app_client() as client:
            await sign_in(client, "ops@acme.example", sessions)
            assert (await client.get(f"/installation-reports/{report['id']}")).status_code == 404
            rated = await client.post(
                f"/installation-reports/{report['id']}/feedback", json={"rating": 3}
            )
            assert rated.status_code == 404
