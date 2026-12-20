from datetime import datetime
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch
from zipfile import ZipFile

import httpx
import pytest
from openpyxl import Workbook

from sbt_bot.db import (
    Base,
    ParsedSessionDTO,
    ScheduleRepository,
    SessionRepository,
    UserRepository,
    create_engine_and_sessionmaker,
)
from sbt_bot.db.models import Report, ScheduleEntry, StudyGroup, User
from sbt_bot.db.repositories import ParsedLessonDTO
from sbt_bot.parser.bsac_pdf import (
    BsacPdfScheduleSource,
    ScheduleLink,
    _detect_day_index,
    _parse_table,
    normalize_group_name,
    parse_lesson_details,
)
from sbt_bot.parser.bsac_session import parse_session_docx_bytes
from sbt_bot.parser.bsac_xls import BsacXlsScheduleSource, parse_xls_bytes
from sbt_bot.parser.bsac_xlsx import BsacXlsxScheduleSource, parse_xlsx_bytes
from sbt_bot.parser.service import ScheduleSyncService
from sbt_bot.utils.ical import build_week_ics
from sbt_bot.utils.week import DAYS_OF_WEEK, get_current_week


def test_normalize_group_name() -> None:
    assert normalize_group_name("СИ - 391") == "СИ-391"
    assert normalize_group_name("  тк-311 ") == "ТК-311"
    assert normalize_group_name("Группа без кода") is None


def test_parse_table_extracts_lessons() -> None:
    table = [
        ["День", "Пара", "СИ - 391", "АП - 391"],
        ["Понедельник", "1 (8:00-9:40)", "Математика (л)", "!"],
        ["", "2 (9:55-11:35)", "-", "Физика (пз)"],
        ["Вторник", "1 (8:00-9:40)", "История", "История"],
    ]
    lessons = _parse_table(table, stage="ВО", course=1, week_number=2)
    assert len(lessons) == 4
    assert lessons[0].group_name == "СИ-391"
    assert lessons[0].day_of_week == 0
    assert lessons[0].lesson_number == 1
    assert lessons[0].subject == "Математика (л)"
    assert lessons[1].group_name == "АП-391"
    assert lessons[1].lesson_number == 2


def test_parse_table_infers_missing_wednesday_and_saturday() -> None:
    table = [
        ["День", "Время", "Пара", "СИ-391"],
        ["Вторник", None, "5", "История"],
        [None, "8:00-9:40", "1", "Математика"],
        [None, None, None, "Физика"],
        ["Пятница", None, "4", "Химия"],
        [None, "8:00-9:40", "1", "Информатика"],
    ]
    lessons = _parse_table(table, stage="ССО", course=1, week_number=1)
    assert [(lesson.day_of_week, lesson.lesson_number) for lesson in lessons] == [
        (1, 5), (2, 1), (2, 1), (4, 4), (5, 1)
    ]


