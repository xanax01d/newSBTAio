import asyncio
from contextlib import suppress
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, FSInputFile, InputMediaPhoto, Message
from sqlalchemy.ext.asyncio import AsyncSession

from sbt_bot.bot.callbacks import MenuCB, QuickCB, SettingsCB
from sbt_bot.bot.keyboards import (
    course_keyboard,
    day_keyboard,
    group_keyboard,
    schedule_day_keyboard,
    schedule_week_keyboard,
    settings_keyboard,
    stage_keyboard,
    utility_keyboard,
)
from sbt_bot.bot.states import MenuStates
from sbt_bot.bot.teacher import teacher_schedule_text
from sbt_bot.config import Settings
from sbt_bot.db.repositories import (
    NoteRepository,
    ScheduleRepository,
    SessionRepository,
    UserRepository,
)
from sbt_bot.utils.formatting import (
    format_day_schedule,
    format_session_schedule,
    format_week_schedule,
    format_workload_summary,
)
from sbt_bot.utils.ical import build_week_ics
from sbt_bot.utils.image_card import render_week_png
from sbt_bot.utils.week import (
    get_week_monday,
    resolve_day_and_week,
    resolve_quick_day,
)

router = Router(name="menu")


@router.callback_query(MenuCB.filter(F.level == 0))
async def on_select_stage(
    call: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    settings: Settings,
) -> None:
    if not isinstance(call.message, Message):
        return

    user_repo = UserRepository(session)
    sched_repo = ScheduleRepository(session)
    user = await user_repo.upsert(
        user_id=call.from_user.id,
        username=call.from_user.username,
        first_name=call.from_user.first_name,
        chat_id=call.message.chat.id,
    )
    stages = await sched_repo.list_stages()

    caption = "<b>Выберите ступень образования:</b>"
    if user.role == "teacher" and user.teacher_name:
        caption = f"👨‍🏫 Расписание преподавателя: <b>{escape(user.teacher_name)}</b>"
    elif user.selected_group:
        caption = (
            f"Ваша сохранённая группа: <b>{escape(user.selected_group)}</b>\n"
            "Используйте быстрые кнопки или выберите ступень образования:"
        )

    photo = FSInputFile(path=settings.picture_path(1), filename="First_step.png")
    markup = stage_keyboard(
        stages,
        saved_group=user.selected_group,
        teacher_mode=user.role == "teacher",
        favorites=await user_repo.list_favorites(user.id),
    )
    if call.message.photo:
        with suppress(TelegramBadRequest):
            await call.message.edit_media(
                media=InputMediaPhoto(media=photo, caption=caption),
                reply_markup=markup,
            )
    else:
        await call.message.answer_photo(photo=photo, caption=caption, reply_markup=markup)
        with suppress(TelegramBadRequest):
            await call.message.delete()
    await state.set_state(MenuStates.stage)
    await call.answer()


@router.callback_query(MenuCB.filter(F.level == 1))
async def on_select_course(
    call: CallbackQuery,
    callback_data: MenuCB,
    state: FSMContext,
    session: AsyncSession,
    settings: Settings,
) -> None:
    if call.message is None:
        return

    await UserRepository(session).set_stage(call.from_user.id, callback_data.stage)
    courses = await ScheduleRepository(session).list_courses(callback_data.stage)

    with suppress(TelegramBadRequest):
        await call.message.edit_media(
            media=InputMediaPhoto(
                media=FSInputFile(path=settings.picture_path(2)),
                caption=f"Выбранная степень: <b><i>{escape(callback_data.stage)}</i></b>",
            ),
            reply_markup=course_keyboard(callback_data.stage, courses),
        )
    await state.set_state(MenuStates.course)
    await call.answer()


