import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from uuid import NAMESPACE_URL, uuid5

from sbt_bot.db.models import ScheduleEntry
from sbt_bot.utils.week import LESSON_TIMES


def _escape(text: str) -> str:
    text = text.replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;")
    return re.sub(r"\r\n?|\n", r"\\n", text)


def _fold(line: str) -> bytes:
    """Fold at 75 octets without splitting UTF-8 characters."""
    result = bytearray()
    width = 0
    for char in line:
        encoded = char.encode()
        if width + len(encoded) > 75:
            result.extend(b"\r\n ")
            width = 1
        result.extend(encoded)
        width += len(encoded)
    return bytes(result)


def _event_time(day: datetime, value: str) -> str:
    hour, minute = map(int, re.split("[:.]", value))
    dt = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if dt.tzinfo:
        return dt.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return dt.strftime("%Y%m%dT%H%M%S")


def build_week_ics(
    entries: Sequence[ScheduleEntry], *, group_name: str, week_number: int, week_monday: datetime
) -> bytes:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//SBT Bot//Schedule//RU",
        f"X-WR-CALNAME:{_escape(group_name)} — {week_number} неделя",
    ]
    for entry in entries:
        day = week_monday + timedelta(days=entry.day_of_week)
        times = re.findall(r"\d{1,2}[:.]\d{2}", entry.time_range or "")
        if len(times) != 2:
            times = LESSON_TIMES[entry.lesson_number].split(" - ")
        start, end = (_event_time(day, value) for value in times)
        summary = " ".join(filter(None, (entry.lesson_type, entry.subject)))
        identity = f"{group_name}/{start}/{entry.subgroup}/{summary}/{entry.auditorium}"
        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{uuid5(NAMESPACE_URL, identity)}@sbt-bot",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{start}",
            f"DTEND:{end}",
            f"SUMMARY:{_escape(summary)}",
        ])
        if entry.auditorium:
            lines.append(f"LOCATION:{_escape(entry.auditorium)}")
        details = [entry.teacher] if entry.teacher else []
        if entry.subgroup:
            details.append(f"Подгруппа {entry.subgroup}")
        if details:
            lines.append("DESCRIPTION:" + _escape("\n".join(details)))
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return b"\r\n".join(map(_fold, lines)) + b"\r\n"
