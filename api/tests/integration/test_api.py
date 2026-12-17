"""Phase 4: the required integration suite, driven through the HTTP API.

These are the outcomes the build spec names. They run against a real database
and the real app, through real sign-in.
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


async def drive_to_resolved(
    sessions,  # type: ignore[no-untyped-def]
    *,
    installation_id: uuid.UUID,
    parts: list[tuple[str, int]],
) -> uuid.UUID:
    """Report (which prices it), accept, assign, start, log parts, resolve.

    Returns the fault id. There is no office quoting step: reporting ends with
    the charge, so the client accepts the quote that came back with the report.
    """
    app = create_app()
    settings = make_settings()
    app.dependency_overrides[get_settings] = lambda: settings
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url=BASE_URL) as client:
        client.zds_settings = settings  # type: ignore[attr-defined]

        await sign_in(client, "caretaker@bluestone.example", sessions)
        reported = await client.post(
            "/faults",
            json={
                "installation_id": str(installation_id),
                "description": "The gate will not open.",
            },
        )
        assert reported.status_code == 201, reported.text
        fault_id = reported.json()["id"]
        assert reported.json()["quote"] is not None, "reporting must come back priced"

        accepted = await client.post(f"/faults/{fault_id}/quote/accept")
        assert accepted.status_code == 200, accepted.text

        client.cookies.clear()
        await sign_in(client, "office@zds.example", sessions)
        assigned = await client.post(f"/faults/{fault_id}/assign", json={"technician_id": None})
        assert assigned.status_code == 200, assigned.text
        technician_id = assigned.json()["assigned_to"]

        async with sessions() as session:
            email = await session.scalar(
                text("SELECT email FROM users WHERE id = :id"), {"id": technician_id}
            )

        client.cookies.clear()
        await sign_in(client, email, sessions)
        started = await client.post(f"/faults/{fault_id}/start")
        assert started.status_code == 200, started.text

        for description, cost in parts:
            logged = await client.post(
                f"/faults/{fault_id}/parts",
                json={"description": description, "part_cost": cost},
            )
            assert logged.status_code == 201, logged.text

        resolved = await client.post(f"/faults/{fault_id}/resolve", json={"reason": "done"})
        assert resolved.status_code == 200, resolved.text

    return uuid.UUID(fault_id)


async def close_and_invoice(sessions, fault_id: uuid.UUID) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    app = create_app()
    settings = make_settings()
    app.dependency_overrides[get_settings] = lambda: settings
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
        client.zds_settings = settings  # type: ignore[attr-defined]
        await sign_in(client, "office@zds.example", sessions)
        closed = await client.post(f"/faults/{fault_id}/close")
        assert closed.status_code == 201, closed.text
        return closed.json()


class TestWarrantyOutcomes:
    async def test_recent_install_no_parts_costs_nothing(self, sessions, seeded) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        fault_id = await drive_to_resolved(sessions, installation_id=installation_id, parts=[])
        invoice = await close_and_invoice(sessions, fault_id)

        assert invoice["total"] == 0
        assert invoice["call_out_amount"] == 0
        assert invoice["warranty_applied"] is True
        assert "Covered by workmanship warranty" in invoice["reason_text"]
        assert "30-day window" in invoice["reason_text"]
        assert "no parts were replaced" in invoice["reason_text"]

    async def test_recent_install_one_part_is_charged_in_full(self, sessions, seeded) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        fault_id = await drive_to_resolved(
            sessions, installation_id=installation_id, parts=[("Gate motor capacitor", 12_500)]
        )
        invoice = await close_and_invoice(sessions, fault_id)

        assert invoice["call_out_amount"] == 45_000
        assert invoice["parts_amount"] == 12_500
        assert invoice["total"] == 57_500
        assert invoice["warranty_applied"] is False
        assert "equipment failure rather than workmanship" in invoice["reason_text"]
        assert "1 part(s) were replaced" in invoice["reason_text"]

    async def test_old_install_is_charged(self, sessions, seeded) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=False)
        fault_id = await drive_to_resolved(sessions, installation_id=installation_id, parts=[])
        invoice = await close_and_invoice(sessions, fault_id)

        assert invoice["call_out_amount"] == 45_000
        assert invoice["total"] == 45_000
        assert invoice["warranty_applied"] is False
        assert "outside the 30-day window" in invoice["reason_text"]


class TestDispatchGate:
    async def test_dispatch_is_unreachable_without_client_acceptance(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)

        await sign_in(api, "caretaker@bluestone.example", sessions)
        reported = await api.post(
            "/faults",
            json={"installation_id": str(installation_id), "description": "Gate stuck."},
        )
        fault_id = reported.json()["id"]
        # Reporting priced it, which is as far as it gets on its own.
        assert reported.json()["state"] == "quoted"

        api.cookies.clear()
        await sign_in(api, "office@zds.example", sessions)

        # The client never agreed the charge, so there is nobody to assign it to.
        refused = await api.post(f"/faults/{fault_id}/assign", json={"technician_id": None})
        assert refused.status_code == 409, refused.text
        assert refused.json()["error"] == "IllegalTransition"

    async def test_a_client_cannot_close_their_own_fault(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        fault_id = await drive_to_resolved(sessions, installation_id=installation_id, parts=[])

        await sign_in(api, "caretaker@bluestone.example", sessions)
        refused = await api.post(f"/faults/{fault_id}/close")
        assert refused.status_code == 403, refused.text


class TestReportingEndsWithTheCharge:
    """Invariant 1, walked through the API the way the client's app walks it."""

    async def test_describing_a_fault_comes_back_priced(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        """One request: the fault, the fee, and what the fee depends on."""
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)

        await sign_in(api, "caretaker@bluestone.example", sessions)
        reported = await api.post(
            "/faults",
            json={"installation_id": str(installation_id), "description": "Gate will not close."},
        )
        assert reported.status_code == 201, reported.text
        body = reported.json()

        assert body["state"] == "quoted"
        quote = body["quote"]
        assert quote is not None, "the client must be told the charge as part of reporting"
        assert quote["call_out_fee"] == 45_000
        assert quote["currency"] == "USD"
        assert quote["fee_schedule_version"] == 1
        assert quote["accepted_at"] is None
        # The condition, not the outcome: nobody knows yet whether a part is needed.
        assert "30-day workmanship warranty" in quote["warranty_condition_text"]

    async def test_accepting_the_charge_is_what_files_the_report(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)

        await sign_in(api, "caretaker@bluestone.example", sessions)
        fault_id = (
            await api.post(
                "/faults",
                json={"installation_id": str(installation_id), "description": "Gate stuck."},
            )
        ).json()["id"]

        accepted = await api.post(f"/faults/{fault_id}/quote/accept")
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["accepted_at"] is not None

        detail = (await api.get(f"/faults/{fault_id}")).json()
        assert detail["state"] == "accepted"
        # The audit trail reads as one flow, not as an errand picked up later.
        assert [t["to_state"] for t in detail["transitions"]] == [
            "reported",
            "quoted",
            "accepted",
        ]

    async def test_declining_the_charge_leaves_the_report_unfiled(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        """The client saw the amount and said no. Nothing is dispatchable."""
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)

        await sign_in(api, "caretaker@bluestone.example", sessions)
        fault_id = (
            await api.post(
                "/faults",
                json={"installation_id": str(installation_id), "description": "Gate stuck."},
            )
        ).json()["id"]

        declined = await api.post(f"/faults/{fault_id}/quote/decline", json={"reason": "Too much."})
        assert declined.status_code == 200, declined.text
        assert declined.json()["declined_at"] is not None

        api.cookies.clear()
        await sign_in(api, "office@zds.example", sessions)
        refused = await api.post(f"/faults/{fault_id}/assign", json={"technician_id": None})
        assert refused.status_code == 409, refused.text

    async def test_the_office_cannot_accept_on_the_clients_behalf(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)

        await sign_in(api, "caretaker@bluestone.example", sessions)
        fault_id = (
            await api.post(
                "/faults",
                json={"installation_id": str(installation_id), "description": "Gate stuck."},
            )
        ).json()["id"]

        api.cookies.clear()
        await sign_in(api, "office@zds.example", sessions)
        refused = await api.post(f"/faults/{fault_id}/quote/accept")
        assert refused.status_code == 403, refused.text