async def test_repositories_roundtrip() -> None:
    engine, session_factory = create_engine_and_sessionmaker("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with session_factory() as session:
        user_repo = UserRepository(session)
        user = await user_repo.upsert(
            user_id=101, username="tester", first_name="Test", chat_id=101
        )
        assert user.id == 101
        assert user.selected_subgroup == 0
        assert not user.notify_changes and not user.compact_mode and user.digest_mode == "off"
        assert await user_repo.toggle_notify_changes(101)
        assert await user_repo.toggle_compact_mode(101)
        for mode in ("morning", "evening", "both", "off"):
            assert await user_repo.cycle_digest_mode(101) == mode
        assert not await user_repo.toggle_notify_changes(101)
        assert not await user_repo.toggle_compact_mode(101)
        await user_repo.set_subgroup(101, 2)
        session.expire_all()
        assert (await user_repo.get(101)).selected_subgroup == 2
        await user_repo.set_group(101, "СИ-391")
        assert (await user_repo.get(101)).selected_group == "СИ-391"

        sched_repo = ScheduleRepository(session)
        groups_cnt, entries_cnt = await sched_repo.replace_schedule_entries(
            [
                ParsedLessonDTO(
                    group_name="СИ-391",
                    stage="ВО",
                    course=1,
                    week_number=1,
                    day_of_week=0,
                    lesson_number=1,
                    subgroup=0,
                    time_range="8:00 - 9:40",
                    subject="Математика",
                    lesson_type="ЛК",
                )
            ]
        )
        assert await sched_repo.count_schedule_stats() == (1, 1)
        assert await sched_repo.search_groups("си-3", limit=1) == ["СИ-391"]
        assert await sched_repo.search_groups("%") == []
        assert groups_cnt == 1
        assert entries_cnt == 1
        assert await sched_repo.list_stages() == ["ВО"]
        assert await sched_repo.list_courses("ВО") == [1]
        assert await sched_repo.list_groups("ВО", 1) == ["СИ-391"]
        day_entries = await sched_repo.get_day_schedule(
            group_name="СИ-391", week_number=1, day_of_week=0
        )
        assert len(day_entries) == 1
        assert day_entries[0].lesson_type == "ЛК"
        assert day_entries[0].subject == "Математика"

        await sched_repo.replace_schedule_entries(
            [
                ParsedLessonDTO(
                    group_name="СИ-391",
                    stage="ВО",
                    course=1,
                    week_number=1,
                    day_of_week=0,
                    lesson_number=1 if subgroup == 0 else 2,
                    subgroup=subgroup,
                    time_range="8:00 - 9:40" if subgroup == 0 else "9:55 - 11:35",
                    subject="Физика",
                    teacher="Красюк А.В." if subgroup == 2 else None,
                )
                for subgroup in (0, 1, 2)
            ]
        )
        day = await sched_repo.get_day_schedule(
            group_name="СИ-391", week_number=1, day_of_week=0, subgroup=2
        )
        assert [entry.subgroup for entry in day] == [0, 2]
        week = await sched_repo.get_week_schedule(group_name="СИ-391", week_number=1, subgroup=1)
        assert [entry.subgroup for entry in week] == [0, 1]
        rows = await sched_repo.find_teacher_schedule(" Красюк ", week_number=1)
        assert rows == [(day[1], "СИ-391")]
        find_day = sched_repo.find_teacher_day_schedule
        assert await find_day(" Красюк ", week_number=1, day_of_week=0) == rows
        assert await find_day("Красюк", week_number=1, day_of_week=1) == []
        assert await find_day("Красюк", week_number=2, day_of_week=0) == []
        assert await sched_repo.find_teacher_schedule("Красюк", week_number=2) == []

    await engine.dispose()


def test_vertical_days_and_groups() -> None:
    for index, name in enumerate(DAYS_OF_WEEK):
        assert _detect_day_index("\n".join(name[::-1])) == index
        assert _detect_day_index(name) == index
    assert normalize_group_name("МЦ691") == "МЦ691"
    assert normalize_group_name("ТК 611") == "ТК-611"


def test_pdf_combined_weeks_and_slots() -> None:
    rows = [
        ["\n".join("Понедельник"[::-1]), None, None, "МЦ691", None, "СИ641", None],
        [None, "8:00-\n9:40", "1", "1,3 А", "2,4 Б", "История", None],
        [None, None, None, "1 В", None, None, None],
        [None, None, None, "3 Г", None, None, None],
        [None, "9:55-11:35", "2", "Д", "Д", None, None],
        ["к\nи\nн\nр\nо\nт\nВ", None, "1", "1 Е", None, None, None],
    ]
    lessons = _parse_table(rows, stage="ВО", course=1)
    assert len(lessons) == 15
    assert [(x.subject, x.subgroup, x.week_number) for x in lessons[:4]] == [
        ("А", 1, 1), ("А", 1, 3), ("Б", 2, 2), ("Б", 2, 4)
    ]
    assert [x.week_number for x in lessons[4:8]] == [1, 2, 3, 4]
    assert all(x.group_name == "СИ641" and x.subgroup == 0 for x in lessons[4:8])
    assert all(x.lesson_number == 1 and x.time_range == "8:00 - 9:40" for x in lessons[:10])
    assert all(x.lesson_number == 2 and x.subgroup == 0 for x in lessons[10:14])
    assert lessons[-1].day_of_week == 1


def test_xls_merged_schedule() -> None:
    rows = [
        ["2 курс", "", "", "", "", ""],
        ["День", "Пара", "Время", "ТК 611", "", ""],
        ["Среда", 1.0, "8:00-9:40", "1,3 Физика", "", 402.0],
        ["", "", "", "2,4 Химия", "", ""],
        ["", 2.0, "", "История", "", "212а"],
    ]
    with patch("sbt_bot.parser.bsac_xls.xlrd.open_workbook") as open_book:
        book = open_book.return_value.__enter__.return_value
        sheet = book.sheet_by_index(0)
        book.sheets.return_value = [sheet]
        sheet.nrows = len(rows)
        sheet.ncols = 6
        sheet.row_values.side_effect = rows
        sheet.merged_cells = [
            (1, 2, 3, 6), (2, 5, 0, 1), (2, 4, 1, 2), (2, 4, 5, 6), (2, 3, 3, 5)
        ]
        lessons = parse_xls_bytes(b"fixture", stage="ССО")
        open_book.assert_called_once_with(file_contents=b"fixture", formatting_info=True)
    assert len(lessons) == 8
    assert all(x.course == 2 and x.day_of_week == 2 and x.group_name == "ТК-611" for x in lessons)
    assert [x.week_number for x in lessons[:4]] == [1, 3, 2, 4]
    assert lessons[2].subject == "Химия"
    assert all(x.teacher is None for x in lessons)
    assert all(x.auditorium == "402" and x.lesson_number == 1 for x in lessons[:4])
    assert all(x.auditorium == "212а" and x.lesson_number == 2 for x in lessons[4:])


async def test_schedule_links() -> None:
    html = """
    <a href="/files/SSO%202%20kurs%20(2026-2027).xls">Schedule</a>
    <a href="/files/SSO%202%20kurs%20(2026-2027).xls">Duplicate</a>
    <a href="other.xlsx">Other</a>
    <a href="Curs3-sso.pdf">Course</a><a href="Fori-1.pdf">Skip</a>
    """
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text=html))
    async with httpx.AsyncClient(transport=transport) as client:
        xls = BsacXlsScheduleSource(stage_urls={})
        pdf = BsacPdfScheduleSource(stage_urls={})
        links = await xls.discover_links(client, "http://bsac.by/tasks/sso/do", "ССО")
        assert len(links) == 1
        assert links[0].url == "http://bsac.by/files/SSO%202%20kurs%20(2026-2027).xls"
        assert links[0].course_hint == 2
        links = await pdf.discover_links(client, "http://bsac.by/tasks/vo/do", "ВО")
        assert len(links) == 1 and links[0].course_hint == 3


