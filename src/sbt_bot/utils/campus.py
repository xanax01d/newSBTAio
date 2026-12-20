import re
from collections.abc import Sequence

from sbt_bot.db.models import ScheduleEntry

_CAMPUSES = {
    "к.1": ("Корпус №1", "ул. Ф. Скорины, 8/2"),
    "к.2": ("Корпус №2", "ул. П. Бровки, 14"),
    "с/з": ("Спортивный зал", "ул. Ф. Скорины, 8/2"),
}
_MARKER = re.compile(r"\b(?:к(?:орп)?\.?\s*([12])|с/з)\b", re.I)


def _marker(auditorium: str | None) -> str | None:
    match = _MARKER.search(auditorium or "")
    if not match:
        return None
    return f"к.{match[1]}" if match[1] else "с/з"


def resolve_campus_hint(auditorium: str | None) -> str | None:
    marker = _marker(auditorium)
    return " — ".join(_CAMPUSES[marker]) if marker else None


def format_campus_footer(entries: Sequence[ScheduleEntry]) -> str | None:
    markers = dict.fromkeys(_marker(entry.auditorium) for entry in entries)
    return "\n".join(f"📍 {key}: {_CAMPUSES[key][1]}" for key in markers if key) or None


def format_campuses_guide() -> str:
    lines = ["📍 <b>Корпуса БГАС</b>"]
    for key, (name, address) in _CAMPUSES.items():
        lines.append(f"<b>{key}</b> • {name} — {address}")
    return "\n\n".join(lines)
