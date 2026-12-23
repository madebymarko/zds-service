"""Job cards: queued in the request's transaction, written by the worker.

A close or an installation report adds one ``job_card`` outbox row, with no
target user, beside its own work. The worker claims it, gathers the facts from
the database, asks Claude for the narrative (template if that fails), stores
the card and tells the admin. Writing is idempotent on the subject, so a row
delivered twice makes one card.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from zds.config import Settings
from zds.domain.invoicing import LineKind
from zds.domain.job_card import JobFacts, Part, SubjectKind, template_summary
from zds.domain.notice import format_money
from zds.models import (
    Client,
    Fault,
    FaultReport,
    FeedbackSubject,
    Installation,
    InstallationReport,
    Invoice,
    InvoiceLine,
    JobCard,
    NotificationOutbox,
    Site,
    User,
)
from zds.services import outbox

KIND = "job_card"

Summariser = Callable[[JobFacts, Settings], Awaitable[str | None]]


def enqueue(session: AsyncSession, *, subject_kind: SubjectKind, subject_id: uuid.UUID) -> None:
    """Queue a card, inside the caller's transaction."""
    session.add(
        NotificationOutbox(
            kind=KIND,
            payload={"subject_kind": subject_kind, "subject_id": str(subject_id)},
            target_user_id=None,
        )
    )


def _local_date(moment: datetime, timezone: str) -> date:
    return moment.astimezone(ZoneInfo(timezone)).date()


async def _fault_facts(
    session: AsyncSession, fault_id: uuid.UUID, timezone: str
) -> tuple[JobFacts, uuid.UUID, uuid.UUID] | None:
    row = (
        await session.execute(
            select(Fault, FaultReport, Installation, Site, Client, User.name)
            .join(FaultReport, FaultReport.fault_id == Fault.id)
            .join(Installation, Installation.id == Fault.installation_id)
            .join(Site, Site.id == Installation.site_id)
            .join(Client, Client.id == Site.client_id)
            .join(User, User.id == FaultReport.technician_id)
            .where(Fault.id == fault_id)
        )
    ).first()
    if row is None:
        return None
    fault, report, installation, site, client, technician = row
    invoice = await session.scalar(
        select(Invoice).where(Invoice.fault_id == fault.id, Invoice.voided_at.is_(None))
    )
    parts: list[Part] = []
    total = None
    currency = "USD"
    if invoice is not None:
        currency = invoice.currency
        total = format_money(invoice.total, invoice.currency)
        lines = await session.scalars(
            select(InvoiceLine)
            .where(InvoiceLine.invoice_id == invoice.id, InvoiceLine.kind == LineKind.part)
            .order_by(InvoiceLine.position)
        )
        parts = [Part(line.description, line.amount) for line in lines]
    facts = JobFacts(
        subject_kind="fault",
        technician=technician,
        client=client.name,
        site=site.name,
        systems=[installation.kind.value],
        work_date=_local_date(report.filed_at, timezone),
        minutes_spent=report.minutes_spent,
        what_was_wrong=f"Reported: {fault.description}\nFound: {report.found}",
        work_done=report.resolution,
        parts=parts,
        total=total,
        currency=currency,
        return_visit=fault.reopened_from is not None,
    )
    return facts, report.technician_id, client.id


async def _installation_facts(
    session: AsyncSession, report_id: uuid.UUID, timezone: str
) -> tuple[JobFacts, uuid.UUID, uuid.UUID] | None:
    row = (
        await session.execute(
            select(InstallationReport, Site, Client, User.name)
            .join(Site, Site.id == InstallationReport.site_id)
            .join(Client, Client.id == InstallationReport.client_id)
            .join(User, User.id == InstallationReport.technician_id)
            .where(InstallationReport.id == report_id)
        )
    ).first()
    if row is None:
        return None
    report, site, client, technician = row
    kinds = (
        await session.scalars(
            select(Installation.kind)
            .where(Installation.installation_report_id == report.id)
            .order_by(Installation.kind)
        )
    ).all()
    facts = JobFacts(
        subject_kind="installation",
        technician=technician,
        client=client.name,
        site=site.name,
        systems=[k.value for k in kinds],
        work_date=report.installed_on,
        minutes_spent=report.minutes_spent,
        what_was_wrong=None,
        work_done=report.work_done,
        enrolled_client=report.enrolled_client,
    )
    return facts, report.technician_id, client.id


async def write(
    session: AsyncSession,
    *,
    subject_kind: SubjectKind,
    subject_id: uuid.UUID,
    settings: Settings,
    summarise: Summariser,
) -> JobCard | None:
    """Write the card for one subject, once. Returns None if it exists or the subject is gone."""
    subject = FeedbackSubject(subject_kind)
    existing = await session.scalar(
        select(JobCard).where(JobCard.subject_kind == subject, JobCard.subject_id == subject_id)
    )
    if existing is not None:
        return None
    gather = _fault_facts if subject_kind == "fault" else _installation_facts
    gathered = await gather(session, subject_id, settings.timezone)
    if gathered is None:
        return None
    facts, technician_id, client_id = gathered

    summary = await summarise(facts, settings)
    generator, model = ("model", settings.job_card_model) if summary else ("template", None)

    inserted = await session.scalar(
        insert(JobCard)
        .values(
            subject_kind=subject,
            subject_id=subject_id,
            technician_id=technician_id,
            client_id=client_id,
            work_date=facts.work_date,
            minutes_spent=facts.minutes_spent,
            parts=[
                {"description": p.description, "amount": p.amount, "currency": facts.currency}
                for p in facts.parts
            ],
            summary=summary or template_summary(facts),
            generator=generator,
            model=model,
        )
        .on_conflict_do_nothing(index_elements=["subject_kind", "subject_id"])
        .returning(JobCard.id)
    )
    if inserted is None:
        return None
    card = await session.scalar(select(JobCard).where(JobCard.id == inserted))
    assert card is not None
    payload = {
        "kind": "job_card.ready",
        "job_card_id": str(card.id),
        "technician": facts.technician,
        "client": facts.client,
        "subject_kind": subject_kind,
    }
    await outbox.enqueue_for_office(session, kind="job_card.ready", payload=payload)
    await outbox.notify(session, [outbox.OFFICE_CHANNEL], payload)
    return card
