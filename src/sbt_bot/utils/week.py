from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sbt_bot.utils.holidays import get_holiday_or_transfer

DAYS_OF_WEEK: tuple[str, ...] = (
    "Понедельник",
    "Вторник",
    "Среда",
    "Четверг",
    "Пятница",
    "Суббота",
)

DAYS_ACCUSATIVE: tuple[str, ...] = (
    "Понедельник",
    "Вторник",
    "Среду",
    "Четверг",
    "Пятницу",
    "Субботу",
)

LESSON_TIMES: dict[int, str] = {
    1: "8:00 - 9:40",
    2: "9:55 - 11:35",
    3: "12:15 - 13:55",
    4: "14:10 - 15:50",
    5: "16:20 - 18:00",
    6: "18:15 - 19:55",
    7: "20:10 - 21:50",
}


def get_current_week(
    dt: datetime | None = None,
    *,
    tz_name: str = "Europe/Minsk",
) -> int:
    """Calculate the current academic week number (1..4) starting from September 1."""
    if dt is None:
        now = datetime.now(ZoneInfo(tz_name)).replace(tzinfo=None)
    else:
        now = dt.replace(tzinfo=None)

    start_year = now.year if now.month >= 9 else now.year - 1
    first_day = datetime(start_year, 9, 1)

    # Late August can already belong to the week containing September 1.
    if now.month == 8:
        september = datetime(now.year, 9, 1)
        if now >= september - timedelta(days=september.weekday()):
            return 1

    if first_day.weekday() == 6:
        # A Sunday opening shares week 1 with the following Monday.
        if now.date() == first_day.date():
            return 1
        start_week = first_day + timedelta(days=1)
    else:
        start_week = first_day - timedelta(days=first_day.weekday())

    return (now - start_week).days // 7 % 4 + 1


def resolve_day_and_week(
    *,
    offset_days: int = 0,
    dt: datetime | None = None,
    tz_name: str = "Europe/Minsk",
) -> tuple[int, int, bool]:
    """Return (day_of_week 0..5, week_number 1..4, shifted_from_sunday).

    If target date falls on Sunday (weekday == 6), shifts forward to Monday (0).
    """
    base = dt if dt is not None else datetime.now(ZoneInfo(tz_name))
    target = base + timedelta(days=offset_days)
    shifted = False
    if target.weekday() == 6:
        target += timedelta(days=1)
        shifted = True
    return target.weekday(), get_current_week(target, tz_name=tz_name), shifted


def get_current_lesson_status(
    dt: datetime | None = None, *, tz_name: str = "Europe/Minsk"
) -> str | None:
    zone = ZoneInfo(tz_name)
    now = dt or datetime.now(zone)
    if now.tzinfo:
        now = now.astimezone(zone)
    if now.weekday() == 6:
        return None

    minute = now.hour * 60 + now.minute
    for num, interval in LESSON_TIMES.items():
        start, end = (_minutes(value) for value in interval.split(" - "))
        if start <= minute < end:
            return f"Сейчас {num} пара (до звонка {end - minute} мин)"
        if 0 < start - minute <= 60:
            return f"До {num} пары: {start - minute} мин"
    return None


def _minutes(value: str) -> int:
    hour, minute = value.split(":")
    return int(hour) * 60 + int(minute)


def format_russian_date(dt: datetime) -> str:
    months = (
        "января", "февраля", "марта", "апреля", "мая", "июня",
        "июля", "августа", "сентября", "октября", "ноября", "декабря",
    )
    return f"{dt.day} {months[dt.month - 1]}"


def get_week_monday(
    week_number: int, dt: datetime | None = None, *, tz_name: str = "Europe/Minsk"
) -> datetime:
    """Find the nearest matching academic week, preferring future weeks on ties."""
    if not 1 <= week_number <= 4:
        raise ValueError("week_number must be between 1 and 4")
    zone = ZoneInfo(tz_name)
    now = dt or datetime.now(zone)
    if now.tzinfo:
        now = now.astimezone(zone)
    monday = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=now.weekday())
    # Check actual weeks because the cycle resets around September 1.
    for offset in (0, 1, -1, 2, -2, 3, -3, 4, -4):
        candidate = monday + timedelta(weeks=offset)
        if get_current_week(candidate, tz_name=tz_name) == week_number:
            return candidate
    raise ValueError("No matching academic week")


def resolve_quick_day(now: datetime, offset: int, tz_name: str) -> tuple[int, int, str, str | None]:
    day_idx, week_num, shifted = resolve_day_and_week(offset_days=offset, dt=now, tz_name=tz_name)
    target = now + timedelta(days=offset + int(shifted))
    holiday_note, override_day = get_holiday_or_transfer(target.date())
    if override_day is not None:
        day_idx = override_day
    notes = []
    if shifted:
        notes.append("Воскресенье — показано расписание на понедельник.")
    if holiday_note:
        notes.append(holiday_note)
    if offset == 0 and not shifted:
        status = get_current_lesson_status(now, tz_name=tz_name)
        if status:
            notes.append(status)
    return day_idx, week_num, format_russian_date(target), "\n".join(notes) or None
