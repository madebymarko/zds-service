"""Job cards: what a technician did on one job, for the admin.

Pure. :func:`template_summary` is the fallback the worker uses when the model is
off, fails or declines; it is also the shape the model is asked to match.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Literal

SubjectKind = Literal["fault", "installation"]

MAX_SUMMARY_CHARS = 1200

_KIND_WORDS = {"cctv": "CCTV", "gate": "gate motor", "intercom": "intercom", "alarm": "alarm"}


def kind_words(kinds: list[str]) -> str:
    named = [_KIND_WORDS.get(k, k) for k in kinds]
    if len(named) <= 1:
        return "".join(named)
    return ", ".join(named[:-1]) + " and " + named[-1]


def duration_words(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    if hours and rest:
        return f"{hours} h {rest} min"
    if hours:
        return f"{hours} h"
    return f"{rest} min"


@dataclass(frozen=True, slots=True)
class Part:
    description: str
    amount: int
    """Minor units."""


@dataclass(frozen=True, slots=True)
class JobFacts:
    """Everything a card says, gathered from the report (and invoice) it is about."""

    subject_kind: SubjectKind
    technician: str
    client: str
    site: str
    systems: list[str]
    work_date: date
    minutes_spent: int
    what_was_wrong: str | None
    """Faults: the client's description and what the technician found."""
    work_done: str
    parts: list[Part] = field(default_factory=list)
    total: str | None = None
    """Faults: the invoice total, already formatted with its currency."""
    currency: str = "USD"
    """The invoice's currency, which the part amounts are in."""
    return_visit: bool = False
    enrolled_client: bool = False


def template_summary(facts: JobFacts) -> str:
    """A plain card, built without the model."""
    systems = kind_words(facts.systems) or "system"
    if facts.subject_kind == "installation":
        lines = [
            f"{facts.technician} installed the {systems} at {facts.site} for {facts.client}"
            f" on {facts.work_date:%d %b %Y}"
            + (", and enrolled them as a new client." if facts.enrolled_client else "."),
            f"Work done: {facts.work_done}",
        ]
    else:
        lines = [
            f"{facts.technician} resolved a {systems} fault at {facts.site} for {facts.client}"
            f" on {facts.work_date:%d %b %Y}"
            + (" (a return visit)." if facts.return_visit else "."),
        ]
        if facts.what_was_wrong:
            lines.append(f"Found: {facts.what_was_wrong}")
        lines.append(f"Resolved by: {facts.work_done}")
    if facts.parts:
        lines.append("Parts: " + "; ".join(p.description for p in facts.parts) + ".")
    else:
        lines.append("No spare parts were installed.")
    lines.append(f"Time on the job: {duration_words(facts.minutes_spent)}.")
    if facts.total:
        lines.append(f"Invoiced: {facts.total}.")
    return clip("\n".join(lines))


def clip(summary: str) -> str:
    summary = summary.strip()
    if len(summary) <= MAX_SUMMARY_CHARS:
        return summary
    return summary[: MAX_SUMMARY_CHARS - 1].rstrip() + "…"
