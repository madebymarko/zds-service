"""Phase 5: the outbox drain loop, including a worker killed mid-delivery."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import text
from worker import main as worker

from zds.config import Settings

pytestmark = pytest.mark.usefixtures("clean_faults")


def worker_settings() -> Settings:
    import os

    return Settings(
        database_url=os.environ["DATABASE_URL"],
        vapid_public_key="test-public",
        vapid_private_key="test-private",
        vapid_subject="mailto:office@zds.example",
    )


@dataclass
class Sent:
    endpoint: str
    body: str
    message_id: str
    topic: str


class FakePushService:
    """Stands in for the push service. Records what left, and can fail."""

    def __init__(self) -> None:
        self.sent: list[Sent] = []
        self.fail_with: Exception | None = None
        self.crash_after_send: bool = False

    def send(self, endpoint: Any, body: str, message_id: str, settings: Settings) -> None:
        if self.fail_with is not None:
            raise self.fail_with
        self.sent.append(
            Sent(
                endpoint=endpoint.endpoint,
                body=body,
                message_id=message_id,
                topic=message_id[:32],
            )
        )
        if self.crash_after_send:
            # The worker is killed after the push has left the process but
            # before the row is marked delivered.
            raise KeyboardInterrupt("worker killed mid-delivery")


class WebPushFailure(Exception):
    """Shaped like pywebpush's exception: carries a response with a status."""

    def __init__(self, status: int) -> None:
        super().__init__(f"push failed with {status}")
        self.response = type("Response", (), {"status_code": status})()


async def given_a_subscription(sessions, email: str) -> tuple[uuid.UUID, str]:  # type: ignore[no-untyped-def]
    endpoint = f"https://push.example/{uuid.uuid4()}"
    async with sessions() as session:
        user_id = await session.scalar(
            text("SELECT id FROM users WHERE email = :email"), {"email": email}
        )
        await session.execute(
            text(
                "INSERT INTO push_subscriptions (user_id, endpoint, p256dh, auth) "
                "VALUES (:user_id, :endpoint, 'p256dh-test', 'auth-test')"
            ),
            {"user_id": user_id, "endpoint": endpoint},
        )
        await session.commit()
    return user_id, endpoint


async def given_an_outbox_row(sessions, user_id: uuid.UUID, kind: str = "job.assigned") -> str:  # type: ignore[no-untyped-def]
    async with sessions() as session:
        row_id = await session.scalar(
            text(
                "INSERT INTO notification_outbox (kind, payload, target_user_id) "
                "VALUES (:kind, CAST(:payload AS jsonb), :user_id) RETURNING id"
            ),
            {
                "kind": kind,
                "payload": '{"type": "fault.transitioned", "fault_id": "'
                + str(uuid.uuid4())
                + '"}',
                "user_id": user_id,
            },
        )
        await session.commit()
    return str(row_id)


async def outbox_state(sessions, row_id: str) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    async with sessions() as session:
        row = (
            await session.execute(
                text(
                    "SELECT delivered_at, attempts, locked_at, last_error "
                    "FROM notification_outbox WHERE id = CAST(:id AS uuid)"
                ),
                {"id": row_id},
            )
        ).first()
    assert row is not None
    return {
        "delivered_at": row[0],
        "attempts": row[1],
        "locked_at": row[2],
        "last_error": row[3],
    }


