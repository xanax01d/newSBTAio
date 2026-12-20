import re
from urllib.parse import unquote, urljoin, urlsplit

import httpx
import xlrd
from bs4 import BeautifulSoup

from sbt_bot.db.repositories import ParsedLessonDTO
from sbt_bot.parser.bsac_pdf import (
    _PREFIX,
    BsacScheduleSource,
    ScheduleLink,
    _extract_course_from_text,
    _read_rows,
    _slot_rows,
    normalize_group_name,
)

_COURSE = re.compile(r"\b([1-4])\s*(?:kurs|курс)\b|(?:kurs|курс)\s*([1-4])\b", re.I)


def _text(value: object) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _pair_teachers(
    rows: list[list[str | None]], groups: dict[int, str], ends: dict[int, int]
) -> dict[tuple[int, int], str]:
    teachers = {}
    pending: dict[int, int] = {}
    slot = None
    for index, day, number, _, cells in _slot_rows(rows, min(groups), xls=True):
        if slot != (day, number):
            pending.clear()
            slot = (day, number)
        for start in groups:
            for col in range(start, min(start + 2, ends[start])):
                value = cells[col]
                # Merged subjects can leave blank rows before the teacher.
                if value in {"", "-", "—", "!"}:
                    continue
                if col in pending and not _PREFIX.match(value):
                    teachers[pending.pop(col), col] = value
                    rows[index][col] = ""
                else:
                    pending[col] = index
    return teachers


def parse_xls_bytes(
    data: bytes, *, stage: str, default_course: int | None = None
) -> list[ParsedLessonDTO]:
    lessons = []
    with xlrd.open_workbook(file_contents=data, formatting_info=True) as book:
        for sheet in book.sheets():
            rows = [[_text(v) for v in sheet.row_values(i)] for i in range(sheet.nrows)]
            merges = {(r, c): (bottom, end) for r, bottom, c, end in sheet.merged_cells}
            course = default_course
            for index, row in enumerate(rows):
                course = course or _extract_course_from_text(" ".join(row))
                groups = {
                    col: name for col, cell in enumerate(row)
                    if (name := normalize_group_name(cell))
                }
                if not groups:
                    continue
                ends = {}
                for col in groups:
                    _, end = merges.get((index, col), (index + 1, col + 3))
                    ends[col] = min(max(end, col + 3), sheet.ncols)
                # Expand metadata and rooms only. Merged subjects emit once.
                rooms = {end - 1 for end in ends.values()}
                first = min(groups)
                for (top, col), (bottom, end) in merges.items():
                    if top <= index or (col >= first and col not in rooms):
                        continue
                    if col in rooms and end != col + 1:
                        continue
                    for target in rows[top + 1 : bottom]:
                        target[col] = rows[top][col]
                block = rows[index:]
                teachers = _pair_teachers(block, groups, ends)
                lessons.extend(
                    _read_rows(block, groups, ends, stage, course or 1, xls=True, teachers=teachers)
                )
                break
    return lessons


class BsacXlsScheduleSource(BsacScheduleSource):
    name = "bsac_xls"
    parse = staticmethod(parse_xls_bytes)

    async def discover_links(
        self, client: httpx.AsyncClient, page_url: str, stage: str
    ) -> list[ScheduleLink]:
        return await discover_excel_links(client, page_url, stage, ".xls")


async def discover_excel_links(
    client: httpx.AsyncClient, page_url: str, stage: str, suffix: str
) -> list[ScheduleLink]:
    response = await client.get(page_url)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    links = {}
    for anchor in soup.find_all("a", href=True):
        url = urljoin(str(response.url), str(anchor["href"]).strip())
        path = unquote(urlsplit(url).path)
        if not path.lower().endswith(suffix):
            continue
        match = _COURSE.search(path.replace("_", " ")) or _COURSE.search(anchor.get_text())
        course = int(match[1] or match[2]) if match else None
        links[url] = ScheduleLink(url, stage, course)
    return list(links.values())
