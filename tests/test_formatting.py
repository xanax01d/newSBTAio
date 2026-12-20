from sbt_bot.db.models import ScheduleEntry
from sbt_bot.utils.campus import format_campuses_guide, resolve_campus_hint
from sbt_bot.utils.formatting import (
    format_day_schedule,
    format_teacher_day_schedule,
    format_week_schedule,
    format_workload_summary,
)
from sbt_bot.utils.image_card import render_week_png


def test_format_day_schedule_empty() -> None:
    text = format_day_schedule([], day_of_week=0, week_number=2, group_name="СИ-391")
    assert "Понедельник" in text
    assert "2 неделя" in text
    assert "СИ-391" in text
    assert "Пар нет." in text


def test_format_day_schedule_with_subgroups_and_html_escape() -> None:
    entries = [
        ScheduleEntry(
            group_id=1,
            week_number=1,
            day_of_week=2,
            lesson_number=1,
            subgroup=1,
            time_range="8:00 - 9:40",
            subject="ОАиП <Лаб>",
            auditorium="301",
        ),
        ScheduleEntry(
            group_id=1,
            week_number=1,
            day_of_week=2,
            lesson_number=1,
            subgroup=2,
            time_range="8:00 - 9:40",
            subject="Физика",
            auditorium="205",
        ),
    ]
    text = format_day_schedule(entries, day_of_week=2, week_number=1, group_name="СИ-391")
    assert "1 пара (8:00 - 9:40)" in text
    assert "1 п/г: ОАиП &lt;Лаб&gt; <i>(ауд. 301)</i>" in text
    assert "2 п/г: Физика <i>(ауд. 205)</i>" in text


def test_format_week_schedule_lists_all_days() -> None:
    entries = [
        ScheduleEntry(
            group_id=1,
            week_number=3,
            day_of_week=0,
            lesson_number=2,
            subgroup=0,
            time_range="9:55 - 11:35",
            subject="Математика",
        )
    ]
    text = format_week_schedule(entries, week_number=3, group_name="ТК-311")
    assert "📅 Понедельник" in text
    assert "Математика" in text
    assert "📅 Суббота" in text
    assert text.count("<blockquote>") == text.count("</blockquote>") == 1
    assert "Математика" in text.split("<blockquote>")[1].split("</blockquote>")[0]


def test_format_day_schedule_date() -> None:
    text = format_day_schedule(
        [], day_of_week=0, week_number=1, group_name="СИ-391", date_label="21 декабря"
    )
    assert "<b>Расписание на <i>Понедельник</i>, 21 декабря</b>" in text


def test_format_workload_summary() -> None:
    entries = [
        ScheduleEntry(day_of_week=day, lesson_number=num, lesson_type=kind)
        for day, num, kind in [(0, 3, "ЛК"), (0, 1, "ЛР"), (2, 4, None)]
    ]
    text = format_workload_summary(entries, group_name="А&Б", week_number=2)
    assert "А&amp;Б" in text and "2 неделя" in text
    assert "Всего пар: 3" in text and "Учебных дней: 2" in text and "Окна: 1" in text
    assert "ЛК: 1" in text and "ЛР: 1" in text and "Прочие: 1" in text
    assert "Всего пар: 0" in format_workload_summary([], group_name="А", week_number=1)


def test_compact_day_schedule() -> None:
    entry = ScheduleEntry(
        lesson_number=2, subgroup=0, time_range="10:00", subject="A&B", auditorium="<1>",
        teacher="Иванов",
    )
    text = format_day_schedule(
        [entry], day_of_week=0, week_number=1, group_name="СИ-391", compact=True
    )
    assert text.splitlines()[-1] == "<b>2.</b> 10:00 — A&amp;B (ауд. &lt;1&gt;)"
    assert "Иванов" not in text


def test_render_week_png() -> None:
    lesson = ScheduleEntry(
        day_of_week=0,
        lesson_number=1,
        time_range="8:00 - 9:40",
        subject="Основы алгоритмизации и программирования",
        lesson_type="ЛК",
        teacher="Иванов И.И.",
        auditorium="301",
    )
    data = render_week_png([lesson], group_name="СИ-391", week_number=2)
    assert data.startswith(b"\x89PNG")


def test_day_schedule_personal_notes() -> None:
    entry = ScheduleEntry(subject="Математика (ЛК)", lesson_number=1, subgroup=0)
    for compact in (True, False):
        text = format_day_schedule(
            [entry],
            day_of_week=0,
            week_number=1,
            group_name="А",
            compact=compact,
            notes={"Математика": "сдать РГР", "Физика": "лишнее"},
        )
        assert "\n📝 <i>сдать РГР</i>" in text
        assert "лишнее" not in text


def test_day_campus_footer() -> None:
    entries = [
        ScheduleEntry(lesson_number=i, subgroup=0, subject="Физика", auditorium=room)
        for i, room in enumerate(["301 к.2", "205 корп. 2", "с/з"], 1)
    ]
    for compact in (True, False):
        text = format_day_schedule(
            entries, day_of_week=0, week_number=1, group_name="СИ-391", compact=compact
        )
        assert text.count("📍") == 2
        assert text.endswith("📍 к.2: ул. П. Бровки, 14\n📍 с/з: ул. Ф. Скорины, 8/2")


def test_campuses_guide() -> None:
    guide = format_campuses_guide()
    assert "Корпус №1 — ул. Ф. Скорины, 8/2" in guide
    assert "Корпус №2 — ул. П. Бровки, 14" in guide
    assert "Спортивный зал — ул. Ф. Скорины, 8/2" in guide
    assert resolve_campus_hint("301 к1") == "Корпус №1 — ул. Ф. Скорины, 8/2"
    assert resolve_campus_hint("К2") == "Корпус №2 — ул. П. Бровки, 14"
    assert resolve_campus_hint("301") is None
    assert resolve_campus_hint(None) is None


def test_format_teacher_day_schedule() -> None:
    entry = ScheduleEntry(
        lesson_number=2, time_range="9:55", subject="Физика", subgroup=1, auditorium="301"
    )
    text = format_teacher_day_schedule(
        [(entry, "А&Б")], query="<Иванов>", day_of_week=0, week_number=2,
        date_label="12.10", note="Перенос <1>",
    )
    assert "&lt;Иванов&gt;" in text and "Понедельник" in text and "12.10" in text
    assert "Перенос &lt;1&gt;" in text and "А&amp;Б (1 п/г)" in text
    assert "Физика" in text and "301" in text and "9:55" in text
    empty = format_teacher_day_schedule([], query="Иванов", day_of_week=1, week_number=1)
    assert "Вторник" in empty and "Занятий не найдено." in empty
