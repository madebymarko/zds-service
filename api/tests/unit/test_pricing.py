"""Fee schedule resolution and invoice totals."""

from datetime import date

import pytest

from zds.domain.errors import InvalidRequest
from zds.domain.pricing import FeeSchedule, compute_invoice, resolve_fee_schedule
from zds.domain.warranty import determine

INSTALLED = date(2026, 1, 1)

V1 = FeeSchedule(version=1, effective_from=date(2025, 1, 1), call_out_fee=45000, currency="ZAR")
V2 = FeeSchedule(version=2, effective_from=date(2026, 6, 1), call_out_fee=55000, currency="ZAR")
V3 = FeeSchedule(version=3, effective_from=date(2027, 1, 1), call_out_fee=60000, currency="ZAR")
SCHEDULES = [V1, V2, V3]


class TestResolveFeeSchedule:
    def test_picks_the_version_in_force_on_the_day(self) -> None:
        assert resolve_fee_schedule(SCHEDULES, date(2026, 5, 31)) == V1
        assert resolve_fee_schedule(SCHEDULES, date(2026, 6, 1)) == V2
        assert resolve_fee_schedule(SCHEDULES, date(2026, 12, 31)) == V2
        assert resolve_fee_schedule(SCHEDULES, date(2027, 6, 1)) == V3

    def test_order_of_the_rows_does_not_matter(self) -> None:
        assert resolve_fee_schedule(reversed(SCHEDULES), date(2026, 7, 1)) == V2

    def test_a_date_before_every_schedule_is_an_error(self) -> None:
        with pytest.raises(InvalidRequest):
            resolve_fee_schedule(SCHEDULES, date(2024, 1, 1))

    def test_a_later_version_on_the_same_day_wins(self) -> None:
        same_day = FeeSchedule(
            version=4, effective_from=date(2027, 1, 1), call_out_fee=65000, currency="ZAR"
        )
        assert resolve_fee_schedule([*SCHEDULES, same_day], date(2027, 1, 1)) == same_day


class TestComputeInvoice:
    def test_recent_install_no_parts_costs_nothing(self) -> None:
        warranty = determine(INSTALLED, date(2026, 1, 10), parts_count=0)
        inv = compute_invoice(V1.call_out_fee, [], warranty, V1.currency)
        assert inv.call_out_amount == 0
        assert inv.parts_amount == 0
        assert inv.total == 0
        assert inv.warranty_applied is True
        assert "Covered by workmanship warranty" in inv.reason_text

    def test_recent_install_with_a_part_is_charged_in_full(self) -> None:
        warranty = determine(INSTALLED, date(2026, 1, 10), parts_count=1)
        inv = compute_invoice(V1.call_out_fee, [12500], warranty, V1.currency)
        assert inv.call_out_amount == 45000
        assert inv.parts_amount == 12500
        assert inv.total == 57500
        assert inv.warranty_applied is False
        assert "equipment failure" in inv.reason_text

    def test_old_install_is_charged(self) -> None:
        warranty = determine(INSTALLED, date(2027, 2, 6), parts_count=0)
        inv = compute_invoice(V1.call_out_fee, [], warranty, V1.currency)
        assert inv.call_out_amount == 45000
        assert inv.total == 45000
        assert inv.warranty_applied is False

    def test_a_reopened_fault_carries_no_second_call_out_fee(self) -> None:
        warranty = determine(INSTALLED, date(2027, 2, 6), parts_count=0)
        inv = compute_invoice(V1.call_out_fee, [], warranty, V1.currency, call_out_waived=True)
        assert inv.call_out_amount == 0
        assert inv.total == 0
        assert "no second call-out fee" in inv.reason_text

    def test_parts_on_a_reopened_fault_are_still_charged(self) -> None:
        warranty = determine(INSTALLED, date(2027, 2, 6), parts_count=2)
        inv = compute_invoice(
            V1.call_out_fee, [12500, 3000], warranty, V1.currency, call_out_waived=True
        )
        assert inv.call_out_amount == 0
        assert inv.parts_amount == 15500
        assert inv.total == 15500

    def test_the_reason_text_is_always_populated(self) -> None:
        for parts, resolved in [
            (0, date(2026, 1, 5)),
            (1, date(2026, 1, 5)),
            (0, date(2027, 1, 5)),
        ]:
            warranty = determine(INSTALLED, resolved, parts_count=parts)
            inv = compute_invoice(V1.call_out_fee, [100] * parts, warranty, V1.currency)
            assert inv.reason_text
            assert "workmanship warranty" in inv.reason_text

    def test_totals_are_integer_minor_units(self) -> None:
        warranty = determine(INSTALLED, date(2027, 1, 5), parts_count=1)
        inv = compute_invoice(V1.call_out_fee, [1], warranty, V1.currency)
        assert isinstance(inv.call_out_amount, int)
        assert isinstance(inv.parts_amount, int)
        assert isinstance(inv.total, int)

    def test_part_costs_must_match_the_warranty_part_count(self) -> None:
        warranty = determine(INSTALLED, date(2026, 1, 5), parts_count=0)
        with pytest.raises(ValueError, match="part_costs has 1 entries"):
            compute_invoice(V1.call_out_fee, [500], warranty, V1.currency)

    def test_negative_money_is_rejected(self) -> None:
        warranty = determine(INSTALLED, date(2026, 1, 5), parts_count=1)
        with pytest.raises(ValueError):
            compute_invoice(-1, [500], warranty, V1.currency)
        with pytest.raises(ValueError):
            compute_invoice(V1.call_out_fee, [-500], warranty, V1.currency)


def test_changing_the_fee_does_not_alter_an_existing_quote() -> None:
    """The quote pins a version; the invoice reads the pinned one, never 'current'."""
    pinned = resolve_fee_schedule(SCHEDULES, date(2026, 2, 1))
    assert pinned == V1

    later = FeeSchedule(
        version=5, effective_from=date(2026, 3, 1), call_out_fee=99000, currency="ZAR"
    )
    assert resolve_fee_schedule([*SCHEDULES, later], date(2026, 4, 1)) == later

    warranty = determine(INSTALLED, date(2026, 4, 1), parts_count=0)
    inv = compute_invoice(pinned.call_out_fee, [], warranty, pinned.currency)
    assert inv.call_out_amount == 45000, "the invoice must use the pinned 45000, not 99000"
    assert inv.total == 45000
