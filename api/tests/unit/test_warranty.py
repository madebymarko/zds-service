"""Invariant 2 — the warranty is void the moment a part is replaced."""

from datetime import date

import pytest

from zds.domain.warranty import DEFAULT_WINDOW_DAYS, determine

INSTALLED = date(2026, 1, 1)


def test_recent_install_no_parts_is_covered() -> None:
    out = determine(INSTALLED, date(2026, 1, 13), parts_count=0)
    assert out.applied is True
    assert out.days_elapsed == 12
    assert out.within_window is True
    assert out.reason_text == (
        "Covered by workmanship warranty: resolved 12 day(s) after installation, "
        "inside the 30-day window; and no parts were replaced, so the fault was "
        "workmanship rather than equipment failure."
    )


def test_recent_install_with_a_part_is_equipment_failure() -> None:
    """Inside the window, but a part was replaced. Not covered."""
    out = determine(INSTALLED, date(2026, 1, 13), parts_count=1)
    assert out.applied is False
    assert out.within_window is True
    assert "1 part(s) were replaced" in out.reason_text
    assert "equipment failure rather than workmanship" in out.reason_text
    assert "inside the 30-day window" in out.reason_text


def test_old_install_no_parts_is_not_covered() -> None:
    out = determine(INSTALLED, date(2027, 2, 6), parts_count=0)
    assert out.applied is False
    assert out.days_elapsed == 401
    assert out.within_window is False
    assert "outside the 30-day window" in out.reason_text
    assert "no parts were replaced" in out.reason_text


def test_reason_text_matches_the_specified_example() -> None:
    """The exact sentence the build spec requires on a disputed charge."""
    out = determine(INSTALLED, date(2027, 2, 6), parts_count=1)
    assert out.reason_text == (
        "Not covered by workmanship warranty: resolved 401 day(s) after installation, "
        "outside the 30-day window; and 1 part(s) were replaced, so the fault was "
        "equipment failure rather than workmanship."
    )


@pytest.mark.parametrize("parts_count", [0, 1, 7])
def test_reason_text_always_names_every_factor(parts_count: int) -> None:
    """Covered or not, the record names days elapsed, the window, and the parts."""
    out = determine(INSTALLED, date(2026, 1, 20), parts_count=parts_count)
    assert "19 day(s) after installation" in out.reason_text
    assert "30-day window" in out.reason_text
    assert ("no parts were replaced" in out.reason_text) == (parts_count == 0)
    if parts_count:
        assert f"{parts_count} part(s) were replaced" in out.reason_text


def test_the_window_boundary_is_inclusive() -> None:
    assert determine(INSTALLED, date(2026, 1, 31), parts_count=0).applied is True
    assert determine(INSTALLED, date(2026, 1, 31), parts_count=0).days_elapsed == 30
    assert determine(INSTALLED, date(2026, 2, 1), parts_count=0).applied is False
    assert determine(INSTALLED, date(2026, 2, 1), parts_count=0).days_elapsed == 31


def test_same_day_resolution_is_covered() -> None:
    out = determine(INSTALLED, INSTALLED, parts_count=0)
    assert out.applied is True
    assert out.days_elapsed == 0


def test_window_is_configurable() -> None:
    out = determine(INSTALLED, date(2026, 3, 1), parts_count=0, window_days=90)
    assert out.applied is True
    assert "90-day window" in out.reason_text
    assert out.window_days == 90


def test_default_window_is_thirty_days() -> None:
    assert DEFAULT_WINDOW_DAYS == 30


@pytest.mark.parametrize(
    ("parts_count", "window_days"),
    [(-1, 30), (0, -1)],
)
def test_nonsense_arguments_are_rejected(parts_count: int, window_days: int) -> None:
    with pytest.raises(ValueError):
        determine(INSTALLED, date(2026, 1, 2), parts_count=parts_count, window_days=window_days)
