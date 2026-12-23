"""Phase 2: the schema holds the rules the code relies on."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession


async def test_fee_schedules_rejects_update(session: AsyncSession) -> None:
    """Append-only, enforced by the database and not merely by convention."""
    with pytest.raises(DBAPIError, match="append-only"):
        await session.execute(text("UPDATE fee_schedules SET call_out_fee = 1"))


async def test_fee_schedules_rejects_delete(session: AsyncSession) -> None:
    with pytest.raises(DBAPIError, match="append-only"):
        await session.execute(text("DELETE FROM fee_schedules"))


async def test_fee_schedules_accepts_a_new_version(session: AsyncSession) -> None:
    """Changing a fee means inserting a new version, which must still work."""
    version = await session.scalar(
        text(
            "INSERT INTO fee_schedules (version, effective_from, call_out_fee, currency) "
            "VALUES (9999, :eff, 55000, 'USD') RETURNING version"
        ),
        {"eff": date(2030, 1, 1)},
    )
    assert version == 9999


async def test_the_seed_accounts_are_present(session: AsyncSession) -> None:
    rows = await session.execute(text("SELECT email, role FROM users ORDER BY email"))
    by_email = dict(rows.all())
    assert by_email == {
        "caretaker@bluestone.example": "client",
        "farai@zds.example": "technician",
        "office@zds.example": "office",
        "ops@acme.example": "client",
        "tendai@zds.example": "technician",
    }


async def test_sites_span_both_sides_of_the_warranty_window(session: AsyncSession) -> None:
    """Seeded sites cover both recent and old installs. Client-added sites may have no date."""
    ages = (
        (
            await session.execute(
                text(
                    "SELECT current_date - installed_on FROM sites "
                    "WHERE installed_on IS NOT NULL ORDER BY 1"
                )
            )
        )
        .scalars()
        .all()
    )
    assert min(ages) <= 30, "expected a site installed inside the 30-day window"
    assert max(ages) > 30, "expected a site installed outside it"