def test_xls_subject_and_teacher_rows() -> None:
    rows = [
        ["1 курс", "", "", "", "", ""],
        ["День", "Пара", "Время", "ТК 611", "", ""],
        ["Среда", 1, "", "БЕЛОРУССКАЯ ЛИТЕРАТУРА", "", 402],
        [""] * 6,
        [""] * 6,
        ["", "", "", "Романовская Н.Е.", "", ""],
        ["", 2, "", "1,3 ИНОСТРАННЫЙ ЯЗЫК", "", 301],
        ["", "", "", "Иванова С.Т, Филоменко О.В.", "", ""],
        ["", "", "", "2,4 ФИЗИКА", "", 302],
        ["", "", "", "Мозоляко Г.И.", "", ""],
    ]
    with patch("sbt_bot.parser.bsac_xls.xlrd.open_workbook") as open_book:
        book = open_book.return_value.__enter__.return_value
        sheet = book.sheet_by_index(0)
        book.sheets.return_value = [sheet]
        sheet.nrows = len(rows)
        sheet.ncols = 6
        sheet.row_values.side_effect = rows
        sheet.merged_cells = [
            (1, 2, 3, 6), (2, 10, 0, 1), (2, 6, 1, 2), (6, 10, 1, 2), (2, 5, 3, 5)
        ]
        lessons = parse_xls_bytes(b"fixture", stage="ССО")

    assert len(lessons) == 8
    for lesson in lessons:
        if lesson.lesson_number == 1:
            expected = ("БЕЛОРУССКАЯ ЛИТЕРАТУРА", "Романовская Н.Е.", "402")
        elif lesson.week_number in (1, 3):
            expected = ("ИНОСТРАННЫЙ ЯЗЫК", "Иванова С.Т, Филоменко О.В.", "301")
        else:
            expected = ("ФИЗИКА", "Мозоляко Г.И.", "302")
        assert (lesson.subject, lesson.teacher, lesson.auditorium) == expected
    assert {(x.lesson_number, x.week_number) for x in lessons} == {
        (number, week) for number in (1, 2) for week in range(1, 5)
    }


