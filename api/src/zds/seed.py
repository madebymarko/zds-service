"""Development seed data.

Deliberately includes sites at different installation ages so that both warranty
paths are reachable by hand: one site installed inside the 30-day window, one
installed well outside it.

Idempotent — run it as often as you like.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select

from zds.config import get_settings
from zds.db import dispose_engine, get_sessionmaker
from zds.domain.classification import InstallationKind
from zds.domain.states import Role
from zds.models import Client, FeeSchedule, Installation, Site, TechnicianSkill, User

CALL_OUT_FEE_CENTS = 45_000
"""450.00, in cents."""

CURRENCY = "USD"


async def seed() -> None:
    today = datetime.now(UTC).date()
    sessionmaker = get_sessionmaker()

    async with sessionmaker() as session, session.begin():
        existing = await session.scalar(select(User).where(User.email == "office@zds.example"))
        if existing is not None:
            print("Already seeded. Nothing to do.")
            return

        bluestone = Client(
            name="Bluestone Estate",
            contact_name="The caretaker",
            contact_email="caretaker@bluestone.example",
            contact_phone="+27 11 555 0101",
        )
        acme = Client(
            name="Acme Logistics",
            contact_name="Operations",
            contact_email="ops@acme.example",
            contact_phone="+27 11 555 0202",
        )
        session.add_all([bluestone, acme])
        await session.flush()

        # Installed inside the 30-day warranty window: a fault here with no part
        # replaced is free.
        recent = Site(
            client_id=bluestone.id,
            name="Bluestone Estate — main gate house",
            address="14 Bluestone Drive, Bryanston, Johannesburg",
            installed_on=today - timedelta(days=9),
        )
        # Installed long ago: every fault here is charged.
        old = Site(
            client_id=bluestone.id,
            name="Bluestone Estate — north block",
            address="14 Bluestone Drive, Bryanston, Johannesburg",
            installed_on=date(2025, 1, 10),
        )
        warehouse = Site(
            client_id=acme.id,
            name="Acme Logistics — Isando warehouse",
            address="7 Gewel Street, Isando, Kempton Park",
            installed_on=today - timedelta(days=402),
        )
        session.add_all([recent, old, warehouse])
        await session.flush()

        session.add_all(
            [
                Installation(
                    site_id=recent.id,
                    kind=InstallationKind.gate,
                    installed_on=recent.installed_on,
                    notes="Centurion D5 Evo, sliding gate, two remotes handed over.",
                ),
                Installation(
                    site_id=recent.id,
                    kind=InstallationKind.cctv,
                    installed_on=recent.installed_on,
                    notes="Hikvision 8-channel NVR, 6 cameras.",
                ),
                Installation(
                    site_id=old.id,
                    kind=InstallationKind.alarm,
                    installed_on=old.installed_on,
                    notes="Hikvision AX Pro, 9 zones.",
                ),
                Installation(
                    site_id=old.id,
                    kind=InstallationKind.intercom,
                    installed_on=old.installed_on,
                    notes="Video intercom at the pedestrian gate.",
                ),
                Installation(
                    site_id=warehouse.id,
                    kind=InstallationKind.cctv,
                    installed_on=warehouse.installed_on,
                    notes="Hikvision 16-channel NVR, 14 cameras, yard and dock.",
                ),
                Installation(
                    site_id=warehouse.id,
                    kind=InstallationKind.gate,
                    installed_on=warehouse.installed_on,
                    notes="Centurion sliding gate on the truck entrance.",
                ),
            ]
        )

        office = User(
            email="office@zds.example", name="ZDS Office", role=Role.office, client_id=None
        )
        tendai = User(
            email="tendai@zds.example", name="Tendai", role=Role.technician, client_id=None
        )
        farai = User(email="farai@zds.example", name="Farai", role=Role.technician, client_id=None)
        caretaker = User(
            email="caretaker@bluestone.example",
            name="Bluestone caretaker",
            role=Role.client,
            client_id=bluestone.id,
        )
        acme_ops = User(
            email="ops@acme.example", name="Acme operations", role=Role.client, client_id=acme.id
        )
        session.add_all([office, tendai, farai, caretaker, acme_ops])
        await session.flush()

        # Tendai covers everything; Farai does not do intercoms. Assignment reads this.
        session.add_all(
            [TechnicianSkill(user_id=tendai.id, kind=kind) for kind in InstallationKind]
            + [
                TechnicianSkill(user_id=farai.id, kind=kind)
                for kind in InstallationKind
                if kind is not InstallationKind.intercom
            ]
        )

        session.add(
            FeeSchedule(
                version=1,
                effective_from=date(2025, 1, 1),
                call_out_fee=CALL_OUT_FEE_CENTS,
                currency=CURRENCY,
                created_by=office.id,
            )
        )

    print("Seeded:")
    print("  2 clients, 3 sites, 6 installations, 5 users")
    print(f"  fee schedule v1 — call-out {CALL_OUT_FEE_CENTS / 100:.2f} {CURRENCY}")
    print(f"  Bluestone main gate house installed {today - timedelta(days=9)} (inside the window)")
    print(f"  Bluestone north block installed {date(2025, 1, 10)} (outside)")
    print()
    print("Sign in with any of these; the code prints to the API log:")
    for email in (
        "caretaker@bluestone.example",
        "ops@acme.example",
        "office@zds.example",
        "tendai@zds.example",
        "farai@zds.example",
    ):
        print(f"  {email}")


def main() -> None:
    settings = get_settings()
    print(f"Seeding {settings.database_url.split('@')[-1]}")

    async def _run() -> None:
        try:
            await seed()
        finally:
            await dispose_engine()

    asyncio.run(_run())


if __name__ == "__main__":
    main()