@router.callback_query(MenuCB.filter(F.level == 2))
async def on_select_group(
    call: CallbackQuery,
    callback_data: MenuCB,
    state: FSMContext,
    session: AsyncSession,
    settings: Settings,
) -> None:
    if call.message is None:
        return

    await UserRepository(session).set_course(call.from_user.id, callback_data.course)
    groups = await ScheduleRepository(session).list_groups(
        callback_data.stage, callback_data.course
    )

    caption = f"Выбранный курс: <b><i>{callback_data.course} курс</i></b>"
    if not groups:
        caption += "\n\nГруппы для этого курса пока не загружены."

    with suppress(TelegramBadRequest):
        await call.message.edit_media(
            media=InputMediaPhoto(
                media=FSInputFile(path=settings.picture_path(3)),
                caption=caption,
            ),
            reply_markup=group_keyboard(callback_data.stage, callback_data.course, groups),
        )
    await state.set_state(MenuStates.group)
    await call.answer()


@router.callback_query(MenuCB.filter(F.level == 3))
async def on_select_day(
    call: CallbackQuery,
    callback_data: MenuCB,
    state: FSMContext,
    session: AsyncSession,
    settings: Settings,
) -> None:
    if call.message is None:
        return

    await UserRepository(session).set_group(call.from_user.id, callback_data.group)

    with suppress(TelegramBadRequest):
        await call.message.edit_media(
            media=InputMediaPhoto(
                media=FSInputFile(path=settings.picture_path(4)),
                caption=f"Выбранная группа: <b><i>{escape(callback_data.group)}</i></b>",
            ),
            reply_markup=day_keyboard(
                callback_data.stage,
                callback_data.course,
                callback_data.group,
                is_favorite=callback_data.group
                in await UserRepository(session).list_favorites(call.from_user.id),
            ),
        )
    await state.set_state(MenuStates.day)
    await call.answer()


@router.callback_query(MenuCB.filter(F.level == 4))
async def on_show_day_schedule(
    call: CallbackQuery,
    callback_data: MenuCB,
    state: FSMContext,
    session: AsyncSession,
    settings: Settings,
) -> None:
    if call.message is None:
        return

    user_repo = UserRepository(session)
    sched_repo = ScheduleRepository(session)

    group_name = callback_data.group
    user = await user_repo.get(call.from_user.id)
    if not group_name:
        group_name = user.selected_group if user and user.selected_group else ""

    if not group_name:
        await call.answer("Сначала выберите группу.", show_alert=True)
        return

    week_num = callback_data.week or resolve_day_and_week(tz_name=settings.timezone)[1]
    entries = await sched_repo.get_day_schedule(
        subgroup=user.selected_subgroup if user else 0,
        group_name=group_name,
        week_number=week_num,
        day_of_week=callback_data.day,
    )
    caption = format_day_schedule(
        entries,
        notes=await NoteRepository(session).list_notes_for_group(call.from_user.id, group_name)
        if call.message.chat.type == "private"
        else None,
        compact=user.compact_mode if user else False,
        day_of_week=callback_data.day,
        week_number=week_num,
        group_name=group_name,
    )

    with suppress(TelegramBadRequest):
        await call.message.edit_media(
            media=InputMediaPhoto(
                media=FSInputFile(path=settings.picture_path(5)),
                caption=caption,
            ),
            reply_markup=schedule_day_keyboard(
                stage=callback_data.stage,
                course=callback_data.course,
                group=group_name,
                current_week=week_num,
                current_day=callback_data.day,
            ),
        )
    await state.set_state(MenuStates.schedule)
    await call.answer()


