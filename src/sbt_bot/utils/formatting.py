from collections import defaultdict
from collections.abc import Sequence
from html import escape

from sbt_bot.db.models import ScheduleEntry, SessionEntry
from sbt_bot.utils.campus import format_campus_footer
from sbt_bot.utils.week import DAYS_ACCUSATIVE, DAYS_OF_WEEK, LESSON_TIMES

_BADGES = {"ЛК": "🟢 ЛК", "ПЗ": "🔵 ПЗ", "ЛР": "🟣 ЛР", "Ф": "🟡 Ф", "ЛК/ПЗ": "⚪️ ЛК/ПЗ"}


def _format_subject(entry: ScheduleEntry) -> str:
    subject = escape(entry.subject)
    badge = _BADGES.get(entry.lesson_type or "")
    return f"{badge} {subject}" if badge else subject


def _lesson_notes(entry: ScheduleEntry, notes: dict[str, str] | None) -> str:
    subject = entry.subject.casefold()
    return "".join(
        f"\n📝 <i>{escape(text)}</i>"
        for key, text in (notes or {}).items()
        if key and key.casefold() in subject
    )


def _format_lesson_group(
    entries: Sequence[ScheduleEntry], notes: dict[str, str] | None = None
) -> str:
    first = entries[0]
    time_str = first.time_range or LESSON_TIMES.get(first.lesson_number, "")
    header = f"<b><i>{first.lesson_number} пара ({escape(time_str)})</i></b>"

    parts = []
    for entry in entries:
        prefix = f"{entry.subgroup} п/г: " if entry.subgroup else ""
        body = f"{prefix}{_format_subject(entry)}{_format_extra(entry)}"
        parts.append(body + _lesson_notes(entry, notes))
    return f"{header}\n" + "\n".join(parts)


def _format_extra(entry: ScheduleEntry) -> str:
    details = []
    if entry.auditorium:
        details.append(f"ауд. {escape(entry.auditorium)}")
    if entry.teacher:
        details.append(escape(entry.teacher))
    return f" <i>({', '.join(details)})</i>" if details else ""


def format_day_schedule(
    entries: Sequence[ScheduleEntry],
    *,
    day_of_week: int,
    week_number: int,
    group_name: str,
    compact: bool = False,
    note: str | None = None,
    date_label: str | None = None,
    notes: dict[str, str] | None = None,
) -> str:
    """Format a single day's schedule as Telegram HTML."""
    day_title = DAYS_ACCUSATIVE[day_of_week]
    date_suffix = f", {escape(date_label)}" if date_label is not None else ""
    lines = [
        f"<b>Расписание на <i>{day_title}</i>{date_suffix}</b>"
        f" ({week_number} неделя) • "
        f"<b>{escape(group_name)}</b>",
    ]
    if note:
        lines.append(f"<i>{escape(note)}</i>")
    lines.append("")

    if not entries:
        lines.append("Пар нет.")
        return "\n".join(lines)

    if compact:
        for entry in sorted(entries, key=lambda item: (item.lesson_number, item.subgroup)):
            num = entry.lesson_number
            time = escape(entry.time_range or LESSON_TIMES.get(num, ""))
            room = f" (ауд. {escape(entry.auditorium)})" if entry.auditorium else ""
            prefix = f"{entry.subgroup} п/г: " if entry.subgroup else ""
            body = f"<b>{num}.</b> {time} — {prefix}{escape(entry.subject)}{room}"
            lines.append(body + _lesson_notes(entry, notes))
    else:
        by_lesson: dict[int, list[ScheduleEntry]] = defaultdict(list)
        for entry in entries:
            by_lesson[entry.lesson_number].append(entry)

        blocks = [_format_lesson_group(by_lesson[num], notes) for num in sorted(by_lesson)]
        lines.append("\n\n".join(blocks))

    if footer := format_campus_footer(entries):
        lines.extend(["", footer])
    return "\n".join(lines)


