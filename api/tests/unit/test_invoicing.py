"""The invoice the technician writes: what it must satisfy, and its totals."""

import pytest

from zds.domain.errors import InvalidRequest
from zds.domain.invoicing import LineKind, Part, write

STANDARD = 45_000


def written(**overrides):  # type: ignore[no-untyped-def]
    args = {
        "call_out": STANDARD,
        "parts": [],
        "warranty_applied": False,
        "reason": None,
        "return_visit": False,
        "currency": "USD",
    }
    return write(**(args | overrides))


class TestTotals:
    def test_call_out_and_parts_add_up_in_cents(self) -> None:
        invoice = written(parts=[Part("Capacitor", 12_500), Part("Battery", 1_550)])
        assert invoice.call_out_amount == STANDARD
        assert invoice.parts_amount == 14_050
        assert invoice.total == 59_050
        assert all(isinstance(line.amount, int) for line in invoice.lines)

    def test_the_call_out_is_the_first_line_then_each_part_in_order(self) -> None:
        invoice = written(parts=[Part("Capacitor", 12_500), Part("Battery", 1_550)])
        assert [(line.kind, line.description) for line in invoice.lines] == [
            (LineKind.call_out, "Call-out"),
            (LineKind.part, "Capacitor"),
            (LineKind.part, "Battery"),
        ]

    def test_the_currency_travels_with_the_amount(self) -> None:
        assert written(currency="ZAR", reason="Rand site.").currency == "ZAR"


class TestReasons:
    def test_the_standard_invoice_needs_no_reason_and_still_has_one(self) -> None:
        invoice = written(parts=[Part("Capacitor", 12_500)])
        assert invoice.reason_text == "Call-out of USD 450.00, plus 1 spare part installed."

    def test_no_parts_says_so(self) -> None:
        assert "no spare parts" in written().reason_text

    def test_warranty_needs_a_reason(self) -> None:
        with pytest.raises(InvalidRequest, match="warranty"):
            written(call_out=0, warranty_applied=True)
        with pytest.raises(InvalidRequest):
            written(call_out=0, warranty_applied=True, reason="   ")

    def test_warranty_with_a_reason_is_recorded_as_given(self) -> None:
        invoice = written(call_out=0, warranty_applied=True, reason=" Our wiring fault. ")
        assert invoice.warranty_applied is True
        assert invoice.reason_text == "Our wiring fault."
        assert invoice.total == 0

    def test_any_call_out_on_a_first_visit_needs_no_reason(self) -> None:
        """The technician sets the call-out; there is no standard to depart from."""
        assert written(call_out=30_000).reason_text.startswith("Call-out of USD 300.00")
        assert written(call_out=0).reason_text.startswith("No call-out")

    def test_charging_a_call_out_on_a_return_visit_needs_a_reason(self) -> None:
        with pytest.raises(InvalidRequest, match="return visit"):
            written(call_out=STANDARD, return_visit=True)
        assert written(call_out=STANDARD, return_visit=True, reason="New fault found.").total
        assert written(call_out=0, return_visit=True).reason_text.startswith("No call-out")


class TestRefused:
    def test_negative_money(self) -> None:
        with pytest.raises(InvalidRequest):
            written(call_out=-1)
        with pytest.raises(InvalidRequest):
            written(parts=[Part("Capacitor", -100)])

    def test_an_absurd_amount(self) -> None:
        with pytest.raises(InvalidRequest):
            written(parts=[Part("Capacitor", 100_000_001)])

    def test_a_part_with_no_description(self) -> None:
        with pytest.raises(InvalidRequest, match="description"):
            written(parts=[Part("  ", 100)])
