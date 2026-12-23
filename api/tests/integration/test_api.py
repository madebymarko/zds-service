"""The required integration suite, driven through the HTTP API.

These are the outcomes the build spec names, under Revision 2's rules. They run
against a real database and the real app, through real sign-in.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import date
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from zds.auth import otp
from zds.config import Settings, get_settings
from zds.main import create_app

pytestmark = pytest.mark.usefixtures("clean_faults")

# https so httpx will send the Secure session cookie; ASGITransport does no TLS.
BASE_URL = "https://testserver"


def make_settings(**overrides: Any) -> Settings:
    return Settings(
        database_url=__import__("os").environ["DATABASE_URL"],
        session_secret="test-secret",
        anthropic_api_key=None,
        email_driver="console",
        otp_requests_per_email_per_hour=100,
        otp_requests_per_ip_per_hour=500,
        **overrides,
    )


@pytest_asyncio.fixture
async def api(engine) -> AsyncIterator[AsyncClient]:  # type: ignore[no-untyped-def]
    app = create_app()
    settings = make_settings()
    app.dependency_overrides[get_settings] = lambda: settings
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BASE_URL) as client:
        client.zds_settings = settings  # type: ignore[attr-defined]
        yield client


async def sign_in(api: AsyncClient, email: str, sessions) -> None:  # type: ignore[no-untyped-def]
    """Sign in for real: request a code, read it, verify it, keep the cookie."""
    settings = api.zds_settings  # type: ignore[attr-defined]
    async with sessions() as session:
        issued = await otp.request_code(session, email=email, settings=settings, ip="127.0.0.1")
    assert issued.code is not None, f"no code issued for {email}"

    response = await api.post("/auth/verify", json={"email": email, "code": issued.code})
    assert response.status_code == 200, response.text
    assert api.cookies.get("zds_session"), "no session cookie was set"


async def installation_for(sessions, client_name: str, *, recent: bool) -> uuid.UUID:  # type: ignore[no-untyped-def]
    """A gate installation at a site inside or outside the warranty window."""
    async with sessions() as session:
        row = (
            await session.execute(
                text(
                    "SELECT i.id FROM installations i "
                    "JOIN sites s ON s.id = i.site_id "
                    "JOIN clients c ON c.id = s.client_id "
                    "WHERE c.name = :name "
                    "  AND (current_date - s.installed_on <= 30) = :recent "
                    "ORDER BY i.kind LIMIT 1"
                ),
                {"name": client_name, "recent": recent},
            )
        ).first()
    assert row is not None, f"no {'recent' if recent else 'old'} installation for {client_name}"
    return row[0]


def app_client() -> AsyncClient:
    app = create_app()
    settings = make_settings()
    app.dependency_overrides[get_settings] = lambda: settings
    client = AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL)
    client.zds_settings = settings  # type: ignore[attr-defined]
    return client


async def log_fault(
    api: AsyncClient, installation_id: uuid.UUID, description: str
) -> dict[str, Any]:
    """What the client's app does: fetch the notice, show it, log with it."""
    notice = (await api.get("/faults/charge-notice")).json()
    logged = await api.post(
        "/faults",
        json={
            "installation_id": str(installation_id),
            "description": description,
            "charge_notice_text": notice["text"],
        },
    )
    assert logged.status_code == 201, logged.text
    return logged.json()


async def email_of(sessions, user_id: str) -> str:  # type: ignore[no-untyped-def]
    async with sessions() as session:
        email = await session.scalar(
            text("SELECT email FROM users WHERE id = :id"), {"id": user_id}
        )
    assert email
    return str(email)


async def drive_to_in_progress(
    sessions,  # type: ignore[no-untyped-def]
    *,
    installation_id: uuid.UUID,
) -> tuple[uuid.UUID, str]:
    """Log (which assigns it) and start. Returns the fault and the technician."""
    async with app_client() as client:
        await sign_in(client, "caretaker@bluestone.example", sessions)
        fault = await log_fault(client, installation_id, "The gate will not open.")
        assert fault["state"] == "assigned", "logging must assign"
        technician = await email_of(sessions, fault["assigned_to"])

        client.cookies.clear()
        await sign_in(client, technician, sessions)
        started = await client.post(f"/faults/{fault['id']}/start")
        assert started.status_code == 200, started.text

    return uuid.UUID(fault["id"]), technician


