"""Fee schedule resolution: the schedule row in force on a day.

Pure functions. ``fee_schedules`` is append-only, so history never rewrites
itself. Since 2026-12-23 the technician sets the call-out on each invoice
(``zds.domain.invoicing``); the schedule supplies only the currency.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from zds.domain.errors import InvalidRequest


@dataclass(frozen=True, slots=True)
class FeeSchedule:
    """One append-only row of ``fee_schedules``."""

    version: int
    effective_from: date
    call_out_fee: int
    """Minor units (cents)."""
    currency: str


def resolve_fee_schedule(schedules: Iterable[FeeSchedule], on: date) -> FeeSchedule:
    """The fee schedule in force on ``on``.

    The latest row whose ``effective_from`` is on or before that date; where two
    share a date, the higher version wins, since ``version`` is monotonic.
    """
    in_force = [s for s in schedules if s.effective_from <= on]
    if not in_force:
        raise InvalidRequest(f"no fee schedule is in force on {on.isoformat()}")
    return max(in_force, key=lambda s: (s.effective_from, s.version))