@pytest.mark.parametrize(
    ("code", "teacher", "room"),
    [
        ("лк", "Овсеец М.И.", "212"),
        ("ПЗ", "Куделя И.Л.", "312/214"),
        ("ЛР", "Швец Г.Г./ Мышелова Н.И.", "к.2"),
        ("лк/пз", "Иванова С.Т, Филоменко О.В.", "212а"),
        ("ф", "Куделя И.Л.", "с/з"),
    ],
)
def test_parse_lesson_details_pdf(code: str, teacher: str, room: str) -> None:
    raw = f"Физика (курс 1) ({code}), {teacher}, {room}"
    assert parse_lesson_details(raw) == ("Физика (курс 1)", code.upper(), teacher, room)


def test_parse_lesson_details_xls() -> None:
    assert parse_lesson_details(
        "Физика (пз)", auditorium="301", teacher="Куделя И.Л."
    ) == ("Физика", "ПЗ", "Куделя И.Л.", "301")


@pytest.mark.parametrize(
    ("stats", "abort"), [((1, 3), True), ((3, 3), True), ((2, 2), False)]
)
async def test_sync_drop_guard(stats: tuple[int, int], abort: bool) -> None:
    lessons = _parse_table(
        [["День", "Пара", "СИ-391"], ["Среда", "1", "Физика"]],
        stage="ВО", course=1, week_number=1,
    )
    if stats == (3, 3):
        lessons *= 2
    source = MagicMock()
    source.fetch_lessons = AsyncMock(return_value=lessons)
    service = ScheduleSyncService(sources=[source], session_factory=MagicMock())
    with patch("sbt_bot.parser.service.ScheduleRepository", autospec=True) as repository:
        repo = repository.return_value
        repo.count_schedule_stats.return_value = stats
        repo.replace_schedule_entries.return_value = (1, 1)
        result = await service.sync_all()
        if abort:
            assert result == (0, 0)
            repo.replace_schedule_entries.assert_not_awaited()
        else:
            assert result == (1, 1)
            repo.replace_schedule_entries.assert_awaited_once_with(lessons)


def test_build_week_ics() -> None:
    entry = ScheduleEntry(
        day_of_week=1, lesson_number=2, subject="Математика", lesson_type="ЛК",
        teacher="Иванов", subgroup=1, auditorium="301", time_range="10:00–11:40",
    )
    data = build_week_ics(
        [entry], group_name="СИ-391", week_number=1, week_monday=datetime(2026, 12, 21)
    )
    lines = data.decode().split("\r\n")
    assert lines[0] == "BEGIN:VCALENDAR"
    assert "BEGIN:VEVENT" in lines
    assert "DTSTART:20261222T100000" in lines
    assert "DTEND:20261222T114000" in lines
    assert "SUMMARY:ЛК Математика" in lines
    assert "LOCATION:301" in lines
    assert r"DESCRIPTION:Иванов\nПодгруппа 1" in lines
    assert lines[-3:] == ["END:VEVENT", "END:VCALENDAR", ""]


