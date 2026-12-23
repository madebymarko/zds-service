"""The charge notice, Revision 2's first rule."""

from zds.domain.notice import charge_notice, format_money


def test_says_a_call_out_and_parts_may_be_charged_but_names_no_amount() -> None:
    text = charge_notice()
    assert "call-out fee may be charged" in text
    assert "spare parts" in text
    assert "on the invoice once the fault is resolved" in text
    assert "USD" not in text
    assert not any(ch.isdigit() for ch in text)


def test_a_return_visit_waives_the_call_out_but_not_parts() -> None:
    text = charge_notice(repeat_visit=True)
    assert "no second call-out" in text
    assert "spare parts" in text


def test_the_two_notices_differ() -> None:
    """``POST /faults`` and the reopen route each accept only their own."""
    assert charge_notice() != charge_notice(repeat_visit=True)


def test_format_money_is_integer_cents() -> None:
    assert format_money(0, "USD") == "USD 0.00"
    assert format_money(5, "USD") == "USD 0.05"
    assert format_money(123456, "USD") == "USD 1,234.56"
