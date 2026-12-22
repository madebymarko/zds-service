"""The charge notice: Revision 2's first rule.

No fault is logged without it. Before the client taps "Log the fault", the app
shows this text. ``POST /faults`` records exactly the text that was shown, and
refuses a report whose text does not match what the server would show now.

The server builds the notice from the fee schedule, never the chatbot, so it
reads the same whether or not ``ANTHROPIC_API_KEY`` is set. It is a notice, not
a quote: the technician writes the invoice and confirms the final amount.
"""

from __future__ import annotations

from zds.domain.pricing import FeeSchedule


def format_money(amount_cents: int, currency: str) -> str:
    """``USD 45.00``. Integer cents in, never a float out of anything but display."""
    return f"{currency} {amount_cents // 100:,}.{amount_cents % 100:02d}"


def charge_notice(standard: FeeSchedule | None, *, repeat_visit: bool = False) -> str:
    """What the client is told the visit may cost, before they log the fault.

    Args:
        standard: The fee schedule in force today, or ``None`` if there is
            none. Reporting never fails for want of a fee schedule; the notice
            just leaves the rate out.
        repeat_visit: The fault reopens one the client said was not fixed. No
            second call-out is normally charged.
    """
    parts = "plus the cost of any spare parts installed"
    final = "The technician confirms the final amount on the invoice."

    if repeat_visit:
        return (
            "This is a return visit for a fault that was not fixed, so no second call-out "
            f"fee is normally charged. You will still be charged for any spare parts "
            f"installed. {final}"
        )
    if standard is None:
        return f"A call-out fee may be charged, {parts}. {final}"
    rate = format_money(standard.call_out_fee, standard.currency)
    return f"A call-out fee may be charged (standard rate {rate}), {parts}. {final}"