async def test_schedule_cache_reuses_lessons_on_304() -> None:
    source = BsacPdfScheduleSource(stage_urls={"ВО": "https://example.org/"})
    link = ScheduleLink("https://example.org/kurs1.pdf", "ВО", 1)
    source.discover_links = AsyncMock(return_value=[link])
    lessons = [MagicMock(spec=ParsedLessonDTO)]
    source.parse = MagicMock(return_value=lessons)
    modified = "Mon, 21 Dec 2026 10:00:00 GMT"
    request = httpx.Request("GET", link.url)
    responses = [
        httpx.Response(200, request=request, headers={"ETag": '"v1"', "Last-Modified": modified}),
        httpx.Response(304, request=request),
    ]
    with patch.object(httpx.AsyncClient, "get", side_effect=responses) as get:
        assert await source.fetch_lessons() == lessons
        assert await source.fetch_lessons() == lessons
    get.assert_called_with(
        link.url, headers={"If-None-Match": '"v1"', "If-Modified-Since": modified}
    )
    source.parse.assert_called_once()


def test_parse_xlsx_bytes() -> None:
    book = Workbook()
    sheet = book.active
    sheet.append(["Расписание 3 курса СИ-391, ТК-311"])
    sheet.append(["Дата", "Время", "СИ-391", None, None, None, "ТК-311"])
    sheet.merge_cells("C2:F2")
    sheet.merge_cells("G2:H2")
    monday = datetime(2026, 9, 7)
    sheet.append([monday, "8:00-9:40", "2 ЛК, Кодирование, Лагутин А.Е., ауд. 432"])
    sheet.merge_cells("C3:F3")
    sheet.append([None, "20:10-21:50", "4 ЛР, СвИк, к.2", None, "ПЗ, Сети, 305", None, "Язык"])
    sheet.append([datetime(2026, 9, 13), "8:00-9:40", "Пропустить"])
    data = BytesIO()
    book.save(data)
    first, left, right, other = parse_xlsx_bytes(data.getvalue(), stage="ВО Заочное")
    assert (first.course, first.week_number, first.day_of_week) == (3, get_current_week(monday), 0)
    assert (first.subject, first.lesson_type, first.subgroup) == ("Кодирование", "ЛК", 0)
    assert (first.teacher, first.auditorium) == ("Лагутин А.Е.", "432")
    assert (left.lesson_number, left.subgroup, left.auditorium) == (7, 1, "к.2")
    assert (right.subgroup, right.lesson_type, right.auditorium) == (2, "ПЗ", "305")
    assert (other.group_name, other.subgroup, other.subject) == ("ТК-311", 0, "Язык")


async def test_discover_xlsx_links() -> None:
    page = "https://bsac.by/tasks/vo/zo"
    html = """
    <a href="/3_kurs.XLSX?v=1">Расписание</a>
    <a href="/3_kurs.XLSX?v=1">Копия</a>
    <a href="old.xls">Архив</a>
    """
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text=html))
    async with httpx.AsyncClient(transport=transport) as client:
        source = BsacXlsxScheduleSource(stage_urls={})
        links = await source.discover_links(client, page, "ВО Заочное")
    assert links == [ScheduleLink("https://bsac.by/3_kurs.XLSX?v=1", "ВО Заочное", 3)]