class TestScoping:
    async def test_another_clients_fault_id_returns_404(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        """Not 403, and not someone else's data."""
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)

        await sign_in(api, "caretaker@bluestone.example", sessions)
        fault_id = (
            await api.post(
                "/faults",
                json={"installation_id": str(installation_id), "description": "Gate stuck."},
            )
        ).json()["id"]

        api.cookies.clear()
        await sign_in(api, "ops@acme.example", sessions)
        response = await api.get(f"/faults/{fault_id}")
        assert response.status_code == 404, response.text

    async def test_a_technician_requesting_an_unassigned_fault_gets_404(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)

        await sign_in(api, "caretaker@bluestone.example", sessions)
        fault_id = (
            await api.post(
                "/faults",
                json={"installation_id": str(installation_id), "description": "Gate stuck."},
            )
        ).json()["id"]

        api.cookies.clear()
        await sign_in(api, "tendai@zds.example", sessions)
        response = await api.get(f"/faults/{fault_id}")
        assert response.status_code == 404, response.text

    async def test_a_guessed_fault_id_returns_404(self, api: AsyncClient, sessions, seeded) -> None:
        await sign_in(api, "caretaker@bluestone.example", sessions)
        response = await api.get(f"/faults/{uuid.uuid4()}")
        assert response.status_code == 404

    async def test_signed_out_callers_get_401(self, api: AsyncClient, seeded) -> None:
        assert (await api.get("/faults")).status_code == 401


