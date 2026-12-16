"""The workmanship warranty.

Invariant 2 — the workmanship warranty is void the moment a part is replaced.

Within ``window_days`` of installation, a fault fixed with no part replaced is
free. Replace a part and the fault was equipment failure rather than
workmanship: the client pays the call-out and the part.

Nobody knows whether a part is needed until a technician looks, so the warranty
is **not** settled at quote time. It is decided by the parts logged when the job
is closed. This module is a pure function over those facts — no database, no
clock, no configuration beyond its arguments.

The reason text is generated for both outcomes, covered and not, and names every
factor that was considered, so a disputed charge can be answered from the record.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

DEFAULT_WINDOW_DAYS = 30


@dataclass(frozen=True, slots=True)
class WarrantyOutcome:
    """The determination, and the sentence that goes on the invoice."""

    applied: bool
    reason_text: str
    days_elapsed: int
    within_window: bool
    parts_count: int
    window_days: int


def determine(
    installed_on: date,
    resolved_on: date,
    parts_count: int,
    window_days: int = DEFAULT_WINDOW_DAYS,
) -> WarrantyOutcome:
    """Decide whether the workmanship warranty covers this fault.

    Args:
        installed_on: The day the installation went in. The warranty clock runs
            from here, counted in whole days.
        resolved_on: The day the technician resolved the fault.
        parts_count: How many parts were logged against the fault. Any part at
            all makes it equipment failure.
        window_days: The warranty window. Defaults to 30 days.

    Returns:
        The outcome, carrying the full reason text for the invoice.
    """
    if parts_count < 0:
        raise ValueError("parts_count cannot be negative")
    if window_days < 0:
        raise ValueError("window_days cannot be negative")

    days_elapsed = (resolved_on - installed_on).days
    within_window = days_elapsed <= window_days
    no_parts = parts_count == 0
    applied = within_window and no_parts

    timing = (
        f"resolved {days_elapsed} day(s) after installation, "
        f"{'inside' if within_window else 'outside'} the {window_days}-day window"
    )
    if no_parts:
        parts = (
            "and no parts were replaced, so the fault was workmanship rather than equipment failure"
        )
    else:
        parts = (
            f"and {parts_count} part(s) were replaced, so the fault was "
            "equipment failure rather than workmanship"
        )

    verdict = (
        "Covered by workmanship warranty" if applied else "Not covered by workmanship warranty"
    )
    reason_text = f"{verdict}: {timing}; {parts}."

    return WarrantyOutcome(
        applied=applied,
        reason_text=reason_text,
        days_elapsed=days_elapsed,
        within_window=within_window,
        parts_count=parts_count,
        window_days=window_days,
    )
