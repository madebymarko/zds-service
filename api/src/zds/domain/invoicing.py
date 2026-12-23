"""The invoice the technician writes, and what it must satisfy.

Pure functions. All money is integer minor units (cents).

Revision 2, rule 2: the technician sets the call-out (prefilled from the
standard rate, or 0 on a reopened fault), lists each part with its cost, and
decides whether warranty applies. There is no automatic warranty rule. A
reason is required whenever the invoice departs from what the client was told
to expect: warranty applied, or a call-out other than the expected one.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from zds.domain.errors import InvalidRequest
from zds.domain.notice import format_money


class LineKind(StrEnum):
    call_out = "call_out"
    part = "part"


@dataclass(frozen=True, slots=True)
class Part:
    description: str
    amount: int
    """Minor units (cents)."""


@dataclass(frozen=True, slots=True)
class Line:
    kind: LineKind
    description: str
    amount: int


@dataclass(frozen=True, slots=True)
class WrittenInvoice:
    """What goes on the invoice: the lines, the totals and the reason."""

    lines: tuple[Line, ...]
    call_out_amount: int
    parts_amount: int
    total: int
    currency: str
    warranty_applied: bool
    reason_text: str


MAX_AMOUNT = 100_000_000
"""USD 1,000,000.00. Anything above is a typing slip, not an invoice."""


def expected_call_out(standard_fee: int, *, reopened: bool) -> int:
    """What the form prefills, and what needs no reason: 0 on a return visit."""
    return 0 if reopened else standard_fee


def write(
    *,
    call_out: int,
    parts: Sequence[Part],
    warranty_applied: bool,
    reason: str | None,
    expected_call_out: int,
    currency: str,
) -> WrittenInvoice:
    """Check the technician's invoice and total it.

    Raises:
        InvalidRequest: A negative or absurd amount, a part with no description,
            or no reason where one is required.
    """
    if not 0 <= call_out <= MAX_AMOUNT:
        raise InvalidRequest("the call-out fee must be between 0 and 1,000,000.00")
    for part in parts:
        if not part.description.strip():
            raise InvalidRequest("every part needs a description")
        if not 0 <= part.amount <= MAX_AMOUNT:
            raise InvalidRequest(f"the cost of {part.description!r} is out of range")

    reason = (reason or "").strip()
    departs = call_out != expected_call_out
    if (warranty_applied or departs) and not reason:
        if warranty_applied:
            raise InvalidRequest("say why warranty applies")
        raise InvalidRequest(
            f"the call-out differs from the expected "
            f"{format_money(expected_call_out, currency)}; say why"
        )
    if not reason:
        reason = _default_reason(call_out, len(parts), currency)

    lines = [Line(LineKind.call_out, "Call-out", call_out)]
    lines += [Line(LineKind.part, p.description.strip(), p.amount) for p in parts]
    parts_amount = sum(p.amount for p in parts)

    return WrittenInvoice(
        lines=tuple(lines),
        call_out_amount=call_out,
        parts_amount=parts_amount,
        total=call_out + parts_amount,
        currency=currency,
        warranty_applied=warranty_applied,
        reason_text=reason,
    )


def _default_reason(call_out: int, part_count: int, currency: str) -> str:
    """The reason text is never empty. When nothing departed, it says so plainly."""
    call_out_words = (
        "No call-out fee" if call_out == 0 else f"Call-out of {format_money(call_out, currency)}"
    )
    if part_count == 0:
        return f"{call_out_words}; no spare parts were installed."
    noun = "part" if part_count == 1 else "parts"
    return f"{call_out_words}, plus {part_count} spare {noun} installed."