@router.callback_query(QuickCB.filter(F.action.in_({"today", "tomorrow"})))
async def on_quick_day(
    call: CallbackQuery,
    callback_data: QuickCB,
    state: FSMContext,
    session: AsyncSession,
    settings: Settings,
) -> None:
    if call.message is None:
        return

    user = await UserRepository(session).get(call.from_user.id)
    offset = 1 if callback_data.action == "tomorrow" else 0
    now = datetime.now(ZoneInfo(settings.timezone))
    day_idx, week_num, date_label, note = resolve_quick_day(now, offset, settings.timezone)

    if user and user.role == "teacher" and user.teacher_name:
        text = await teacher_schedule_text(
            session, user.teacher_name, week_num, day_idx, date_label, note
        )
        await call.message.answer(text, reply_markup=utility_keyboard())
        await call.answer()
        return
    if user is None or not user.selected_group:
        await call.answer("Сначала выберите группу.", show_alert=True)
        return

    entries = await ScheduleRepository(session).get_day_schedule(
        subgroup=user.selected_subgroup,
        group_name=user.selected_group,
        week_number=week_num,
        day_of_week=day_idx,
    )
    caption = format_day_schedule(
        entries,
        notes=await NoteRepository(session).list_notes_for_group(
            call.from_user.id, user.selected_group
        )
        if call.message.chat.type == "private"
        else None,
        compact=user.compact_mode if user else False,
        day_of_week=day_idx,
        week_number=week_num,
        group_name=user.selected_group,
        note=note,
        date_label=date_label,
    )

    with suppress(TelegramBadRequest):
        await call.message.edit_media(
            media=InputMediaPhoto(
                media=FSInputFile(path=settings.picture_path(5)),
                caption=caption,
            ),
            reply_markup=schedule_day_keyboard(
                stage=user.selected_stage or "ВО",
                course=user.selected_course or 1,
                group=user.selected_group,
                current_week=week_num,
                current_day=day_idx,
            ),
        )
    await state.set_state(MenuStates.schedule)
    await call.answer()


@router.callback_query(QuickCB.filter(F.action == "week"))
async def on_quick_week(
    call: CallbackQuery,
    session: AsyncSession,
    settings: Settings,
) -> None:
    await on_show_week_schedule(call, MenuCB(level=5), session, settings)


@router.callback_query(MenuCB.filter(F.level == 7))
@router.callback_query(MenuCB.filter(F.level == 5))
async def on_show_week_schedule(
    call: CallbackQuery,
    callback_data: MenuCB,
    session: AsyncSession,
    settings: Settings,
) -> None:
    message = call.message
    if not isinstance(message, Message):
        return

    group_name = callback_data.group
    stage = callback_data.stage
    course = callback_data.course
    user = await UserRepository(session).get(call.from_user.id)
    week_num = callback_data.week or resolve_day_and_week(tz_name=settings.timezone)[1]
    if callback_data.level != 7 and user and user.role == "teacher" and user.teacher_name:
        text = await teacher_schedule_text(session, user.teacher_name, week_num)
        await message.answer(text, reply_markup=utility_keyboard())
        await call.answer()
        return
    if not group_name:
        if user is None or not user.selected_group:
            await call.answer("Сначала выберите группу.", show_alert=True)
            return
        group_name = user.selected_group
        stage = user.selected_stage or "ВО"
        course = user.selected_course or 1

    entries = await ScheduleRepository(session).get_week_schedule(
        subgroup=user.selected_subgroup if user else 0,
        group_name=group_name,
        week_number=week_num,
    )
    formatter = format_workload_summary if callback_data.level == 7 else format_week_schedule
    text = formatter(entries, week_number=week_num, group_name=group_name)
    markup = schedule_week_keyboard(stage, course, group_name, current_week=week_num)
    if message.text:
        with suppress(TelegramBadRequest):
            await message.edit_text(text, reply_markup=markup)
    else:
        await message.answer(text, reply_markup=markup)
    await call.answer()


