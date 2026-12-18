from datetime import date, datetime

from sbt_bot.utils.holidays import get_holiday_or_transfer
from sbt_bot.utils.week import (
    format_russian_date,
    get_current_lesson_status,
    get_current_week,
    get_week_monday,
    resolve_day_and_week,
    resolve_quick_day,
)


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


def test_current_lesson_status() -> None:
    status = get_current_lesson_status
    assert status(datetime(2026, 12, 21, 8, 30)) == "Сейчас 1 пара (до звонка 70 мин)"
    assert status(datetime(2026, 12, 21, 9, 40)) == "До 2 пары: 15 мин"
    assert status(datetime(2026, 12, 19, 7)) == "До 1 пары: 60 мин"
    assert status(datetime(2026, 12, 21, 6, 59)) is None
    assert status(datetime(2026, 12, 20, 8, 30)) is None
    assert status(datetime(2026, 12, 21, 21, 50)) is None


def test_nearest_week_monday() -> None:
    now = datetime(2026, 12, 22, 12)
    assert format_russian_date(get_week_monday(1, now)) == "21 декабря"
    assert get_week_monday(4, now) == datetime(2026, 12, 14)
    assert get_week_monday(3, now) == datetime(2027, 1, 4)


def test_holiday_or_transfer() -> None:
    assert get_holiday_or_transfer(date(2026, 1, 2)) == ("Новый год", None)
    assert get_holiday_or_transfer(date(2026, 4, 25)) == ("Перенос рабочего дня.", 0)
    assert get_holiday_or_transfer(date(2026, 4, 24)) == (None, None)


def test_quick_day_notes() -> None:
    day, _, label, note = resolve_quick_day(datetime(2026, 4, 25, 8), 0, "Europe/Minsk")
    assert day == 0 and label == "25 апреля"
    assert note and "Перенос" in note and "Сейчас" in note
    _, _, _, note = resolve_quick_day(datetime(2023, 12, 31), 0, "Europe/Minsk")
    assert note and "Воскресенье" in note and "Новый год" in note