class TestKilledMidDelivery:
    async def test_restarting_redelivers_and_the_client_still_sees_it_once(
        self, sessions, seeded, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Kill the worker mid-delivery, restart it, and the notification arrives once.

        Delivery is at-least-once, so the restart does send the push again. Both
        copies carry the same Topic header and the same notification tag — the
        outbox row's id — so the push service collapses the repeat and the
        service worker replaces the notification instead of stacking a second.
        """
        user_id, endpoint = await given_a_subscription(sessions, "tendai@zds.example")
        row_id = await given_an_outbox_row(sessions, user_id)

        fake = FakePushService()
        fake.crash_after_send = True
        monkeypatch.setattr(worker, "send_one", fake.send)

        with pytest.raises(KeyboardInterrupt):
            await worker.drain_once(worker_settings())

        assert len(fake.sent) == 1, "the push left the process before the crash"
        state = await outbox_state(sessions, row_id)
        assert state["delivered_at"] is None, "the crash rolled the claim back"
        assert state["locked_at"] is None, "no row is left locked by a dead worker"

        # Restart.
        fake.crash_after_send = False
        handled = await worker.drain_once(worker_settings())
        assert handled == 1

        state = await outbox_state(sessions, row_id)
        assert state["delivered_at"] is not None

        assert len(fake.sent) == 2, "at-least-once: the restart sent it again"
        assert fake.sent[0].topic == fake.sent[1].topic == row_id[:32]
        import json

        tags = {json.loads(s.body)["tag"] for s in fake.sent}
        assert tags == {row_id}, "both copies carry the same tag, so they collapse into one"
        assert all(s.endpoint == endpoint for s in fake.sent)

    async def test_a_second_pass_does_not_resend_a_delivered_row(
        self, sessions, seeded, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        user_id, _ = await given_a_subscription(sessions, "tendai@zds.example")
        await given_an_outbox_row(sessions, user_id)

        fake = FakePushService()
        monkeypatch.setattr(worker, "send_one", fake.send)

        assert await worker.drain_once(worker_settings()) == 1
        assert await worker.drain_once(worker_settings()) == 0
        assert len(fake.sent) == 1


class TestRetries:
    async def test_a_failure_schedules_a_retry_with_backoff(
        self, sessions, seeded, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        user_id, _ = await given_a_subscription(sessions, "tendai@zds.example")
        row_id = await given_an_outbox_row(sessions, user_id)

        fake = FakePushService()
        fake.fail_with = WebPushFailure(500)
        monkeypatch.setattr(worker, "send_one", fake.send)

        await worker.drain_once(worker_settings())

        state = await outbox_state(sessions, row_id)
        assert state["delivered_at"] is None
        assert state["attempts"] == 1
        assert state["locked_at"] is None
        assert "500" in (state["last_error"] or "")

        # It is not due yet, so the next pass leaves it alone.
        assert await worker.drain_once(worker_settings()) == 0

    async def test_backoff_grows_and_is_capped(self) -> None:
        assert worker.backoff_seconds(1) < worker.backoff_seconds(5)
        assert worker.backoff_seconds(40) <= worker.BACKOFF_CAP_SECONDS * 1.25

    async def test_a_row_past_the_attempt_cap_is_left_alone(
        self, sessions, seeded, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        user_id, _ = await given_a_subscription(sessions, "tendai@zds.example")
        row_id = await given_an_outbox_row(sessions, user_id)
        async with sessions() as session:
            await session.execute(
                text("UPDATE notification_outbox SET attempts = :n WHERE id = CAST(:id AS uuid)"),
                {"n": worker.MAX_ATTEMPTS, "id": row_id},
            )
            await session.commit()

        fake = FakePushService()
        monkeypatch.setattr(worker, "send_one", fake.send)
        assert await worker.drain_once(worker_settings()) == 0
        assert fake.sent == []


class TestDeadSubscriptions:
    @pytest.mark.parametrize("status", [404, 410])
    async def test_a_gone_endpoint_is_retired_and_never_tried_again(
        self, sessions, seeded, monkeypatch: pytest.MonkeyPatch, status: int
    ) -> None:
        user_id, endpoint = await given_a_subscription(sessions, "tendai@zds.example")
        await given_an_outbox_row(sessions, user_id)

        fake = FakePushService()
        fake.fail_with = WebPushFailure(status)
        monkeypatch.setattr(worker, "send_one", fake.send)
        monkeypatch.setattr(worker, "WebPushException", WebPushFailure)

        await worker.drain_once(worker_settings())

        async with sessions() as session:
            failed_at = await session.scalar(
                text("SELECT failed_at FROM push_subscriptions WHERE endpoint = :e"),
                {"e": endpoint},
            )
        assert failed_at is not None, f"a {status} should retire the subscription"

        # A later notification does not try that endpoint again.
        await given_an_outbox_row(sessions, user_id)
        fake.fail_with = None
        await worker.drain_once(worker_settings())
        assert fake.sent == []


class TestOneDeviceFailing:
    """A person with several devices, one of which the push service refuses."""

    async def test_a_refused_device_does_not_make_the_others_alert_twice(
        self, sessions, seeded, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        user_id, android = await given_a_subscription(sessions, "office@zds.example")
        _, iphone = await given_a_subscription(sessions, "office@zds.example")
        row_id = await given_an_outbox_row(sessions, user_id, kind="fault.assigned")

        sent: list[str] = []

        def send(endpoint: Any, body: str, message_id: str, settings: Settings) -> None:
            if endpoint.endpoint == iphone:
                raise WebPushFailure(403)  # Apple: BadJwtToken
            sent.append(endpoint.endpoint)

        monkeypatch.setattr(worker, "send_one", send)
        monkeypatch.setattr(worker, "WebPushException", WebPushFailure)

        await worker.drain_once(worker_settings())
        state = await outbox_state(sessions, row_id)
        assert state["delivered_at"] is not None, "delivered to the device that took it"
        assert "403" in (state["last_error"] or ""), "the refusal is kept on the row"

        await worker.drain_once(worker_settings())
        assert sent == [android], "the Android device got it exactly once"

    async def test_a_refusal_on_every_device_is_not_retried(
        self, sessions, seeded, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A 403 will be a 403 next time too; retrying only delays the record."""
        user_id, _ = await given_a_subscription(sessions, "office@zds.example")
        row_id = await given_an_outbox_row(sessions, user_id, kind="fault.assigned")

        fake = FakePushService()
        fake.fail_with = WebPushFailure(403)
        monkeypatch.setattr(worker, "send_one", fake.send)
        monkeypatch.setattr(worker, "WebPushException", WebPushFailure)

        await worker.drain_once(worker_settings())
        state = await outbox_state(sessions, row_id)
        assert state["delivered_at"] is not None
        assert state["attempts"] == 0


def test_a_placeholder_vapid_contact_is_spotted() -> None:
    assert worker.placeholder_subject("mailto:office@zds.example")
    assert worker.placeholder_subject("https://localhost")
    assert worker.placeholder_subject("https://zds.example/")
    assert worker.placeholder_subject(None)
    assert not worker.placeholder_subject("mailto:support@zds.co.zw")
    assert not worker.placeholder_subject("https://service.zds.co.zw")


class TestClaiming:
    async def test_two_workers_do_not_claim_the_same_row(
        self, sessions, seeded, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """FOR UPDATE SKIP LOCKED: one row, two workers, one claim."""
        user_id, _ = await given_a_subscription(sessions, "tendai@zds.example")
        await given_an_outbox_row(sessions, user_id)

        sessionmaker = worker.get_sessionmaker()
        async with sessionmaker() as a, sessionmaker() as b, a.begin():
            first = await worker.claim(a)
            async with b.begin():
                second = await worker.claim(b)

        assert len(first) == 1
        assert second == [], "the second worker skipped the locked row"

    async def test_a_notification_with_no_registered_device_is_not_retried_forever(
        self, sessions, seeded, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async with sessions() as session:
            user_id = await session.scalar(
                text("SELECT id FROM users WHERE email = 'farai@zds.example'")
            )
        row_id = await given_an_outbox_row(sessions, user_id)

        fake = FakePushService()
        monkeypatch.setattr(worker, "send_one", fake.send)
        assert await worker.drain_once(worker_settings()) == 1

        state = await outbox_state(sessions, row_id)
        assert state["delivered_at"] is not None
        assert state["last_error"] == "no registered device"
        assert fake.sent == []


class TestNotificationBody:
    async def test_every_outbox_kind_has_readable_text(self) -> None:
        """A person reads these on a locked phone, so none may fall back to a default.

        The kinds are read from the services that enqueue them, so a new one
        added there without text here fails this test.
        """
        import inspect
        import re

        from zds.services import feedback, jobs, transitions

        source = "".join(inspect.getsource(m) for m in (transitions, jobs, feedback))
        literals = set(re.findall(r'"((?:fault|job|invoice|feedback)\.[a-z_]+)"', source))
        payload_types = {"fault.transitioned", "fault.reported"}
        kinds = literals - payload_types
        assert {"fault.assigned", "fault.unassigned", "job.assigned", "job.closed"} <= kinds
        assert {"invoice.voided", "invoice.reissued"} <= kinds
        assert "feedback.received" in kinds
        assert kinds <= set(worker.TITLES), f"missing text for {kinds - set(worker.TITLES)}"


def test_a_push_is_sent_urgent_with_a_topic(monkeypatch: pytest.MonkeyPatch) -> None:
    """Urgency: high, so Android delivers at once even when idle; Topic collapses repeats."""
    seen: dict[str, Any] = {}
    monkeypatch.setattr(worker, "webpush", lambda **kwargs: seen.update(kwargs))
    endpoint = worker.Endpoint(id="1", endpoint="https://push.example/x", p256dh="p", auth="a")
    message_id = str(uuid.uuid4())

    worker.send_one(endpoint, '{"title": "t"}', message_id, worker_settings())

    assert seen["headers"] == {"Topic": message_id[:32], "Urgency": "high"}
    assert seen["ttl"] == 86400
    assert seen["subscription_info"]["endpoint"] == "https://push.example/x"
