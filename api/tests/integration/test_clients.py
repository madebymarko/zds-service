"""Phase 19: the admin finds, edits and emails clients."""

from __future__ import annotations

import smtplib
import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from worker import main as worker

from tests.integration.conftest import make_settings
from tests.integration.test_accounts import signup_body
from tests.integration.test_api import app_client, sign_in
from zds.auth import unsubscribe

pytestmark = pytest.mark.usefixtures("clean_faults")

OFFICE = "office@zds.example"
SEEDED = {"caretaker@bluestone.example", "ops@acme.example"}
THANDI = "thandi@signup.example"


@pytest.fixture(autouse=True)
def worker_database(sessions, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(worker, "get_sessionmaker", lambda: sessions)


async def enrol(api: AsyncClient) -> dict[str, Any]:
    """Thandi signs up; then what the admin (signed in on ``api``) sees of them."""
    async with app_client() as other:
        assert (await other.post("/auth/signup", json=signup_body())).status_code == 200
    return {c["email"]: c for c in (await api.get("/clients/directory")).json()}[THANDI]


def message(**changes: Any) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "subject": "Holiday hours",
        "body": "We close early.\n\nZDS",
    } | (changes)


async def deliver(sessions, fail: Exception | None = None) -> list[Any]:  # type: ignore[no-untyped-def]
    """Run the worker until the email queue is empty, as if the waiting time had passed."""
    async with sessions() as session, session.begin():
        await session.execute(text("UPDATE notification_outbox SET available_at = now()"))
    mails: list[Any] = []

    async def outgoing(mail: Any, _settings: Any) -> None:
        if fail:
            raise fail
        mails.append(mail)

    while await worker.send_email_once(make_settings(app_url="https://zds.test"), outgoing):
        pass
    return mails


class TestDetails:
    async def test_the_admin_sees_contact_details_and_sites(
        self, api: AsyncClient, sessions
    ) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, OFFICE, sessions)
        row = await enrol(api)
        assert (row["contact_name"], row["phone"]) == ("Thandi Moyo", "+263 77 000 0000")
        assert (row["sites"], row["open_faults"], row["on_mailing_list"]) == (1, 0, True)
        detail = (await api.get(f"/clients/{row['id']}")).json()
        assert detail["client"] == row
        assert detail["sites"][0]["address"] == "12 Jacaranda Road, Borrowdale"
        assert detail["messages"] == []

    async def test_a_new_email_is_the_new_sign_in(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, OFFICE, sessions)
        row = await enrol(api)
        changed = await api.patch(
            f"/clients/{row['id']}",
            json={"email": "Thandi.M@Signup.example", "contact_name": "Thandi M", "phone": ""},
        )
        assert changed.status_code == 200, changed.text
        client = changed.json()["client"]
        assert client["email"] == "thandi.m@signup.example"
        assert client["phone"] is None
        assert client["name"] == row["name"]  # not sent, so not changed
        async with app_client() as thandi:
            await sign_in(thandi, "thandi.m@signup.example", sessions)
            assert (await thandi.get("/auth/me")).json()["name"] == "Thandi M"

    async def test_an_email_in_use_is_refused(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, OFFICE, sessions)
        row = await enrol(api)
        refused = await api.patch(f"/clients/{row['id']}", json={"email": OFFICE, "name": "Nope"})
        assert refused.status_code == 422
        assert (await api.get(f"/clients/{row['id']}")).json()["client"] == row

    async def test_a_site_can_be_corrected(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, OFFICE, sessions)
        row = await enrol(api)
        site = (await api.get(f"/clients/{row['id']}")).json()["sites"][0]
        changed = await api.patch(f"/sites/{site['id']}", json={"address": "14 Jacaranda Road"})
        assert changed.json() == {**site, "address": "14 Jacaranda Road"}

    @pytest.mark.parametrize("email", ["caretaker@bluestone.example", "farai@zds.example"])
    async def test_only_an_admin_may(self, api: AsyncClient, sessions, email: str) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, email, sessions)
        some = uuid.uuid4()
        answers = [
            await api.get("/clients/directory"),
            await api.get(f"/clients/{some}"),
            await api.patch(f"/clients/{some}", json={"name": "Mine"}),
            await api.patch(f"/sites/{some}", json={"name": "Mine"}),
            await api.post(f"/clients/{some}/messages", json=message()),
            await api.get("/mailing"),
            await api.post("/mailing", json=message()),
        ]
        assert [a.status_code for a in answers] == [403] * 7


