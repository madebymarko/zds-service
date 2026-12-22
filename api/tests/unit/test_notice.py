"""The charge notice, Revision 2's first rule."""

from datetime import date

from zds.domain.notice import charge_notice, format_money
from zds.domain.pricing import FeeSchedule

STANDARD = FeeSchedule(
    version=3, effective_from=date(2026, 1, 1), call_out_fee=4500, currency="USD"
)


def test_names_the_standard_rate_and_the_parts() -> None:
    text = charge_notice(STANDARD)
    assert "USD 45.00" in text
    assert "spare parts" in text
    assert "may be charged" in text
    assert "technician confirms the final amount" in text


def test_reads_without_a_fee_schedule() -> None:
    text = charge_notice(None)
    assert "may be charged" in text
    assert "spare parts" in text
    assert "USD" not in text


def test_a_return_visit_waives_the_call_out_but_not_parts() -> None:
    text = charge_notice(STANDARD, repeat_visit=True)
    assert "no second call-out" in text
    assert "spare parts" in text
    assert "45.00" not in text


def test_format_money_is_integer_cents() -> None:
    assert format_money(0, "USD") == "USD 0.00"
    assert format_money(5, "USD") == "USD 0.05"
    assert format_money(123456, "USD") == "USD 1,234.56"