class TestReopening:
    async def test_a_reopened_fault_carries_no_second_call_out_fee(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=False)
        parent_id = await drive_to_resolved(sessions, installation_id=installation_id, parts=[])
        parent_invoice = await close_and_invoice(sessions, parent_id)
        assert parent_invoice["call_out_amount"] == 45_000

        await sign_in(api, "caretaker@bluestone.example", sessions)
        reopened = await api.post(
            f"/faults/{parent_id}/reopen",
            json={"description": "It is doing the same thing again."},
        )
        assert reopened.status_code == 201, reopened.text
        child = reopened.json()
        assert child["parent_call_out_waived"] is True
        assert child["reopened_from"] == str(parent_id)

        # Reopening is reporting, so the child comes back priced — at nothing.
        quote = child["quote"]
        assert quote is not None, "a reopened fault must come back priced"
        assert quote["call_out_fee"] == 0
        assert "No call-out is charged on a reopened fault" in quote["warranty_condition_text"]

    async def test_the_parent_cannot_be_worked_again_after_it_is_reopened(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        """The child carries the work. The parent is finished.

        ``LEGAL`` still allows ``reopened -> assigned``, because that is the
        spec's table. What it must not allow is working the *parent*, which
        already has an invoice.
        """
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=False)
        parent_id = await drive_to_resolved(sessions, installation_id=installation_id, parts=[])
        await close_and_invoice(sessions, parent_id)

        await sign_in(api, "caretaker@bluestone.example", sessions)
        reopened = await api.post(
            f"/faults/{parent_id}/reopen",
            json={"description": "It is doing the same thing again."},
        )
        assert reopened.status_code == 201, reopened.text

        api.cookies.clear()
        await sign_in(api, "office@zds.example", sessions)
        refused = await api.post(f"/faults/{parent_id}/assign", json={})
        assert refused.status_code == 409, refused.text
        assert "work that one" in refused.json()["detail"]

    async def test_a_fault_is_invoiced_once(self, api: AsyncClient, sessions, seeded) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=False)
        fault_id = await drive_to_resolved(sessions, installation_id=installation_id, parts=[])
        await close_and_invoice(sessions, fault_id)

        api.cookies.clear()
        await sign_in(api, "office@zds.example", sessions)
        second = await api.post(f"/faults/{fault_id}/close")
        assert second.status_code in (400, 409, 422), second.text