async def test_sync_notifies_only_on_change() -> None:
    engine, factory = create_engine_and_sessionmaker("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with factory() as session:
        users = UserRepository(session)
        for uid in (1, 2, 3):
            await users.upsert(user_id=uid, username=None, first_name=None, chat_id=uid)
            await users.set_group(uid, "СИ-391")
            if uid != 3:
                await users.toggle_notify_changes(uid)

    source = MagicMock()
    source.fetch_lessons = AsyncMock()
    bot = AsyncMock()
    bot.send_message.side_effect = [RuntimeError("blocked"), None]
    service = ScheduleSyncService(sources=[source], session_factory=factory, bot=bot)
    for subject in ("Сети", "Сети", "Математика"):
        source.fetch_lessons.return_value = [
            ParsedLessonDTO("СИ-391", "ВО", 1, 1, 0, 1, 0, "8:00 - 9:40", subject)
        ]
        assert await service.sync_all() == (1, 1)
        if subject == "Сети":
            bot.send_message.assert_not_awaited()
    calls = bot.send_message.await_args_list
    assert sorted(call.kwargs["chat_id"] for call in calls) == [1, 2]
    assert all("СИ-391" in call.kwargs["text"] for call in calls)
    await engine.dispose()


async def test_admin_stats_and_ban() -> None:
    engine, factory = create_engine_and_sessionmaker("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with factory() as session:
        repo = UserRepository(session)
        session.add_all([
            User(id=1, selected_group="Б"),
            User(id=2, selected_group="А"),
            User(id=3, selected_group="Б"),
            User(id=4),
            StudyGroup(id=1, name="А", stage="ВО", course=1),
            StudyGroup(name="Б", stage="ВО", course=1, is_active=False),
            ScheduleEntry(
                group_id=1, week_number=1, day_of_week=0, lesson_number=1,
                time_range="8:00 - 9:40", subject="Физика",
            ),
        ])
        session.add_all(
            Report(id=i, user_id=1, group_name="Б", day_name="Среда") for i in range(1, 7)
        )
        await session.commit()
        assert not await repo.set_ban(99, True)
        assert await repo.set_ban(4, True)
        assert await repo.is_banned(4)
        stats = await repo.get_admin_stats()
        assert stats["total_users"] == 4
        assert stats["banned_users"] == 1
        assert stats["active_groups"] == 1
        assert stats["total_entries"] == 1
        assert stats["top_groups"] == [("Б", 2), ("А", 1)]
        assert [r.id for r in stats["recent_reports"]] == [6, 5, 4, 3, 2]
        assert await repo.set_ban(4, False)
        assert not await repo.is_banned(4)
        assert (await repo.get_admin_stats())["banned_users"] == 0
    await engine.dispose()


async def test_phase6_repositories() -> None:
    from sbt_bot.db import ChatBindingRepository, NoteRepository

    engine, factory = create_engine_and_sessionmaker("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with factory() as session:
        session.add(User(id=1))
        await session.commit()
        users = UserRepository(session)
        assert await users.list_favorites(1) == []
        assert await users.toggle_favorite(1, "А") == (True, ["А"])
        await users.toggle_favorite(1, "Б")
        await users.toggle_favorite(1, "В")
        assert await users.toggle_favorite(1, "Г") == (False, ["А", "Б", "В"])
        assert await users.toggle_favorite(1, "Б") == (False, ["А", "В"])
        assert await users.list_favorites(1) == ["А", "В"]

        chats = ChatBindingRepository(session)
        assert await chats.get_chat_group(-1) is None
        await chats.bind_chat(-1, "А")
        await chats.bind_chat(-1, "Б")
        assert await chats.get_chat_group(-1) == "Б"
        assert await chats.unbind_chat(-1)
        assert not await chats.unbind_chat(-1)

        notes = NoteRepository(session)
        await notes.upsert_note(1, "А", "Физика", "1")
        await notes.upsert_note(1, "А", "Физика", "2")
        assert await notes.list_notes_for_group(1, "А") == {"Физика": "2"}
        assert await notes.list_notes_for_group(2, "А") == {}
        assert await notes.list_notes_for_group(1, "Б") == {}
        await notes.upsert_note(1, "А", "Физика", "ДЗ", is_shared=True)
        assert await notes.list_notes_for_group(1, "А") == {"Физика": "📌 Староста: ДЗ\n2"}
        assert await notes.list_notes_for_group(2, "А") == {"Физика": "📌 Староста: ДЗ"}
        assert await notes.list_notes_for_group(2, "Б") == {}
        assert await notes.delete_note(1, "А", "Физика", is_shared=True)
        assert await notes.list_notes_for_group(1, "А") == {"Физика": "2"}
        assert await notes.delete_note(1, "А", "Физика")
        assert not await notes.delete_note(1, "А", "Физика")
    await engine.dispose()


def test_parse_session_docx_bytes() -> None:
    xml = """
    <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:body><w:tbl>
        <w:tr>
          <w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr>
            <w:p><w:r><w:t>ИП</w:t></w:r><w:r><w:t>591</w:t></w:r></w:p>
          </w:tc>
          <w:tc><w:p><w:r><w:t>си - 591</w:t></w:r></w:p></w:tc>
        </w:tr>
        <w:tr>
          <w:tc><w:p><w:r><w:t>25.06.2026 г09.55 ЭКЗАМЕН,Философия, Христина Л.Ф., ауд. 218</w:t>
          </w:r></w:p></w:tc>
          <w:tc><w:p><w:r><w:t>24.06.2026 г09.55 консультация,Философия</w:t></w:r></w:p></w:tc>
          <w:tc><w:p><w:r><w:t>01.07.2026 г. 8:00 зачет, История</w:t></w:r></w:p></w:tc>
        </w:tr>
      </w:tbl></w:body>
    </w:document>
    """
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("word/document.xml", xml)
    assert parse_session_docx_bytes(stream.getvalue()) == [
        ParsedSessionDTO(
            "ИП591", "Экзамен", "25.06.2026", "09:55", "Философия", "Христина Л.Ф.", "218"
        ),
        ParsedSessionDTO("ИП591", "Консультация", "24.06.2026", "09:55", "Философия"),
        ParsedSessionDTO("СИ-591", "Зачёт", "01.07.2026", "08:00", "История"),
    ]


async def test_session_repository() -> None:
    engine, factory = create_engine_and_sessionmaker("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with factory() as session:
            repo = SessionRepository(session)
            exam = ParsedSessionDTO("ИП591", "Экзамен", "01.07.2026", "09:55", "Философия")
            credit = ParsedSessionDTO("ИП591", "Зачёт", "25.06.2026", "08:00", "История")
            other = ParsedSessionDTO("СИ591", "Экзамен", "25.06.2026", "08:00", "Физика")
            assert await repo.replace_session_entries([exam, other, credit]) == 3
            rows = await repo.get_group_session("ип-591")
            assert [row.kind for row in rows] == ["Зачёт", "Экзамен"]
            await repo.replace_session_entries([other])
            assert await repo.get_group_session("ИП591") == []
    finally:
        await engine.dispose()


async def test_session_sync_without_lessons_preserves_last_success() -> None:
    engine, factory = create_engine_and_sessionmaker("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        exam = ParsedSessionDTO("ИП591", "Экзамен", "01.07.2026", "09:55", "Философия")
        source = AsyncMock()
        source.fetch_entries.side_effect = [[exam], [], ValueError("Invalid document")]
        service = ScheduleSyncService(sources=[], session_factory=factory, session_source=source)
        for _ in range(3):
            assert await service.sync_all() == (0, 0)
            async with factory() as session:
                rows = await SessionRepository(session).get_group_session("ИП591")
                assert [row.subject for row in rows] == ["Философия"]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_user_roles() -> None:
    engine, factory = create_engine_and_sessionmaker("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with factory() as session:
        users = UserRepository(session)
        user = User(id=1, digest_mode="morning")
        student = User(id=2, selected_group="А")
        session.add_all([user, student, User(id=3, selected_group="А", is_banned=True)])
        await session.commit()
        assert user.role == "student"
        assert not await users.set_head_group(4, "А")
        assert await users.set_head_group(1, "А")
        await users.set_teacher_mode(1, " Иванов ")
        assert (user.role, user.teacher_name, user.head_group) == ("teacher", "Иванов", "А")
        assert await users.list_digest_subscribers(["morning"]) == [user]
        user.selected_group = "А"
        await session.commit()
        assert await users.list_group_members("А") == [student]
        await users.set_teacher_mode(1, None)
        assert user.role == "student" and user.teacher_name is None
        assert await users.set_head_group(1, None)
        assert user.head_group is None
    await engine.dispose()
