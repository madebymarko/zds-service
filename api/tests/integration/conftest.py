"""Integration tests run against a real database.

They are skipped entirely unless ``DATABASE_URL`` is set, so ``pytest`` stays
green on a machine with no Postgres. Each test gets a fresh schema-level
transaction that is rolled back, so tests do not see each other's rows.
"""

from __future__ import annotations

import os
import pathlib
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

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
    "otp_codes",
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
