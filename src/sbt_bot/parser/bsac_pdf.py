import io
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from urllib.parse import urljoin

import httpx
import pdfplumber
from bs4 import BeautifulSoup

from sbt_bot.db.repositories import ParsedLessonDTO
from sbt_bot.utils.week import DAYS_OF_WEEK, LESSON_TIMES

logger = logging.getLogger(__name__)

_GROUP_RE = re.compile(r"\b([А-ЯЁA-Z]{2,4})(?:\s*[-–]\s*|\s+)?(\d{3})\b", re.IGNORECASE)
_COURSE_FROM_URL_RE = re.compile(r"(?:curs|kurs|курс)[_\-\s]*(\d)", re.IGNORECASE)
_WEEK_RE = re.compile(r"(\d)\s*недел", re.IGNORECASE)
_TIME_RE = re.compile(r"(\d{1,2}[:.]\d{2})\s*[-–]\s*(\d{1,2}[:.]\d{2})")

_DAY_LOOKUP: dict[str, int] = {day.lower(): idx for idx, day in enumerate(DAYS_OF_WEEK)}


@dataclass(frozen=True, slots=True)
class ScheduleLink:
    url: str
    stage: str
    course_hint: int | None


def normalize_group_name(raw: str) -> str | None:
    """Normalize group name like 'СИ - 391' or 'СИ-391' to 'СИ-391'."""
    match = _GROUP_RE.search(raw)
    if not match:
        return None
    separator = "-" if match.start(2) > match.end(1) else ""
    return f"{match.group(1).upper()}{separator}{match.group(2)}"


def _detect_day_index(text: str) -> int | None:
    lowered = "".join(text.lower().split())
    for name, idx in _DAY_LOOKUP.items():
        if name in lowered or name[::-1] in lowered:
            return idx
    return None


def _detect_lesson_number(text: str) -> tuple[int | None, str]:
    cleaned = text.strip()
    time_match = _TIME_RE.search(cleaned)
    time_str = f"{time_match.group(1)} - {time_match.group(2)}" if time_match else ""

    for num, std_time in LESSON_TIMES.items():
        start_hour = std_time.split("-")[0].strip().split(":")[0]
        if time_match and time_match.group(1).replace(".", ":").startswith(f"{start_hour}:"):
            return num, time_str or std_time

    digit_match = re.match(r"^\s*([1-6])\b", cleaned)
    if digit_match:
        num = int(digit_match.group(1))
        return num, time_str or LESSON_TIMES.get(num, "")

    return None, time_str


def _extract_course_from_text(text: str) -> int | None:
    match = re.search(r"(\d)\s*курс", text, re.IGNORECASE)
    if match:
        val = int(match.group(1))
        if 1 <= val <= 4:
            return val
    return None


def parse_pdf_bytes(
    data: bytes,
    *,
    stage: str,
    default_course: int | None = None,
) -> list[ParsedLessonDTO]:
    """Parse BSAC schedule PDF bytes into normalized ParsedLessonDTO records."""
    lessons: list[ParsedLessonDTO] = []

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        current_course = default_course
        current_week = None

        for page in pdf.pages:
            page_text = page.extract_text() or ""
            if current_course is None:
                current_course = _extract_course_from_text(page_text)
            week_match = _WEEK_RE.search(page_text)
            if week_match:
                week_num = int(week_match.group(1))
                if 1 <= week_num <= 4:
                    current_week = week_num

            tables = page.extract_tables() or []
            for table in tables:
                lessons.extend(
                    _parse_table(
                        table,
                        stage=stage,
                        course=current_course or 1,
                        week_number=current_week,
                    )
                )

    return lessons