def close_body(
    *,
    call_out: int = 45_000,
    parts: list[tuple[str, int]] | None = None,
    warranty_applied: bool = False,
    reason: str | None = None,
    minutes: int = 50,
) -> dict[str, Any]:
    """What the technician's close form submits."""
    return {
        "found": "Gate motor capacitor had failed; the gate hummed but did not move.",
        "resolution": "Replaced the capacitor and tested the gate through ten cycles.",
        "minutes_spent": minutes,
        "invoice": {
            "call_out": call_out,
            "parts": [{"description": d, "amount": a} for d, a in parts or []],
            "warranty_applied": warranty_applied,
            "reason": reason,
        },
    }


async def close_and_invoice(  # type: ignore[no-untyped-def]
    sessions, fault_id: uuid.UUID, technician: str, body: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The technician closes the job with their report and invoice; the invoice comes back."""
    async with app_client() as client:
        await sign_in(client, technician, sessions)
        closed = await client.post(f"/faults/{fault_id}/close", json=body or close_body())
        assert closed.status_code == 201, closed.text
        return closed.json()


async def closed_fault(sessions, **body: Any) -> tuple[uuid.UUID, str, dict[str, Any]]:  # type: ignore[no-untyped-def]
    installation_id = await installation_for(sessions, "Bluestone Estate", recent=False)
    fault_id, tech = await drive_to_in_progress(sessions, installation_id=installation_id)
    invoice = await close_and_invoice(sessions, fault_id, tech, close_body(**body))
    return fault_id, tech, invoice


class TestTheTechniciansInvoice:
    """Revision 2, rule 2: the invoice is what the technician wrote."""

    async def test_closing_writes_the_report_and_the_invoice_lines(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        fault_id, _tech, invoice = await closed_fault(
            sessions, parts=[("Gate motor capacitor", 12_500), ("Remote battery", 1_500)]
        )
        assert invoice["call_out_amount"] == 45_000
        assert invoice["parts_amount"] == 14_000
        assert invoice["total"] == 59_000
        assert invoice["currency"] == "USD"
        assert invoice["warranty_applied"] is False
        assert invoice["reason_text"], "the reason text is never empty"
        assert invoice["written_by"]

        await sign_in(api, "caretaker@bluestone.example", sessions)
        document = (await api.get(f"/invoices/{invoice['id']}")).json()
        assert [(line["kind"], line["amount"]) for line in document["lines"]] == [
            ("call_out", 45_000),
            ("part", 12_500),
            ("part", 1_500),
        ]
        assert document["report"]["minutes_spent"] == 50
        assert "capacitor" in document["report"]["resolution"]
        assert document["written_by_name"]
        assert document["client_name"] == "Bluestone Estate"
        assert document["expected_call_out"] == 45_000

        report = (await api.get(f"/faults/{fault_id}/report")).json()
        assert report["found"].startswith("Gate motor capacitor")

    async def test_the_admin_is_told_the_total(self, sessions, seeded) -> None:
        fault_id, _tech, _invoice = await closed_fault(sessions, parts=[("Capacitor", 12_500)])
        async with sessions() as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT o.kind, o.payload->>'total' FROM notification_outbox o "
                        "JOIN users u ON u.id = o.target_user_id "
                        "WHERE o.payload->>'fault_id' = :id AND u.role = 'office'"
                    ),
                    {"id": str(fault_id)},
                )
            ).all()
        assert ("job.closed", "USD 575.00") in rows

    async def test_closing_without_a_report_is_refused(self, sessions, seeded) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=False)
        fault_id, tech = await drive_to_in_progress(sessions, installation_id=installation_id)
        body = close_body()
        del body["found"]
        async with app_client() as client:
            await sign_in(client, tech, sessions)
            refused = await client.post(f"/faults/{fault_id}/close", json=body)
            assert refused.status_code == 422, refused.text
            no_invoice = await client.post(
                f"/faults/{fault_id}/close", json={k: v for k, v in body.items() if k != "invoice"}
            )
            assert no_invoice.status_code == 422, no_invoice.text
            state = (await client.get(f"/faults/{fault_id}")).json()["state"]
        assert state == "in_progress"

    async def test_warranty_needs_a_reason(self, sessions, seeded) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        fault_id, tech = await drive_to_in_progress(sessions, installation_id=installation_id)
        async with app_client() as client:
            await sign_in(client, tech, sessions)
            refused = await client.post(
                f"/faults/{fault_id}/close", json=close_body(call_out=0, warranty_applied=True)
            )
            assert refused.status_code == 422, refused.text
            assert "warranty" in refused.json()["detail"]

        invoice = await close_and_invoice(
            sessions,
            fault_id,
            tech,
            close_body(
                call_out=0, warranty_applied=True, reason="Installed three weeks ago; our wiring."
            ),
        )
        assert invoice["total"] == 0
        assert invoice["warranty_applied"] is True
        assert invoice["reason_text"] == "Installed three weeks ago; our wiring."

    async def test_a_call_out_other_than_standard_needs_a_reason(self, sessions, seeded) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=False)
        fault_id, tech = await drive_to_in_progress(sessions, installation_id=installation_id)
        async with app_client() as client:
            await sign_in(client, tech, sessions)
            refused = await client.post(
                f"/faults/{fault_id}/close", json=close_body(call_out=30_000)
            )
            assert refused.status_code == 422, refused.text
            assert "USD 450.00" in refused.json()["detail"]

    async def test_the_close_form_starts_from_the_standard_rate(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=False)
        fault_id, tech = await drive_to_in_progress(sessions, installation_id=installation_id)
        await sign_in(api, tech, sessions)
        draft = (await api.get(f"/faults/{fault_id}/close-draft")).json()
        assert draft == {
            "call_out": 45_000,
            "standard_rate": 45_000,
            "currency": "USD",
            "reopened": False,
            "minutes_since_start": 0,
        }

    async def test_two_concurrent_closes_make_one_invoice(self, sessions, seeded) -> None:
        import asyncio

        installation_id = await installation_for(sessions, "Bluestone Estate", recent=False)
        fault_id, tech = await drive_to_in_progress(sessions, installation_id=installation_id)

        # Sign in one at a time: a new code replaces the last, so concurrent
        # sign-ins as one person would race each other, not the close.
        clients = [app_client(), app_client()]
        for client in clients:
            await sign_in(client, tech, sessions)

        async def attempt(client: AsyncClient) -> int:
            response = await client.post(f"/faults/{fault_id}/close", json=close_body())
            return response.status_code

        outcomes = sorted(await asyncio.gather(*(attempt(c) for c in clients)))
        for client in clients:
            await client.aclose()
        assert outcomes[0] == 201 and outcomes[1] != 201, outcomes
        async with sessions() as session:
            invoices = await session.scalar(
                text("SELECT count(*) FROM invoices WHERE fault_id = :id"), {"id": fault_id}
            )
            reports = await session.scalar(
                text("SELECT count(*) FROM fault_reports WHERE fault_id = :id"), {"id": fault_id}
            )
            closes = await session.scalar(
                text(
                    "SELECT count(*) FROM fault_transitions "
                    "WHERE fault_id = :id AND to_state = 'closed'"
                ),
                {"id": fault_id},
            )
        assert (invoices, reports, closes) == (1, 1, 1)


class TestVoidAndReissue:
    async def test_an_issued_invoice_cannot_be_edited(self, sessions, seeded) -> None:
        """Not through the API (there is no route), and not in the database either."""
        from sqlalchemy.exc import DBAPIError

        _fault_id, _tech, invoice = await closed_fault(sessions)
        async with sessions() as session:
            with pytest.raises(DBAPIError, match="Void it and reissue"):
                await session.execute(
                    text("UPDATE invoices SET total = 1 WHERE id = :id"), {"id": invoice["id"]}
                )
            await session.rollback()
            with pytest.raises(DBAPIError, match="cannot be edited"):
                await session.execute(
                    text("UPDATE invoice_lines SET amount = 1 WHERE invoice_id = :id"),
                    {"id": invoice["id"]},
                )

    async def test_void_and_reissue_keeps_both(self, api: AsyncClient, sessions, seeded) -> None:
        fault_id, _tech, original = await closed_fault(sessions, parts=[("Capacitor", 12_500)])

        await sign_in(api, "office@zds.example", sessions)
        reissued = await api.post(
            f"/invoices/{original['id']}/reissue",
            json={
                "void_reason": "The capacitor was supplied by the client.",
                "invoice": {"call_out": 45_000, "parts": []},
            },
        )
        assert reissued.status_code == 201, reissued.text
        new = reissued.json()
        assert new["total"] == 45_000
        assert new["replaces_id"] == original["id"]

        live = (await api.get(f"/faults/{fault_id}/invoice")).json()
        assert live["id"] == new["id"]
        old = (await api.get(f"/invoices/{original['id']}")).json()
        assert old["voided_at"] is not None
        assert old["void_reason"] == "The capacitor was supplied by the client."
        assert old["replaced_by_id"] == new["id"]
        assert old["total"] == 57_500, "the voided invoice is kept as it was"

        again = await api.post(
            f"/invoices/{original['id']}/reissue",
            json={"void_reason": "Twice.", "invoice": {"call_out": 45_000}},
        )
        assert again.status_code == 422, again.text

        async with sessions() as session:
            kinds = set(
                (
                    await session.scalars(
                        text(
                            "SELECT kind FROM notification_outbox "
                            "WHERE payload->>'invoice_id' = :id"
                        ),
                        {"id": new["id"]},
                    )
                ).all()
            )
        assert {"invoice.reissued", "invoice.voided"} <= kinds

    async def test_only_the_admin_reissues(self, api: AsyncClient, sessions, seeded) -> None:
        _fault_id, tech, original = await closed_fault(sessions)
        await sign_in(api, tech, sessions)
        refused = await api.post(
            f"/invoices/{original['id']}/reissue",
            json={"void_reason": "I made a mistake.", "invoice": {"call_out": 0}},
        )
        assert refused.status_code == 403, refused.text

    async def test_a_paid_invoice_is_not_voided(self, api: AsyncClient, sessions, seeded) -> None:
        _fault_id, _tech, original = await closed_fault(sessions)
        await sign_in(api, "office@zds.example", sessions)
        paid = await api.post(f"/invoices/{original['id']}/paid")
        assert paid.status_code == 200, paid.text
        refused = await api.post(
            f"/invoices/{original['id']}/reissue",
            json={"void_reason": "Wrong amount.", "invoice": {"call_out": 45_000}},
        )
        assert refused.status_code == 422, refused.text
        assert "paid" in refused.json()["detail"]


class TestInvoiceScoping:
    async def test_another_client_cannot_open_the_invoice(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        _fault_id, _tech, invoice = await closed_fault(sessions)
        await sign_in(api, "ops@acme.example", sessions)
        assert (await api.get(f"/invoices/{invoice['id']}")).status_code == 404
        assert (await api.get("/invoices")).json() == []

    async def test_the_technician_who_wrote_it_can_open_it(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        _fault_id, tech, invoice = await closed_fault(sessions)
        await sign_in(api, tech, sessions)
        assert (await api.get(f"/invoices/{invoice['id']}")).status_code == 200


class TestChargeNotice:
    """Revision 2, rule 1: no fault is logged without the charge notice."""

    async def test_the_notice_names_the_standard_rate_and_parts(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        await sign_in(api, "caretaker@bluestone.example", sessions)
        notice = (await api.get("/faults/charge-notice")).json()
        assert notice["call_out_fee"] == 45_000
        assert notice["currency"] == "USD"
        assert "USD 450.00" in notice["text"]
        assert "spare parts" in notice["text"]

    async def test_logging_without_the_notice_is_refused(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        await sign_in(api, "caretaker@bluestone.example", sessions)
        refused = await api.post(
            "/faults",
            json={"installation_id": str(installation_id), "description": "Gate stuck."},
        )
        assert refused.status_code == 422, refused.text

    async def test_logging_with_a_notice_nobody_was_shown_is_refused(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        await sign_in(api, "caretaker@bluestone.example", sessions)
        refused = await api.post(
            "/faults",
            json={
                "installation_id": str(installation_id),
                "description": "Gate stuck.",
                "charge_notice_text": "It is free.",
            },
        )
        assert refused.status_code in (400, 409, 422), refused.text
        assert "charge notice has changed" in refused.json()["detail"]

    async def test_a_fee_change_after_the_notice_was_shown_makes_the_client_look_again(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        await sign_in(api, "caretaker@bluestone.example", sessions)
        shown = (await api.get("/faults/charge-notice")).json()["text"]

        async with sessions() as session:
            await session.execute(
                text(
                    "INSERT INTO fee_schedules (version, effective_from, call_out_fee, currency) "
                    "VALUES (2, :today, 99000, 'USD')"
                ),
                {"today": date.today()},
            )
            await session.commit()
        try:
            refused = await api.post(
                "/faults",
                json={
                    "installation_id": str(installation_id),
                    "description": "Gate stuck.",
                    "charge_notice_text": shown,
                },
            )
            assert refused.status_code in (400, 409, 422), refused.text
            fresh = (await api.get("/faults/charge-notice")).json()
            assert "USD 990.00" in fresh["text"]
        finally:
            # fee_schedules is append-only; drop the test row with the trigger off.
            trigger = "fee_schedules_no_update_or_delete"
            async with sessions() as session:
                await session.execute(text(f"ALTER TABLE fee_schedules DISABLE TRIGGER {trigger}"))
                await session.execute(text("DELETE FROM fee_schedules WHERE version = 2"))
                await session.execute(text(f"ALTER TABLE fee_schedules ENABLE TRIGGER {trigger}"))
                await session.commit()

    async def test_the_logged_fault_records_what_was_shown_and_is_assigned(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        await sign_in(api, "caretaker@bluestone.example", sessions)
        notice = (await api.get("/faults/charge-notice")).json()["text"]
        fault = await log_fault(api, installation_id, "Gate stuck.")

        assert fault["charge_notice_text"] == notice
        assert fault["state"] == "assigned"
        assert fault["assigned_to"] is not None
        detail = (await api.get(f"/faults/{fault['id']}")).json()
        assert [t["to_state"] for t in detail["transitions"]] == ["reported", "assigned"]
        assert detail["transitions"][1]["actor_role"] == "system"


class TestClosing:
    async def test_a_client_cannot_close_their_own_fault(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        fault_id, _tech = await drive_to_in_progress(sessions, installation_id=installation_id)
        await sign_in(api, "caretaker@bluestone.example", sessions)
        refused = await api.post(f"/faults/{fault_id}/close", json=close_body())
        assert refused.status_code == 403, refused.text

    async def test_the_admin_does_not_close_jobs_any_more(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        fault_id, _tech = await drive_to_in_progress(sessions, installation_id=installation_id)
        await sign_in(api, "office@zds.example", sessions)
        refused = await api.post(f"/faults/{fault_id}/close", json=close_body())
        assert refused.status_code == 403, refused.text

    async def test_a_fault_is_invoiced_once(self, sessions, seeded) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=False)
        fault_id, tech = await drive_to_in_progress(sessions, installation_id=installation_id)
        await close_and_invoice(sessions, fault_id, tech)
        async with app_client() as client:
            await sign_in(client, tech, sessions)
            second = await client.post(f"/faults/{fault_id}/close", json=close_body())
        assert second.status_code in (400, 409, 422), second.text


class TestAssignmentOverride:
    async def test_the_admin_overrides_through_the_api(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        await sign_in(api, "caretaker@bluestone.example", sessions)
        fault = await log_fault(api, installation_id, "Gate stuck.")
        first = fault["assigned_to"]

        api.cookies.clear()
        await sign_in(api, "office@zds.example", sessions)
        candidates = (await api.get(f"/faults/{fault['id']}/technicians")).json()
        other = next(c["id"] for c in candidates if c["id"] != first)
        moved = await api.post(
            f"/faults/{fault['id']}/assign", json={"technician_id": other, "reason": "closer"}
        )
        assert moved.status_code == 200, moved.text
        assert moved.json()["assigned_to"] == other

        # The first technician has lost it, and a guessed id is now a 404 for them.
        api.cookies.clear()
        await sign_in(api, await email_of(sessions, first), sessions)
        assert (await api.get(f"/faults/{fault['id']}")).status_code == 404


class TestScoping:
    async def test_another_clients_fault_id_returns_404(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        """Not 403, and not someone else's data."""
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        await sign_in(api, "caretaker@bluestone.example", sessions)
        fault = await log_fault(api, installation_id, "Gate stuck.")

        api.cookies.clear()
        await sign_in(api, "ops@acme.example", sessions)
        response = await api.get(f"/faults/{fault['id']}")
        assert response.status_code == 404, response.text

    async def test_a_technician_requesting_someone_elses_fault_gets_404(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        await sign_in(api, "caretaker@bluestone.example", sessions)
        fault = await log_fault(api, installation_id, "Gate stuck.")
        assigned = await email_of(sessions, fault["assigned_to"])
        other = next(e for e in ("tendai@zds.example", "farai@zds.example") if e != assigned)

        api.cookies.clear()
        await sign_in(api, other, sessions)
        response = await api.get(f"/faults/{fault['id']}")
        assert response.status_code == 404, response.text

    async def test_a_guessed_fault_id_returns_404(self, api: AsyncClient, sessions, seeded) -> None:
        await sign_in(api, "caretaker@bluestone.example", sessions)
        response = await api.get(f"/faults/{uuid.uuid4()}")
        assert response.status_code == 404

    async def test_signed_out_callers_get_401(self, api: AsyncClient, seeded) -> None:
        assert (await api.get("/faults")).status_code == 401


class TestReopening:
    async def _closed(self, sessions) -> uuid.UUID:  # type: ignore[no-untyped-def]
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=False)
        fault_id, tech = await drive_to_in_progress(sessions, installation_id=installation_id)
        invoice = await close_and_invoice(sessions, fault_id, tech)
        assert invoice["call_out_amount"] == 45_000
        return fault_id

    async def test_a_reopened_fault_carries_no_second_call_out_fee(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        parent_id = await self._closed(sessions)

        await sign_in(api, "caretaker@bluestone.example", sessions)
        notice = (await api.get("/faults/charge-notice?repeat_visit=true")).json()["text"]
        assert "no second call-out" in notice
        reopened = await api.post(
            f"/faults/{parent_id}/reopen",
            json={"description": "It is doing the same thing again.", "charge_notice_text": notice},
        )
        assert reopened.status_code == 201, reopened.text
        child = reopened.json()
        assert child["parent_call_out_waived"] is True
        assert child["reopened_from"] == str(parent_id)
        assert child["state"] == "assigned", "a reopened fault is assigned like any other"
        assert child["charge_notice_text"] == notice

        # The technician's form starts the child's call-out at 0, and closing
        # at 0 needs no reason.
        technician = await email_of(sessions, child["assigned_to"])
        api.cookies.clear()
        await sign_in(api, technician, sessions)
        assert (await api.post(f"/faults/{child['id']}/start")).status_code == 200
        draft = (await api.get(f"/faults/{child['id']}/close-draft")).json()
        assert draft["call_out"] == 0
        assert draft["reopened"] is True
        closed = await api.post(
            f"/faults/{child['id']}/close",
            json=close_body(call_out=0, parts=[("Gate motor capacitor", 12_500)]),
        )
        assert closed.status_code == 201, closed.text
        assert closed.json()["total"] == 12_500, "parts on a return visit are still charged"

    async def test_reopening_needs_the_return_visit_notice(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        parent_id = await self._closed(sessions)
        await sign_in(api, "caretaker@bluestone.example", sessions)
        ordinary = (await api.get("/faults/charge-notice")).json()["text"]
        refused = await api.post(
            f"/faults/{parent_id}/reopen",
            json={"description": "Again.", "charge_notice_text": ordinary},
        )
        assert refused.status_code in (400, 409, 422), refused.text

    async def test_the_parent_cannot_be_worked_again_after_it_is_reopened(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        """The child carries the work. The parent is finished."""
        parent_id = await self._closed(sessions)

        await sign_in(api, "caretaker@bluestone.example", sessions)
        notice = (await api.get("/faults/charge-notice?repeat_visit=true")).json()["text"]
        reopened = await api.post(
            f"/faults/{parent_id}/reopen",
            json={"description": "Again.", "charge_notice_text": notice},
        )
        assert reopened.status_code == 201, reopened.text

        api.cookies.clear()
        await sign_in(api, "office@zds.example", sessions)
        refused = await api.post(f"/faults/{parent_id}/assign", json={})
        assert refused.status_code == 409, refused.text
        assert refused.json()["error"] == "IllegalTransition"


async def return_notice(api: AsyncClient) -> str:
    return (await api.get("/faults/charge-notice?repeat_visit=true")).json()["text"]


class TestFeedback:
    """Revision 2, R2.7: was it fixed, a rating, a comment; all of it to the admin."""

    async def test_yes_records_the_rating_and_tells_the_admin(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        fault_id, _tech, _invoice = await closed_fault(sessions)
        await sign_in(api, "caretaker@bluestone.example", sessions)
        given = await api.post(
            f"/faults/{fault_id}/feedback",
            json={"resolved": True, "rating": 5, "comment": "Quick and tidy."},
        )
        assert given.status_code == 201, given.text
        assert given.json()["child_fault_id"] is None

        shown = (await api.get(f"/faults/{fault_id}/feedback")).json()
        assert (shown["resolved"], shown["rating"], shown["comment"]) == (
            True,
            5,
            "Quick and tidy.",
        )
        async with sessions() as session:
            kinds = (
                await session.scalars(
                    text(
                        "SELECT o.kind FROM notification_outbox o "
                        "JOIN users u ON u.id = o.target_user_id "
                        "WHERE u.role = 'office' AND o.payload->>'fault_id' = :id"
                    ),
                    {"id": str(fault_id)},
                )
            ).all()
        assert "feedback.received" in kinds

    async def test_the_same_job_is_rated_once(self, api: AsyncClient, sessions, seeded) -> None:
        fault_id, _tech, _invoice = await closed_fault(sessions)
        await sign_in(api, "caretaker@bluestone.example", sessions)
        body = {"resolved": True, "rating": 4}
        assert (await api.post(f"/faults/{fault_id}/feedback", json=body)).status_code == 201
        again = await api.post(f"/faults/{fault_id}/feedback", json=body)
        assert again.status_code == 422, again.text
        assert "already" in again.json()["detail"]

    async def test_another_client_cannot_rate_the_fault(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        fault_id, _tech, _invoice = await closed_fault(sessions)
        await sign_in(api, "ops@acme.example", sessions)
        refused = await api.post(
            f"/faults/{fault_id}/feedback", json={"resolved": True, "rating": 1}
        )
        assert refused.status_code == 404, refused.text

    async def test_only_a_closed_job_is_rated(self, api: AsyncClient, sessions, seeded) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=False)
        fault_id, _tech = await drive_to_in_progress(sessions, installation_id=installation_id)
        await sign_in(api, "caretaker@bluestone.example", sessions)
        refused = await api.post(
            f"/faults/{fault_id}/feedback", json={"resolved": True, "rating": 3}
        )
        assert refused.status_code == 422, refused.text

    async def test_the_technician_does_not_rate_their_own_work(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        fault_id, tech, _invoice = await closed_fault(sessions)
        await sign_in(api, tech, sessions)
        refused = await api.post(
            f"/faults/{fault_id}/feedback", json={"resolved": True, "rating": 5}
        )
        assert refused.status_code == 403, refused.text

    async def test_no_reopens_it_with_the_call_out_at_zero(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        fault_id, _tech, _invoice = await closed_fault(sessions)
        await sign_in(api, "caretaker@bluestone.example", sessions)
        given = await api.post(
            f"/faults/{fault_id}/feedback",
            json={
                "resolved": False,
                "rating": 2,
                "comment": "Same problem by evening.",
                "still_wrong": "The gate hums again and does not open.",
                "charge_notice_text": await return_notice(api),
            },
        )
        assert given.status_code == 201, given.text
        child_id = given.json()["child_fault_id"]
        assert child_id

        parent = (await api.get(f"/faults/{fault_id}")).json()
        assert parent["state"] == "reopened"
        child = (await api.get(f"/faults/{child_id}")).json()
        assert child["state"] == "assigned"
        assert child["parent_call_out_waived"] is True
        assert child["description"] == "The gate hums again and does not open."

        technician = await email_of(sessions, child["assigned_to"])
        api.cookies.clear()
        await sign_in(api, technician, sessions)
        assert (await api.post(f"/faults/{child_id}/start")).status_code == 200
        assert (await api.get(f"/faults/{child_id}/close-draft")).json()["call_out"] == 0

        async with sessions() as session:
            kinds = (
                await session.scalars(
                    text(
                        "SELECT o.kind FROM notification_outbox o "
                        "JOIN users u ON u.id = o.target_user_id "
                        "WHERE u.role = 'office' AND o.payload->>'fault_id' = :id"
                    ),
                    {"id": str(fault_id)},
                )
            ).all()
        assert {"fault.reopened", "feedback.received"} <= set(kinds)

    async def test_no_needs_the_return_visit_notice(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        fault_id, _tech, _invoice = await closed_fault(sessions)
        await sign_in(api, "caretaker@bluestone.example", sessions)
        missing = await api.post(
            f"/faults/{fault_id}/feedback",
            json={"resolved": False, "rating": 1, "still_wrong": "Still broken."},
        )
        assert missing.status_code == 422, missing.text
        wrong = await api.post(
            f"/faults/{fault_id}/feedback",
            json={
                "resolved": False,
                "rating": 1,
                "still_wrong": "Still broken.",
                "charge_notice_text": (await api.get("/faults/charge-notice")).json()["text"],
            },
        )
        assert wrong.status_code == 422, wrong.text
        assert (await api.get(f"/faults/{fault_id}")).json()["state"] == "closed"

    async def test_two_answers_at_once_reopen_once(self, sessions, seeded) -> None:
        import asyncio

        fault_id, _tech, _invoice = await closed_fault(sessions)

        clients = [app_client() for _ in range(3)]
        for client in clients:
            await sign_in(client, "caretaker@bluestone.example", sessions)
        notice = await return_notice(clients[0])

        async def answer(client: AsyncClient, resolved: bool) -> int:
            body: dict[str, Any] = {"resolved": resolved, "rating": 2}
            if not resolved:
                body["still_wrong"] = "Not working."
                body["charge_notice_text"] = notice
            return (await client.post(f"/faults/{fault_id}/feedback", json=body)).status_code

        outcomes = await asyncio.gather(
            answer(clients[0], False), answer(clients[1], False), answer(clients[2], True)
        )
        for client in clients:
            await client.aclose()
        assert outcomes.count(201) == 1, outcomes
        async with sessions() as session:
            children = await session.scalar(
                text("SELECT count(*) FROM faults WHERE reopened_from = :id"), {"id": fault_id}
            )
            rows = await session.scalar(
                text("SELECT count(*) FROM feedback WHERE subject_id = :id"), {"id": fault_id}
            )
        assert rows == 1
        assert children in (0, 1)

    async def test_the_admin_list_filters_and_averages(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        ratings = []
        for rating in (5, 3):
            fault_id, _tech, _invoice = await closed_fault(sessions)
            async with app_client() as client:
                await sign_in(client, "caretaker@bluestone.example", sessions)
                given = await client.post(
                    f"/faults/{fault_id}/feedback", json={"resolved": True, "rating": rating}
                )
                assert given.status_code == 201, given.text
            ratings.append(rating)

        await sign_in(api, "office@zds.example", sessions)
        everything = (await api.get("/feedback")).json()
        assert everything["count"] == 2
        assert everything["average_rating"] == 4.0
        assert everything["items"][0]["client_name"] == "Bluestone Estate"
        technician_id = everything["items"][0]["technician_id"]
        assert technician_id

        mine = (await api.get(f"/feedback?technician_id={technician_id}")).json()
        assert all(i["technician_id"] == technician_id for i in mine["items"])
        assert (await api.get("/feedback?system_kind=cctv")).json()["count"] == sum(
            1 for i in everything["items"] if i["system_kind"] == "cctv"
        )

    async def test_clients_and_technicians_cannot_list_feedback(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        await sign_in(api, "caretaker@bluestone.example", sessions)
        assert (await api.get("/feedback")).status_code == 403


class TestChatWithoutAKey:
    """The app must work with no ANTHROPIC_API_KEY. This is a first-class path."""

    async def test_status_reports_unavailable(self, api: AsyncClient, sessions, seeded) -> None:
        await sign_in(api, "caretaker@bluestone.example", sessions)
        response = await api.get("/chat/status")
        assert response.status_code == 200
        assert response.json()["available"] is False
        # It must say what happens instead, and the promise that still holds:
        # the client sees what a visit may cost before logging.
        assert "may cost" in response.json()["message"]

    async def test_classify_routes_to_the_office_instead_of_failing(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        await sign_in(api, "caretaker@bluestone.example", sessions)

        response = await api.post(
            "/chat/classify",
            json={
                "installation_id": str(installation_id),
                "history": [{"role": "user", "content": "The gate will not open at all."}],
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["routed_to_office"] is True
        assert body["classification"] is None
        assert "The gate will not open at all." in body["summary"]

    async def test_a_fault_can_still_be_logged_and_assigned(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        """No key, no dead end: the notice comes from the fee schedule, not the model."""
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        await sign_in(api, "caretaker@bluestone.example", sessions)
        fault = await log_fault(api, installation_id, "Gate will not open.")
        assert fault["classification"] is None
        assert fault["state"] == "assigned"
