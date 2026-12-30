"""First run on a new, empty database: the call-out fee and the first admin.

The seed is demo data and must never run on the live database. This adds only
what the app cannot work without::

    python -m zds.setup --admin-email you@your-domain.com --admin-name "Your Name"

Idempotent: a fee schedule or an account that already exists is left alone.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.db import dispose_engine, get_sessionmaker
from zds.domain.states import Role
from zds.models import FeeSchedule, User
from zds.services import accounts

CALL_OUT_FEE_CENTS = 3_000
"""USD 30.00, in cents. The owner's rate, 2026-12-30."""

CURRENCY = "USD"


async def set_up(session: AsyncSession, *, email: str, name: str) -> list[str]:
    """Add what is missing, in the caller's transaction. Returns what happened."""
    done: list[str] = []
    if not await session.scalar(select(func.count()).select_from(FeeSchedule)):
        session.add(
            FeeSchedule(
                version=1,
                effective_from=datetime.now(UTC).date(),
                call_out_fee=CALL_OUT_FEE_CENTS,
                currency=CURRENCY,
            )
        )
        done.append(f"call-out fee set to {CURRENCY} {CALL_OUT_FEE_CENTS / 100:.2f}")
    existing = await accounts.user_by_email(session, email)
    if existing is None:
        session.add(User(email=accounts.normalise_email(email), name=name, role=Role.office))
        done.append(f"admin {accounts.normalise_email(email)} added")
    else:
        done.append(f"{existing.email} already exists, as {existing.role.value}")
    await session.flush()
    return done


async def _main(email: str, name: str) -> None:
    async with get_sessionmaker()() as session, session.begin():
        done = await set_up(session, email=email, name=name)
    print("\n".join(done))
    await dispose_engine()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Set up a new, empty ZDS database.")
    parser.add_argument("--admin-email", required=True)
    parser.add_argument("--admin-name", required=True)
    args = parser.parse_args()
    asyncio.run(_main(args.admin_email, args.admin_name))
