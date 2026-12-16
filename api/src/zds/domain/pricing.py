"""Fee schedule resolution and invoice totals.

Pure functions. All money is integer minor units (cents) — no float touches a
price anywhere in this system.

Two rules this module exists to hold:

- **The quote pins the fee schedule version**, and the invoice reads the pinned
  version. ``fee_schedules`` is append-only, so changing the call-out fee
  inserts a new row and history never rewrites itself.
- **A reopened fault carries no second call-out fee.** Parts on a reopened fault
  are still charged.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from zds.domain.errors import InvalidRequest
from zds.domain.warranty import WarrantyOutcome


@dataclass(frozen=True, slots=True)
class FeeSchedule:
    """One append-only row of ``fee_schedules``."""

    version: int
    effective_from: date
    call_out_fee: int
    """Minor units (cents)."""
    currency: str


@dataclass(frozen=True, slots=True)
class InvoiceTotals:
    """What goes on the invoice, and why."""

    call_out_amount: int
    parts_amount: int
    total: int
    currency: str
    warranty_applied: bool
    reason_text: str


def resolve_fee_schedule(schedules: Iterable[FeeSchedule], on: date) -> FeeSchedule:
    """The fee schedule in force on ``on``.

    The latest row whose ``effective_from`` is on or before that date; where two
    share a date, the higher version wins, since ``version`` is monotonic.
    """
    in_force = [s for s in schedules if s.effective_from <= on]
    if not in_force:
        raise InvalidRequest(f"no fee schedule is in force on {on.isoformat()}")
    return max(in_force, key=lambda s: (s.effective_from, s.version))


def compute_invoice(
    call_out_fee: int,
    part_costs: Sequence[int],
    warranty: WarrantyOutcome,
    currency: str,
    call_out_waived: bool = False,
) -> InvoiceTotals:
    """Total a closed job.

    Args:
        call_out_fee: From the fee schedule version **pinned on the quote**, never
            the current one.
        part_costs: Cost of each part logged against the fault, in minor units.
        warranty: The outcome from ``zds.domain.warranty.determine``, decided by
            the parts the technician logged.
        currency: From the same pinned fee schedule row.
        call_out_waived: True for a reopened fault, which carries no second
            call-out fee. Its parts are still charged.
    """
    if call_out_fee < 0:
        raise ValueError("call_out_fee cannot be negative")
    if any(c < 0 for c in part_costs):
        raise ValueError("part costs cannot be negative")
    if len(part_costs) != warranty.parts_count:
        raise ValueError(
            f"part_costs has {len(part_costs)} entries but the warranty outcome "
            f"was determined from {warranty.parts_count}"
        )

    reasons = [warranty.reason_text]

    if call_out_waived:
        call_out_amount = 0
        reasons.append(
            "The call-out was not charged: this fault was reopened from an earlier "
            "one, which carries no second call-out fee."
        )
    elif warranty.applied:
        call_out_amount = 0
    else:
        call_out_amount = call_out_fee

    parts_amount = sum(part_costs)

    return InvoiceTotals(
        call_out_amount=call_out_amount,
        parts_amount=parts_amount,
        total=call_out_amount + parts_amount,
        currency=currency,
        warranty_applied=warranty.applied,
        reason_text=" ".join(reasons),
    )
