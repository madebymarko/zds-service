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
    parts: list[tuple[str, int]],
) -> tuple[uuid.UUID, str]:
    """Log (which assigns it), start, log parts. Returns the fault and the technician."""
    async with app_client() as client:
        await sign_in(client, "caretaker@bluestone.example", sessions)
        fault = await log_fault(client, installation_id, "The gate will not open.")
        assert fault["state"] == "assigned", "logging must assign"
        technician = await email_of(sessions, fault["assigned_to"])

        client.cookies.clear()
        await sign_in(client, technician, sessions)
        started = await client.post(f"/faults/{fault['id']}/start")
        assert started.status_code == 200, started.text

        for description, cost in parts:
            logged = await client.post(
                f"/faults/{fault['id']}/parts",
                json={"description": description, "part_cost": cost},
            )
            assert logged.status_code == 201, logged.text

    return uuid.UUID(fault["id"]), technician


async def close_and_invoice(sessions, fault_id: uuid.UUID, technician: str) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    """The technician closes the job; the invoice comes back."""
    async with app_client() as client:
        await sign_in(client, technician, sessions)
        closed = await client.post(f"/faults/{fault_id}/close")
        assert closed.status_code == 201, closed.text
        return closed.json()


class TestInterimInvoice:
    """Until Phase 11 the invoice is still computed: standard rate, parts, old warranty rule."""

    async def test_recent_install_no_parts_costs_nothing(self, sessions, seeded) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        fault_id, tech = await drive_to_in_progress(
            sessions, installation_id=installation_id, parts=[]
        )
        invoice = await close_and_invoice(sessions, fault_id, tech)

        assert invoice["total"] == 0
        assert invoice["warranty_applied"] is True
        assert "30-day window" in invoice["reason_text"]

    async def test_recent_install_one_part_is_charged_in_full(self, sessions, seeded) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        fault_id, tech = await drive_to_in_progress(
            sessions, installation_id=installation_id, parts=[("Gate motor capacitor", 12_500)]
        )
        invoice = await close_and_invoice(sessions, fault_id, tech)

        assert invoice["call_out_amount"] == 45_000
        assert invoice["parts_amount"] == 12_500
        assert invoice["total"] == 57_500
        assert invoice["warranty_applied"] is False

    async def test_old_install_is_charged(self, sessions, seeded) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=False)
        fault_id, tech = await drive_to_in_progress(
            sessions, installation_id=installation_id, parts=[]
        )
        invoice = await close_and_invoice(sessions, fault_id, tech)
        assert invoice["total"] == 45_000
        assert invoice["warranty_applied"] is False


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
        fault_id, _tech = await drive_to_in_progress(
            sessions, installation_id=installation_id, parts=[]
        )
        await sign_in(api, "caretaker@bluestone.example", sessions)
        refused = await api.post(f"/faults/{fault_id}/close")
        assert refused.status_code == 403, refused.text

    async def test_the_admin_does_not_close_jobs_any_more(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        fault_id, _tech = await drive_to_in_progress(
            sessions, installation_id=installation_id, parts=[]
        )
        await sign_in(api, "office@zds.example", sessions)
        refused = await api.post(f"/faults/{fault_id}/close")
        assert refused.status_code == 403, refused.text

    async def test_a_fault_is_invoiced_once(self, sessions, seeded) -> None:
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=False)
        fault_id, tech = await drive_to_in_progress(
            sessions, installation_id=installation_id, parts=[]
        )
        await close_and_invoice(sessions, fault_id, tech)
        async with app_client() as client:
            await sign_in(client, tech, sessions)
            second = await client.post(f"/faults/{fault_id}/close")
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
        fault_id, tech = await drive_to_in_progress(
            sessions, installation_id=installation_id, parts=[]
        )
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


class TestWarrantyPreview:
    async def test_the_technician_is_warned_before_adding_a_part(
        self, api: AsyncClient, sessions, seeded
    ) -> None:
        """Interim until Phase 11: the close-job screen still warns before a part."""
        installation_id = await installation_for(sessions, "Bluestone Estate", recent=True)
        fault_id, tech = await drive_to_in_progress(
            sessions, installation_id=installation_id, parts=[]
        )
        await sign_in(api, tech, sessions)
        preview = (await api.get(f"/faults/{fault_id}/warranty-preview")).json()
        assert preview["available"] is True
        assert preview["as_things_stand"]["applied"] is True
        assert preview["if_you_add_a_part"]["applied"] is False
        assert "will not cover it" in preview["warning"]
