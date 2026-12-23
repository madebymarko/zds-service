"""Fee schedule resolution: which standard rate is in force on a day."""

from datetime import date

import pytest

from zds.domain.errors import InvalidRequest
from zds.domain.pricing import FeeSchedule, resolve_fee_schedule

V1 = FeeSchedule(version=1, effective_from=date(2025, 1, 1), call_out_fee=45000, currency="USD")
V2 = FeeSchedule(version=2, effective_from=date(2026, 6, 1), call_out_fee=55000, currency="USD")
V3 = FeeSchedule(version=3, effective_from=date(2027, 1, 1), call_out_fee=60000, currency="USD")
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
            version=4, effective_from=date(2027, 1, 1), call_out_fee=65000, currency="USD"
        )
        assert resolve_fee_schedule([*SCHEDULES, same_day], date(2027, 1, 1)) == same_day