def _parse_table(
    table: list[list[str | None]],
    *,
    stage: str,
    course: int,
    week_number: int | None = None,
) -> list[ParsedLessonDTO]:
    if not table:
        return []

    group_columns: dict[int, str] = {}
    header_row_idx = -1

    for idx, row in enumerate(table[:5]):
        found: dict[int, str] = {}
        for col_idx, cell in enumerate(row):
            if not cell:
                continue
            group_name = normalize_group_name(cell)
            if group_name:
                found[col_idx] = group_name
        if found:
            group_columns = found
            header_row_idx = idx
            break

    if not group_columns:
        return []

    starts = list(group_columns)
    ends = [*starts[1:], len(table[header_row_idx])]
    spans = dict(zip(starts, ends, strict=True))
    return _read_rows(
        table[header_row_idx:], group_columns, spans, stage, course, week_number
    )


_PREFIX = re.compile(r"^([1-4](?:\s*,\s*[1-4])*)\s+(.+)$")


def _slot_rows(
    rows: list[list[str | None]], first_group: int, *, xls: bool
) -> Iterator[tuple[int, int, int, str, list[str]]]:
    day = None
    number = None
    time = ""
    for index, row in enumerate(rows):
        cells = [" ".join((value or "").split()) for value in row]
        meta = cells[:first_group]
        detected = _detect_day_index(" ".join(meta))
        if detected is not None and detected != day:
            day, number, time = detected, None, ""
        if day is None or index == 0:
            continue

        slot = next((int(c) for c in meta if c in ("1", "2", "3", "4", "5", "6")), None)
        inferred, interval = _detect_lesson_number(" ".join(meta))
        if xls and not (slot or inferred or interval):
            # XLS slot labels have already been expanded across their merged rows.
            continue
        if slot or inferred or interval:
            new_number = slot or inferred or (number or 0) + 1
            # A missing vertical day label can leave a slot reset as the only clue.
            if detected is None and day < 5 and number is not None and new_number < number:
                day += 1
            number = new_number
            time = interval or LESSON_TIMES.get(number, "")
        if number not in LESSON_TIMES:
            continue

        yield index, day, number, time, cells


_LESSON_TYPE = re.compile(r"\(\s*(ЛК/ПЗ|ЛК|ПЗ|ЛР|Ф)\s*\)", re.I)
_ROOM = re.compile(r",\s*((?:\d+[а-я]?(?:/\d+[а-я]?)*)|к\.\d+|с/з)$", re.I)
_NAME = r"[А-ЯЁІЎа-яёіў-]+\s+[А-ЯЁІЎ]\.\s*[А-ЯЁІЎ]\.?"
_TEACHERS = re.compile(rf",\s*({_NAME}(?:\s*[,/]\s*{_NAME})*)$")


def parse_lesson_details(
    raw_subject: str, *, auditorium: str | None = None, teacher: str | None = None
) -> tuple[str, str | None, str | None, str | None]:
    subject = raw_subject.strip()
    lesson_type = None
    if match := _LESSON_TYPE.search(subject):
        lesson_type = match[1].upper()
        before = subject[: match.start()].rstrip()
        after = subject[match.end() :].lstrip()
        subject = before + after if after.startswith(",") else f"{before} {after}".strip()

    if auditorium is None and (match := _ROOM.search(subject)):
        auditorium = match[1]
        subject = subject[: match.start()].rstrip()
    if teacher is None and (match := _TEACHERS.search(subject)):
        teacher = match[1]
        subject = subject[: match.start()].rstrip()
    return subject, lesson_type, teacher, auditorium