@router.callback_query(SettingsCB.filter())
async def on_settings(
    call: CallbackQuery,
    callback_data: SettingsCB,
    session: AsyncSession,
    state: FSMContext,
    settings: Settings,
) -> None:
    repo = UserRepository(session)
    user = await repo.get(call.from_user.id)
    if user is None or not isinstance(call.message, Message):
        await call.answer("Сначала выполните /start.", show_alert=True)
        return
    group = callback_data.group
    if callback_data.action == "fav":
        added, favorites = await repo.toggle_favorite(user.id, group)
        if not added and len(favorites) == 3:
            await call.answer("Можно добавить до трёх групп.", show_alert=True)
            return
        with suppress(TelegramBadRequest):
            await call.message.edit_reply_markup(
                reply_markup=day_keyboard(
                    user.selected_stage or "ВО", user.selected_course or 1, group, added
                )
            )
        await call.answer()
        return
    if callback_data.action == "switch_group":
        if group not in await repo.list_favorites(user.id):
            await call.answer("Группы больше нет в избранном.", show_alert=True)
            return
        if not await repo.select_active_group(user.id, group):
            await call.answer("Группа недоступна.", show_alert=True)
            return
        await on_select_stage(call, state, session, settings)
        return
    if callback_data.action == "subgroup":
        if callback_data.subgroup not in (0, 1, 2):
            await call.answer("Неизвестная подгруппа.", show_alert=True)
            return
        if callback_data.subgroup == user.selected_subgroup:
            await call.answer()
            return
        await repo.set_subgroup(user.id, callback_data.subgroup)
    elif callback_data.action == "notify":
        await repo.toggle_notify_changes(user.id)
    elif callback_data.action == "role":
        if user.role != "teacher":
            await call.answer("Введите /teacher_mode Фамилия", show_alert=True)
            return
        await repo.set_teacher_mode(user.id, None)
    elif callback_data.action == "digest":
        await repo.cycle_digest_mode(user.id)
    elif callback_data.action == "compact":
        await repo.toggle_compact_mode(user.id)

    markup = settings_keyboard(
        user.selected_subgroup, user.notify_changes, user.digest_mode, user.compact_mode,
        teacher_name=user.teacher_name,
    )
    if callback_data.action == "open":
        await call.message.edit_caption(caption="⚙️ Настройки расписания", reply_markup=markup)
    else:
        await call.message.edit_reply_markup(reply_markup=markup)
    await call.answer()


@router.callback_query(QuickCB.filter(F.action == "close"))
async def on_close(call: CallbackQuery) -> None:
    if isinstance(call.message, Message):
        with suppress(TelegramBadRequest):
            await call.message.delete()
    await call.answer()


@router.callback_query(MenuCB.filter(F.level == 6))
async def on_export_week_ics(
    call: CallbackQuery,
    callback_data: MenuCB,
    session: AsyncSession,
    settings: Settings,
) -> None:
    if not isinstance(call.message, Message):
        return
    user = await UserRepository(session).get(call.from_user.id)
    group = callback_data.group
    week = callback_data.week or resolve_day_and_week(tz_name=settings.timezone)[1]
    entries = await ScheduleRepository(session).get_week_schedule(
        group_name=group, week_number=week, subgroup=user.selected_subgroup if user else 0
    )
    if not entries:
        await call.answer("На эту неделю пар не найдено.", show_alert=True)
        return
    await call.answer()
    monday = get_week_monday(week, tz_name=settings.timezone)
    data = build_week_ics(entries, group_name=group, week_number=week, week_monday=monday)
    await call.message.answer_document(
        BufferedInputFile(data, filename=f"{group}-{monday:%Y-%m-%d}.ics")
    )


@router.callback_query(MenuCB.filter(F.level == 8))
async def on_export_week_png(
    call: CallbackQuery, callback_data: MenuCB, session: AsyncSession
) -> None:
    await call.answer()
    if not isinstance(call.message, Message):
        return
    user = await UserRepository(session).get(call.from_user.id)
    group_name, week_num = callback_data.group, callback_data.week
    entries = await ScheduleRepository(session).get_week_schedule(
        group_name=group_name, week_number=week_num, subgroup=user.selected_subgroup if user else 0
    )
    png_bytes = await asyncio.to_thread(
        render_week_png, entries, group_name=group_name, week_number=week_num
    )
    await call.message.answer_photo(
        BufferedInputFile(png_bytes, filename=f"{group_name}_week{week_num}.png")
    )


@router.callback_query(QuickCB.filter(F.action == "session"))
async def on_quick_session(call: CallbackQuery, session: AsyncSession) -> None:
    user = await UserRepository(session).get(call.from_user.id)
    if not user or not user.selected_group:
        await call.answer("Выберите группу через /start.", show_alert=True)
        return
    await call.answer()
    if isinstance(call.message, Message):
        group = user.selected_group
        entries = await SessionRepository(session).get_group_session(group)
        await call.message.answer(
            format_session_schedule(entries, group_name=group),
            reply_markup=utility_keyboard(),
        )
