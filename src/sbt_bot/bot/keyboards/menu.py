from collections.abc import Sequence

from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from sbt_bot.bot.callbacks import MenuCB, QuickCB, ReportCB, SettingsCB
from sbt_bot.utils.week import DAYS_OF_WEEK

_DAY_SHORT: tuple[str, ...] = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб")


def stage_keyboard(
    stages: Sequence[str],
    *,
    saved_group: str | None = None,
    teacher_mode: bool = False,
    favorites: Sequence[str] = (),
) -> InlineKeyboardMarkup:
    """Build level 0 keyboard (education stage + quick actions if group is saved)."""
    builder = InlineKeyboardBuilder()
    if saved_group or teacher_mode:
        builder.button(text="📅 Сегодня", callback_data=QuickCB(action="today"))
        builder.button(text="➡️ Завтра", callback_data=QuickCB(action="tomorrow"))
        builder.button(text="📆 Неделя", callback_data=QuickCB(action="week"))
        builder.button(text="⚙️ Настройки", callback_data=SettingsCB(action="open"))

    if any(group != saved_group for group in favorites):
        for group in favorites:
            builder.button(
                text=f"⭐ {group}", callback_data=SettingsCB(action="switch_group", group=group)
            )

    stage_list = (
        list(stages)
        if stages
        else ["ВО Дневное", "ВО Заочное", "ССО Дневное", "ССО Заочное"]
    )
    for stage in stage_list:
        builder.button(
            text=stage,
            callback_data=MenuCB(level=1, stage=stage),
        )
    if saved_group or teacher_mode:
        builder.adjust(3, 1, 2)
    else:
        builder.adjust(2, 2)
    return builder.as_markup()


def course_keyboard(stage: str, courses: Sequence[int]) -> InlineKeyboardMarkup:
    """Build level 1 keyboard (course selection)."""
    builder = InlineKeyboardBuilder()
    course_list = list(courses) if courses else [1, 2, 3, 4]
    for course in course_list:
        builder.button(
            text=f"{course} курс",
            callback_data=MenuCB(level=2, stage=stage, course=course),
        )
    builder.button(text="⬅️ Назад", callback_data=MenuCB(level=0))
    builder.adjust(2, 2, 1)
    return builder.as_markup()


def group_keyboard(
    stage: str,
    course: int,
    groups: Sequence[str],
) -> InlineKeyboardMarkup:
    """Build level 2 keyboard (group selection)."""
    builder = InlineKeyboardBuilder()
    for group in groups:
        builder.button(
            text=group,
            callback_data=MenuCB(level=3, stage=stage, course=course, group=group),
        )
    builder.adjust(2)
    builder.row()
    builder.button(
        text="⬅️ Назад",
        callback_data=MenuCB(level=1, stage=stage),
    )
    return builder.as_markup()


def day_keyboard(
    stage: str, course: int, group: str, is_favorite: bool = False
) -> InlineKeyboardMarkup:
    """Build level 3 keyboard (quick buttons + days of week)."""
    builder = InlineKeyboardBuilder()
    builder.button(text="📅 Сегодня", callback_data=QuickCB(action="today"))
    builder.button(text="➡️ Завтра", callback_data=QuickCB(action="tomorrow"))
    builder.button(text="📆 Неделя", callback_data=QuickCB(action="week"))
    builder.button(text="📚 Сессия", callback_data=QuickCB(action="session"))

    for idx, day_name in enumerate(DAYS_OF_WEEK):
        builder.button(
            text=day_name,
            callback_data=MenuCB(
                level=4, stage=stage, course=course, group=group, day=idx
            ),
        )

    builder.button(
        text="⭐ Убрать из избранного" if is_favorite else "☆ В избранное",
        callback_data=SettingsCB(action="fav", group=group),
    )
    builder.button(
        text="⬅️ Назад",
        callback_data=MenuCB(level=2, stage=stage, course=course),
    )
    builder.adjust(2, 2, 2, 2, 2, 1)
    return builder.as_markup()


