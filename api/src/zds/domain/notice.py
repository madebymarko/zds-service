"""The charge notice: Revision 2's first rule.

No fault is logged without it. Before the client taps "Log the fault", the app
shows this text. ``POST /faults`` records exactly the text that was shown, and
refuses a report whose text does not match what the server would show now.

The server builds the notice, never the chatbot, so it reads the same whether
or not ``ANTHROPIC_API_KEY`` is set. It is a notice, not a quote: it names no
amount, and the technician sets the call-out fee and the total on the invoice.
"""

from __future__ import annotations


def format_money(amount_cents: int, currency: str) -> str:
    """``USD 45.00``. Integer cents in, never a float out of anything but display."""
    return f"{currency} {amount_cents // 100:,}.{amount_cents % 100:02d}"


def charge_notice(*, repeat_visit: bool = False) -> str:
    """What the client is told before they log the fault.

    It names no amount: the technician sets the call-out fee on the invoice once
    the fault is resolved (the owner's decision, 2026-12-23).

    Args:
        repeat_visit: The fault reopens one the client said was not fixed. No
            second call-out is normally charged.
    """
    final = "The technician confirms the final amount on the invoice once the fault is resolved."
    if repeat_visit:
        return (
            "This is a return visit for a fault that was not fixed, so no second call-out "
            f"fee is normally charged. You will still be charged for any spare parts "
            f"installed. {final}"
        )
    return f"A call-out fee may be charged, plus the cost of any spare parts installed. {final}"
