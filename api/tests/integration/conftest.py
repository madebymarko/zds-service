"""Integration tests run against a real database.

They are skipped entirely unless ``DATABASE_URL`` is set, so ``pytest`` stays
green on a machine with no Postgres. Each test gets a fresh schema-level
transaction that is rolled back, so tests do not see each other's rows.
"""

from __future__ import annotations

import os
import pathlib
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from zds.config import Settings, get_settings
from zds.main import create_app

DATABASE_URL = os.environ.get("DATABASE_URL")

HERE = pathlib.Path(__file__).parent


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip only this directory's tests — the unit suite must still run."""
    if DATABASE_URL:
        return
    skip = pytest.mark.skip(reason="integration tests need DATABASE_URL")
    for item in items:
        if HERE in pathlib.Path(str(item.path)).parents:
            item.add_marker(skip)


@pytest_asyncio.fixture(scope="session")
async def engine() -> AsyncIterator[object]:
    assert DATABASE_URL
    eng = create_async_engine(DATABASE_URL, poolclass=None)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def connection(engine) -> AsyncIterator[AsyncConnection]:  # type: ignore[no-untyped-def]
    """A connection in a transaction that is always rolled back."""
    async with engine.connect() as conn:
        trans = await conn.begin()
        try:
            yield conn
        finally:
            await trans.rollback()


@pytest_asyncio.fixture
async def session(connection: AsyncConnection) -> AsyncIterator[AsyncSession]:
    """A session bound to the rolled-back connection, in a nested transaction."""
    maker = async_sessionmaker(
        bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    async with maker() as s:
        yield s


TRANSACTIONAL_TABLES = (
    "client_messages",
    "otp_codes",
    "job_cards",
    "push_subscriptions",
    "notification_outbox",
    "feedback",
    "invoice_lines",
    "fault_reports",
    "invoices",
    "parts_replaced",
    "quotes",
    "fault_transitions",
    "faults",
)

TEST_CLIENTS = "SELECT id FROM clients WHERE contact_email LIKE '%@signup.example'"
CREATED_ACCOUNT_CLEANUP = (
    # Not TRUNCATE: that would cascade to every installation, seeded ones too.
    "DELETE FROM installations WHERE installation_report_id IS NOT NULL",
    "DELETE FROM installation_reports",
    f"DELETE FROM users WHERE client_id IN ({TEST_CLIENTS}) OR email LIKE '%@signup.example'",
    "DELETE FROM installations WHERE site_id IN "
    f"(SELECT id FROM sites WHERE client_id IN ({TEST_CLIENTS}))",
    f"DELETE FROM sites WHERE client_id IN ({TEST_CLIENTS})",
    "DELETE FROM clients WHERE contact_email LIKE '%@signup.example'",
)


@pytest_asyncio.fixture
async def clean_faults(engine) -> AsyncIterator[None]:  # type: ignore[no-untyped-def]
    """Clear the per-fault tables before and after a test that really commits.

    The seed rows — clients, sites, installations, users, fee schedules — stay,
    so tests read the same fixtures the running app does.
    """

    async def _truncate() -> None:
        async with engine.begin() as conn:
            await conn.execute(
                text(f"TRUNCATE {', '.join(TRANSACTIONAL_TABLES)} RESTART IDENTITY CASCADE")
            )
            # Accounts a test signed up or enrolled use an address at
            # ``signup.example``; the seeded ones stay.
            for statement in CREATED_ACCOUNT_CLEANUP:
                await conn.execute(text(statement))

    await _truncate()
    yield
    await _truncate()


@pytest_asyncio.fixture
async def sessions(engine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:  # type: ignore[no-untyped-def]
    """A session factory whose commits land for real. Pair with ``clean_faults``."""
    yield async_sessionmaker(bind=engine, expire_on_commit=False)


@pytest_asyncio.fixture
async def seeded(engine) -> AsyncIterator[dict[str, object]]:  # type: ignore[no-untyped-def]
    """Ids from the seed data, by a name the tests can read."""
    async with engine.connect() as conn:
        users = dict(
            (await conn.execute(text("SELECT email, id FROM users"))).all()  # type: ignore[arg-type]
        )
        clients = dict(
            (await conn.execute(text("SELECT name, id FROM clients"))).all()  # type: ignore[arg-type]
        )
        installs = (
            await conn.execute(
                text(
                    "SELECT i.id, i.kind, s.name, s.client_id, i.installed_on "
                    "FROM installations i JOIN sites s ON s.id = i.site_id "
                    "ORDER BY s.installed_on DESC, i.kind"
                )
            )
        ).all()
    yield {"users": users, "clients": clients, "installations": installs}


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