def _add_week_buttons(
    builder: InlineKeyboardBuilder, target: MenuCB, current_week: int
) -> None:
    for week in range(1, 5):
        builder.button(
            text=f"[{week} нед]" if week == current_week else f"{week} нед",
            callback_data=target.model_copy(update={"week": week}),
        )


def schedule_day_keyboard(
    *,
    stage: str,
    course: int,
    group: str,
    current_day: int,
    current_week: int = 1,
) -> InlineKeyboardMarkup:
    """Build level 4 keyboard (day switcher + week + report + back)."""
    builder = InlineKeyboardBuilder()
    target = MenuCB(
        level=4, stage=stage, course=course, group=group, day=current_day, week=current_week
    )
    for idx, short in enumerate(_DAY_SHORT):
        builder.button(
            text=f"[{short}]" if idx == current_day else short,
            callback_data=target.model_copy(update={"day": idx}),
        )
    _add_week_buttons(builder, target, current_week)
    builder.button(
        text="📆 Вся неделя",
        callback_data=MenuCB(level=5, stage=stage, course=course, group=group, week=current_week),
    )
    builder.button(
        text="⚠️ Ошибка в расписании",
        callback_data=ReportCB(
            action="start",
            stage=stage,
            course=course,
            group=group,
            day=current_day,
        ),
    )
    builder.button(
        text="⬅️ Назад",
        callback_data=MenuCB(level=3, stage=stage, course=course, group=group),
    )
    builder.adjust(6, 4, 1, 1, 1)
    return builder.as_markup()


def schedule_week_keyboard(
    stage: str, course: int, group: str, *, current_week: int = 1
) -> InlineKeyboardMarkup:
    """Build keyboard for full-week view."""
    builder = InlineKeyboardBuilder()
    target = MenuCB(level=5, stage=stage, course=course, group=group)
    _add_week_buttons(builder, target, current_week)
    builder.button(text="📅 Сегодня", callback_data=QuickCB(action="today"))
    builder.button(text="➡️ Завтра", callback_data=QuickCB(action="tomorrow"))
    builder.button(
        text="📥 В календарь",
        callback_data=MenuCB(level=6, stage=stage, course=course, group=group, week=current_week),
    )
    builder.button(
        text="🖼 Картинкой",
        callback_data=MenuCB(level=8, stage=stage, course=course, group=group, week=current_week),
    )
    builder.button(
        text="📊 Нагрузка",
        callback_data=MenuCB(level=7, stage=stage, course=course, group=group, week=current_week),
    )
    builder.button(text="✖️ Скрыть", callback_data=QuickCB(action="close"))
    builder.button(
        text="⬅️ К выбору дня",
        callback_data=MenuCB(level=3, stage=stage, course=course, group=group),
    )
    builder.adjust(4, 2, 2, 2, 1)
    return builder.as_markup()


def settings_keyboard(
    selected_subgroup: int = 0,
    notify_changes: bool = False,
    digest_mode: str = "off",
    compact_mode: bool = False,
    teacher_name: str | None = None,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for number, label in enumerate(("Обе", "1 п/г", "2 п/г")):
        builder.button(
            text=f"[{label}]" if number == selected_subgroup else label,
            callback_data=SettingsCB(action="subgroup", subgroup=number),
        )
    modes = {"off": "выкл.", "morning": "утром", "evening": "вечером", "both": "утром и вечером"}
    for action, label in (
        (
            "role",
            f"👨‍🏫 Режим: Преподаватель ({teacher_name})" if teacher_name else "🎓 Режим: Студент",
        ),
        ("notify", f"Изменения: {'вкл.' if notify_changes else 'выкл.'}"),
        ("digest", f"Рассылка: {modes[digest_mode]}"),
        ("compact", f"Компактный вид: {'вкл.' if compact_mode else 'выкл.'}"),
    ):
        builder.button(text=label, callback_data=SettingsCB(action=action))
    builder.button(text="⬅️ Назад", callback_data=MenuCB(level=0))
    return builder.adjust(3, 1).as_markup()


def utility_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🏠 В меню", callback_data=MenuCB(level=0))
    builder.button(text="✖️ Скрыть", callback_data=QuickCB(action="close"))
    builder.adjust(2)
    return builder.as_markup()