def format_week_schedule(
    entries: Sequence[ScheduleEntry],
    *,
    week_number: int,
    group_name: str,
) -> str:
    """Format a full week's schedule as Telegram HTML."""
    header = f"<b>Расписание на неделю ({week_number} неделя)</b> • <b>{escape(group_name)}</b>\n"
    if not entries:
        return f"{header}\nНа эту неделю пар не найдено."

    by_day: dict[int, list[ScheduleEntry]] = defaultdict(list)
    for entry in entries:
        by_day[entry.day_of_week].append(entry)

    day_blocks: list[str] = [header]
    for day_idx in range(len(DAYS_OF_WEEK)):
        day_entries = by_day.get(day_idx, [])
        day_name = DAYS_OF_WEEK[day_idx]
        if not day_entries:
            day_blocks.append(f"<b>📅 {day_name}</b>\nПар нет.")
            continue

        by_lesson: dict[int, list[ScheduleEntry]] = defaultdict(list)
        for entry in day_entries:
            by_lesson[entry.lesson_number].append(entry)

        lesson_lines = []
        for num in sorted(by_lesson):
            slot_entries = by_lesson[num]
            time_str = slot_entries[0].time_range or LESSON_TIMES.get(num, "")
            if len(slot_entries) == 1 and slot_entries[0].subgroup == 0:
                text = f"{_format_subject(slot_entries[0])}{_format_extra(slot_entries[0])}"
            else:
                text = " | ".join(
                    f"{f'{e.subgroup}п/г: ' if e.subgroup else ''}"
                    f"{_format_subject(e)}{_format_extra(e)}"
                    for e in slot_entries
                )
            lesson_lines.append(f"• <b>{num} пара</b> ({escape(time_str)}): {text}")

        lessons = "\n".join(lesson_lines)
        day_blocks.append(f"<b>📅 {day_name}</b>\n<blockquote>{lessons}</blockquote>")

    return "\n\n".join(day_blocks)


def format_teacher_day_schedule(
    rows: Sequence[tuple[ScheduleEntry, str]],
    *,
    query: str,
    day_of_week: int,
    week_number: int,
    date_label: str | None = None,
    note: str | None = None,
) -> str:
    date = f" · {escape(date_label)}" if date_label else ""
    lines = [
        f"<b>Преподаватель: {escape(query)} · неделя {week_number}</b>",
        f"<b>{DAYS_OF_WEEK[day_of_week]}{date}</b>",
    ]
    if note:
        lines.append(f"<i>{escape(note)}</i>")
    lines.extend(_teacher_lesson(entry, group) for entry, group in rows)
    if not rows:
        lines.append("Занятий не найдено.")
    return "\n".join(lines)


def _teacher_lesson(entry: ScheduleEntry, group: str) -> str:
    subgroup = f" ({entry.subgroup} п/г)" if entry.subgroup else ""
    return (
        f"{entry.lesson_number} пара ({escape(entry.time_range)}) · "
        f"{escape(group)}{subgroup} · {_format_subject(entry)}{_format_extra(entry)}"
    )


def format_teacher_schedule(
    rows: Sequence[tuple[ScheduleEntry, str]], *, query: str, week_number: int
) -> str:
    lines = [f"<b>Преподаватель: {escape(query)} · неделя {week_number}</b>"]
    if not rows:
        lines.append("Занятий не найдено.")
    day = None
    for entry, group in rows:
        if day != entry.day_of_week:
            day = entry.day_of_week
            lines.append(f"\n<b>{DAYS_OF_WEEK[day]}</b>")
        lines.append(_teacher_lesson(entry, group))
    return "\n".join(lines)


def format_workload_summary(
    entries: Sequence[ScheduleEntry], *, group_name: str, week_number: int
) -> str:
    days: dict[int, set[int]] = defaultdict(set)
    counts = dict.fromkeys(("ЛК", "ПЗ", "ЛР", "Ф", "Прочие"), 0)
    for entry in entries:
        days[entry.day_of_week].add(entry.lesson_number)
        kind = entry.lesson_type or ""
        counts[kind if kind in counts else "Прочие"] += 1
    gaps = sum(max(slots) - min(slots) + 1 - len(slots) for slots in days.values())
    breakdown = "\n".join(f"{kind}: {count}" for kind, count in counts.items())
    return (
        f"📊 <b>Нагрузка · {escape(group_name)} · {week_number} неделя</b>\n\n"
        f"Всего пар: {len(entries)}\nУчебных дней: {len(days)}\nОкна: {gaps}\n\n{breakdown}"
    )


def format_session_schedule(entries: Sequence[SessionEntry], *, group_name: str) -> str:
    lines = [f"📚 <b>Сессия · {escape(group_name)}</b>"]
    if not entries:
        lines.append("Расписание сессии для этой группы пока не найдено.")
    for entry in entries:
        lines.append(
            f"\n<b>{escape(entry.event_date)} {escape(entry.event_time)}</b> "
            f"{escape(entry.kind)} — {escape(entry.subject)}"
        )
        details = [entry.teacher, f"ауд. {entry.auditorium}" if entry.auditorium else None]
        if any(details):
            lines.append(", ".join(escape(item) for item in details if item))
    return "\n".join(lines)
