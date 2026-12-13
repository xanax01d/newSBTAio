from datetime import datetime

from sbt_bot.utils.week import get_current_week, resolve_day_and_week


def test_week_containing_september_1() -> None:
    assert get_current_week(datetime(2026, 8, 30)) == 4
    assert get_current_week(datetime(2026, 8, 31)) == 1
    assert get_current_week(datetime(2026, 9, 1)) == 1
    assert get_current_week(datetime(2026, 9, 6, 23, 59)) == 1


def test_september_1_on_sunday() -> None:
    assert get_current_week(datetime(2024, 9, 1)) == 1
    assert get_current_week(datetime(2024, 9, 2)) == 1
    assert get_current_week(datetime(2024, 9, 9)) == 2


def test_four_week_cycle_wraps() -> None:
    assert get_current_week(datetime(2026, 9, 7)) == 2
    assert get_current_week(datetime(2026, 9, 14)) == 3
    assert get_current_week(datetime(2026, 9, 21)) == 4
    assert get_current_week(datetime(2026, 9, 28)) == 1


def test_resolve_day_shifts_sunday_to_monday() -> None:
    sunday = datetime(2026, 12, 20, 12, 0)
    assert get_current_week(sunday) == 4
    assert get_current_week(datetime(2026, 12, 21)) == 1
    assert resolve_day_and_week(dt=sunday) == (0, 1, True)
