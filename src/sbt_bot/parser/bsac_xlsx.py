import re
from datetime import date, datetime, time
from io import BytesIO

import httpx
from openpyxl import load_workbook

from sbt_bot.db.repositories import ParsedLessonDTO
from sbt_bot.parser.bsac_pdf import BsacScheduleSource, ScheduleLink, normalize_group_name
from sbt_bot.parser.bsac_xls import discover_excel_links
from sbt_bot.utils.week import LESSON_TIMES, get_current_week

_STARTS = {interval.split()[0]: number for number, interval in LESSON_TIMES.items()}
_TYPE = re.compile(r"^(?:\d+\s*)?(ЛК/ПЗ|ЛК|ПЗ|ЛР|Ф)\s*,\s*", re.I)


def _details(text: str) -> tuple[str, str | None, str | None, str | None]:
    prefix = _TYPE.match(text)
    lesson_type = prefix[1].upper() if prefix else None
    parts = [part.strip() for part in _TYPE.sub("", text, count=1).split(",") if part.strip()]
    if not parts:
        return "", None, None, lesson_type
    subject = parts.pop(0)
    room = None
    if parts and (
        len(parts) > 1 or re.match(r"ауд\.?", parts[-1], re.I) or re.search(r"\d", parts[-1])
    ):
        room = re.sub(r"^ауд\.?\s*", "", parts.pop(), flags=re.I)
    return subject, ", ".join(parts) or None, room, lesson_type


def _half_text(cells: tuple) -> str:
    for value in cells:
        text = " ".join(str(value or "").split())
        if text and text not in {"-", "—"}:
            return text
    return ""


def parse_xlsx_bytes(
    data: bytes, *, stage: str, default_course: int | None = None
) -> list[ParsedLessonDTO]:
    lessons = []
    book = load_workbook(BytesIO(data), data_only=True)
    for sheet in book.worksheets:
        rows = sheet.values
        title = " ".join(str(v) for v in next(rows, ()) if v)
        match = re.search(r"(\d)\s*курс", title, re.I)
        course = int(match[1]) if match else default_course or 1
        headers = next(rows, ())
        groups = {
            i: normalize_group_name(str(v)) or str(v).strip()
            for i, v in enumerate(headers) if i >= 2 and v
        }
        ends = [*list(groups)[1:], len(headers)]
        dt = None
        for row in rows:
            if isinstance(row[0], date):
                dt = datetime.combine(row[0], time.min)
            if not groups or dt is None or dt.weekday() == 6:
                continue
            start = re.match(r"\s*0?(\d{1,2}:\d{2})", str(row[1]))
            if not start or (number := _STARTS.get(start[1])) is None:
                continue
            for (col, group), end in zip(groups.items(), ends, strict=True):
                # Merged cells only carry a value in their top-left corner.
                middle = col + (end - col + 1) // 2
                left = _half_text(row[col:middle])
                right = _half_text(row[middle:end])
                if left and right and left != right:
                    values = [(1, left), (2, right)]
                elif left or right:
                    values = [(0 if left else 2, left or right)]
                else:
                    continue
                for subgroup, value in values:
                    subject, teacher, room, kind = _details(value)
                    if not subject:
                        continue
                    lessons.append(ParsedLessonDTO(
                        group_name=group, stage=stage, course=course,
                        week_number=get_current_week(dt), day_of_week=dt.weekday(),
                        lesson_number=number, time_range=LESSON_TIMES[number],
                        subgroup=subgroup,
                        subject=subject, teacher=teacher, auditorium=room, lesson_type=kind,
                    ))
    return lessons


class BsacXlsxScheduleSource(BsacScheduleSource):
    name = "bsac_xlsx"
    parse = staticmethod(parse_xlsx_bytes)

    async def discover_links(
        self, client: httpx.AsyncClient, page_url: str, stage: str
    ) -> list[ScheduleLink]:
        return await discover_excel_links(client, page_url, stage, ".xlsx")
