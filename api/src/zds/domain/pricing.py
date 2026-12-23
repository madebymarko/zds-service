"""Fee schedule resolution: the standard rate in force on a day.

Pure functions. All money is integer minor units (cents). ``fee_schedules`` is
append-only, so changing the call-out fee inserts a new row and history never
rewrites itself. The standard rate is what the charge notice quotes and what
the technician's invoice form starts from; the invoice itself is written by
the technician (``zds.domain.invoicing``).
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