class TestEmailing:
    async def test_one_client(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, OFFICE, sessions)
        row = await enrol(api)
        queued = await api.post(f"/clients/{row['id']}/messages", json=message())
        assert queued.status_code == 202, queued.text
        assert (queued.json()[0]["waiting"], queued.json()[0]["sent"]) == (1, 0)

        [mail] = await deliver(sessions)
        assert (mail.to, mail.subject) == (THANDI, "Holiday hours")
        assert mail.text == "We close early.\n\nZDS\n"  # what was written, nothing added
        [sent] = (await api.get(f"/clients/{row['id']}")).json()["messages"]
        assert (sent["waiting"], sent["sent"], sent["sent_by"]) == (0, 1, "ZDS Office")
        assert (await api.get("/mailing")).json() == []

    async def test_everyone_gets_their_own_spaced_out(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, OFFICE, sessions)
        await enrol(api)
        body = message()
        for _ in range(2):  # the same request again is not a second mailing
            assert (await api.post("/mailing", json=body)).status_code == 202
        assert (await api.post("/mailing", json=message(subject="Second"))).status_code == 202
        async with sessions() as session:
            gaps = await session.scalars(
                text(
                    "SELECT extract(epoch FROM available_at - lag(available_at) "
                    "OVER (ORDER BY available_at))::int FROM notification_outbox "
                    "WHERE kind = 'email.client_message'"
                )
            )
            assert list(gaps)[1:] == [30] * 5  # two mailings of three, one after the other

        mails = await deliver(sessions)
        first = [m for m in mails if m.subject == "Holiday hours"]
        assert sorted(m.to for m in first) == sorted(SEEDED | {THANDI})
        assert all("/unsubscribe?token=" in m.text for m in first)
        assert [m["sent"] for m in (await api.get("/mailing")).json()] == [3, 3]

    async def test_unsubscribing_stops_the_list_but_not_personal_email(
        self, api: AsyncClient, sessions
    ) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, OFFICE, sessions)
        row = await enrol(api)
        await api.post("/mailing", json=message())  # queued before they leave
        token = unsubscribe.issue(row["id"], make_settings())
        async with app_client() as nobody:
            bad = await nobody.post("/mailing/unsubscribe", json={"token": token + "x"})
            assert bad.status_code == 422
            for _ in range(2):
                one_click = await nobody.post(
                    f"/mailing/unsubscribe/one-click?token={token}",
                    data={"List-Unsubscribe": "One-Click"},
                )
                assert one_click.status_code == 200, one_click.text
        assert {m.to for m in await deliver(sessions)} == SEEDED
        [mailing] = (await api.get("/mailing")).json()
        assert (mailing["sent"], mailing["waiting"], mailing["failed"]) == (2, 0, 0)

        await api.post("/mailing", json=message())
        assert {m.to for m in await deliver(sessions)} == SEEDED
        await api.post(f"/clients/{row['id']}/messages", json=message())
        assert [m.to for m in await deliver(sessions)] == [THANDI]

        back = await api.patch(f"/clients/{row['id']}", json={"on_mailing_list": True})
        assert back.json()["client"]["on_mailing_list"] is True

    async def test_a_refused_address_shows_as_failed(self, api: AsyncClient, sessions) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, OFFICE, sessions)
        row = await enrol(api)
        await api.post(f"/clients/{row['id']}/messages", json=message())
        await deliver(sessions, smtplib.SMTPRecipientsRefused({THANDI: (550, b"no such user")}))
        [shown] = (await api.get(f"/clients/{row['id']}")).json()["messages"]
        assert (shown["sent"], shown["failed"]) == (0, 1)

    @pytest.mark.parametrize(
        "bad", [{"subject": "Hi\nBcc: all@x.com"}, {"subject": " "}, {"body": "  "}]
    )
    async def test_a_bad_message_is_refused(
        self, api: AsyncClient, sessions, bad: dict[str, Any]
    ) -> None:  # type: ignore[no-untyped-def]
        await sign_in(api, OFFICE, sessions)
        assert (await api.post("/mailing", json=message(**bad))).status_code == 422