class TestPinnedFees:
    async def test_changing_the_fee_does_not_alter_an_existing_quote(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=False)

        await sign_in(api, "caretaker@bluestone.example", sessions)
        reported = (
            await api.post(
                "/faults",
                json={"installation_id": str(installation_id), "description": "Gate stuck."},
            )
        ).json()
        fault_id = reported["id"]
        quote = reported["quote"]
        assert quote["call_out_fee"] == 45_000
        assert quote["fee_schedule_version"] == 1

        # A new fee takes effect today. The existing quote must not move.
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
            again = (await api.get(f"/faults/{fault_id}/quote")).json()
            assert again["call_out_fee"] == 45_000, "the pinned amount was rewritten"
            assert again["fee_schedule_version"] == 1
        finally:
            # fee_schedules is append-only, so this row cannot be deleted
            # through the ORM; drop it with the trigger disabled.
            trigger = "fee_schedules_no_update_or_delete"
            async with sessions() as session:
                await session.execute(text(f"ALTER TABLE fee_schedules DISABLE TRIGGER {trigger}"))
                await session.execute(text("DELETE FROM fee_schedules WHERE version = 2"))
                await session.execute(text(f"ALTER TABLE fee_schedules ENABLE TRIGGER {trigger}"))
                await session.commit()


class TestChatWithoutAKey:
    """The app must work with no ANTHROPIC_API_KEY. This is a first-class path."""

    async def test_status_reports_unavailable(self, api: AsyncClient, sessions, seeded) -> None:
        await sign_in(api, "caretaker@bluestone.example", sessions)
        response = await api.get("/chat/status")
        assert response.status_code == 200
        assert response.json()["available"] is False
        # It must say what happens instead, and the promise that still holds:
        # the client sees the charge and nobody is sent out before they agree.
        assert "call-out charge" in response.json()["message"]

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

    async def test_a_fault_can_still_be_reported_and_quoted(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        """No key, no dead end.

        The assistant classifies; it never prices. The fee comes from the fee
        schedule, so reporting still ends with the charge and the client can
        still finish the report unaided. All that is missing is the
        classification, which the office reads as "quote by hand".
        """
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)

        await sign_in(api, "caretaker@bluestone.example", sessions)
        reported = await api.post(
            "/faults",
            json={"installation_id": str(installation_id), "description": "Gate will not open."},
        )
        assert reported.status_code == 201
        assert reported.json()["classification"] is None
        assert reported.json()["state"] == "quoted"
        assert reported.json()["quote"]["call_out_fee"] == 45_000

        accepted = await api.post(f"/faults/{reported.json()['id']}/quote/accept")
        assert accepted.status_code == 200, accepted.text


class TestWarrantyPreview:
    async def test_the_technician_is_warned_before_adding_a_part(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        """The close-job screen reads this to warn *before* the part is logged."""
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)

        app_fault = await drive_to_resolved(sessions, installation_id=installation_id, parts=[])
        # Back to triaged is not legal, so preview the still-open path instead:
        # report a second fault and stop at `start`.
        await sign_in(api, "caretaker@bluestone.example", sessions)
        fault_id = (
            await api.post(
                "/faults",
                json={"installation_id": str(installation_id), "description": "Again."},
            )
        ).json()["id"]

        await api.post(f"/faults/{fault_id}/quote/accept")
        api.cookies.clear()
        await sign_in(api, "office@zds.example", sessions)
        assigned = await api.post(f"/faults/{fault_id}/assign", json={"technician_id": None})
        technician_id = assigned.json()["assigned_to"]
        async with sessions() as session:
            email = await session.scalar(
                text("SELECT email FROM users WHERE id = :id"), {"id": technician_id}
            )
        api.cookies.clear()
        await sign_in(api, email, sessions)
        await api.post(f"/faults/{fault_id}/start")

        preview = (await api.get(f"/faults/{fault_id}/warranty-preview")).json()
        assert preview["available"] is True
        assert preview["parts_logged"] == 0
        assert preview["as_things_stand"]["applied"] is True
        assert preview["if_you_add_a_part"]["applied"] is False
        assert preview["warning"] is not None
        assert "will not cover it" in preview["warning"]
        assert app_fault  # the earlier fault is irrelevant here, just closed cleanly