def _read_rows(
    rows: list[list[str | None]],
    groups: dict[int, str],
    ends: dict[int, int],
    stage: str,
    course: int,
    week_number: int | None = None,
    *,
    xls: bool = False,
    teachers: dict[tuple[int, int], str] | None = None,
) -> list[ParsedLessonDTO]:
    results = []
    for index, day, number, time, cells in _slot_rows(rows, min(groups), xls=xls):
        for start, group in groups.items():
            values = cells[start:ends[start]]
            room = values.pop() if xls and len(values) >= 3 else None
            subjects = [
                (i, value) for i, value in enumerate(values[:2], 1)
                if value and value not in {"-", "—", "!"}
            ]
            if len(subjects) == 2 and subjects[0][1] == subjects[1][1]:
                subjects.pop()
            for side, subject in subjects:
                weeks = [week_number] if week_number else [1, 2, 3, 4]
                if match := _PREFIX.match(subject):
                    weeks = [int(w) for w in match[1].split(",")]
                    subject = match[2]
                subject, lesson_type, teacher, auditorium = parse_lesson_details(
                    subject,
                    auditorium=room or None,
                    teacher=teachers.get((index, start + side - 1)) if teachers else None,
                )
                for week in weeks:
                    results.append(
                        ParsedLessonDTO(
                            group_name=group,
                            stage=stage,
                            course=course,
                            week_number=week,
                            day_of_week=day,
                            lesson_number=number,
                            subgroup=side if len(subjects) == 2 else 0,
                            time_range=time,
                            subject=subject,
                            lesson_type=lesson_type,
                            auditorium=auditorium,
                            teacher=teacher,
                        )
                    )
    return results


class BsacScheduleSource:
    def __init__(self, *, stage_urls: dict[str, str], timeout: float = 20.0) -> None:
        self.stage_urls = stage_urls
        self.timeout = timeout
        self._file_cache: dict[str, tuple[str | None, str | None, list[ParsedLessonDTO]]] = {}

    async def fetch_lessons(self) -> list[ParsedLessonDTO]:
        all_lessons: list[ParsedLessonDTO] = []
        async with httpx.AsyncClient(
            timeout=self.timeout,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (compatible; BSACScheduleBot/2.0)"},
        ) as client:
            for stage, page_url in self.stage_urls.items():
                try:
                    links = await self.discover_links(client, page_url, stage)
                except Exception:
                    logger.exception("Failed to discover links for %s (%s)", stage, page_url)
                    continue

                for link in links:
                    try:
                        cached = self._file_cache.get(link.url)
                        headers = {}
                        if cached:
                            etag, modified, _ = cached
                            if etag:
                                headers["If-None-Match"] = etag
                            if modified:
                                headers["If-Modified-Since"] = modified
                        resp = await client.get(link.url, headers=headers)
                        if resp.status_code == 304 and cached:
                            logger.info("Not modified, using cached lessons for %s", link.url)
                            all_lessons.extend(cached[2])
                            continue
                        resp.raise_for_status()
                        parsed = self.parse(
                            resp.content,
                            stage=link.stage,
                            default_course=link.course_hint,
                        )
                        logger.info(
                            "Parsed %d lessons from %s (stage=%s, course=%s)",
                            len(parsed),
                            link.url,
                            link.stage,
                            link.course_hint,
                        )
                        self._file_cache[link.url] = (
                            resp.headers.get("ETag"),
                            resp.headers.get("Last-Modified"),
                            parsed,
                        )
                        all_lessons.extend(parsed)
                    except Exception:
                        logger.exception("Failed to parse schedule %s", link.url)

        return all_lessons


class BsacPdfScheduleSource(BsacScheduleSource):
    """Fetches and parses schedule PDFs from bsac.by."""

    name = "bsac_pdf"
    parse = staticmethod(parse_pdf_bytes)

    async def _discover_pdf_links(
        self,
        client: httpx.AsyncClient,
        page_url: str,
        stage: str,
    ) -> list[ScheduleLink]:
        resp = await client.get(page_url)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        links: list[ScheduleLink] = []
        seen: set[str] = set()

        for anchor in soup.find_all("a", href=True):
            href = str(anchor["href"]).strip()
            if not href.lower().endswith(".pdf"):
                continue
            if "curs" not in href.lower() and "kurs" not in href.lower():
                continue
            full_url = urljoin(page_url, href)
            if full_url in seen:
                continue
            seen.add(full_url)

            course_match = _COURSE_FROM_URL_RE.search(href)
            course_hint = int(course_match.group(1)) if course_match else None
            links.append(ScheduleLink(url=full_url, stage=stage, course_hint=course_hint))

        return links

    discover_links = _discover_pdf_links
