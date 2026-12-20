from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from aiogram import Bot, Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.types import FSInputFile, Message
from sqlalchemy.ext.asyncio import AsyncSession

from sbt_bot.bot.keyboards import (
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
    ChatBindingRepository,
    NoteRepository,
    ScheduleRepository,
    SessionRepository,
    UserRepository,
)
from sbt_bot.parser.service import ScheduleSyncService
from sbt_bot.utils.campus import format_campuses_guide
from sbt_bot.utils.formatting import (
    format_day_schedule,
    format_session_schedule,
    format_teacher_schedule,
    format_week_schedule,
)
from sbt_bot.utils.week import (
    LESSON_TIMES,
    resolve_day_and_week,
    resolve_quick_day,
)

router = Router(name="start")


@router.message(Command("start"))
async def cmd_start(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    settings: Settings,
) -> None:
    if message.from_user is None:
        return

    user_repo = UserRepository(session)
    sched_repo = ScheduleRepository(session)

    user = await user_repo.upsert(
        user_id=message.from_user.id,
        username=message.from_user.username,
        first_name=message.from_user.first_name,
        chat_id=message.chat.id,
    )
    stages = await sched_repo.list_stages()

    caption = "<b>Выберите ступень образования:</b>"
    if user.role == "teacher" and user.teacher_name:
        caption = f"👨‍🏫 Расписание преподавателя: <b>{escape(user.teacher_name)}</b>"
    elif user.selected_group:
        caption = (
            f"Ваша сохранённая группа: <b>{escape(user.selected_group)}</b>\n"
            "Используйте быстрые кнопки или выберите другую ступень образования:"
        )

    await message.answer_photo(
        photo=FSInputFile(path=settings.picture_path(1), filename="First_step.png"),
        caption=caption,
        reply_markup=stage_keyboard(
            stages,
            saved_group=user.selected_group,
            teacher_mode=user.role == "teacher",
            favorites=await user_repo.list_favorites(user.id),
        ),
    )
    await state.set_state(MenuStates.stage)


async def _quick_group(
    message: Message, session: AsyncSession, selected_group: str | None
) -> str | None:
    if message.chat.type in {"group", "supergroup"}:
        bound = await ChatBindingRepository(session).get_chat_group(message.chat.id)
        if bound:
            return bound
    return selected_group


@router.message(Command("today", "tomorrow"))
async def cmd_quick_day(
    message: Message,
    session: AsyncSession,
    settings: Settings,
) -> None:
    if message.from_user is None:
        return

    user = await UserRepository(session).get(message.from_user.id)
    bound = await _quick_group(message, session, None)
    offset = 1 if (message.text or "").startswith("/tomorrow") else 0
    now = datetime.now(ZoneInfo(settings.timezone))
    day_idx, week_num, date_label, note = resolve_quick_day(now, offset, settings.timezone)

    if not bound and user and user.role == "teacher" and user.teacher_name:
        text = await teacher_schedule_text(
            session, user.teacher_name, week_num, day_idx, date_label, note
        )
        await message.answer(text, reply_markup=utility_keyboard())
        return
    group_name = bound or (user.selected_group if user else None)
    if not group_name:
        await message.answer("Сначала выберите группу через /start.")
        return

    entries = await ScheduleRepository(session).get_day_schedule(
        subgroup=user.selected_subgroup if user and user.selected_group == group_name else 0,
        group_name=group_name,
        week_number=week_num,
        day_of_week=day_idx,
    )
    caption = format_day_schedule(
        entries,
        compact=user.compact_mode if user else False,
        day_of_week=day_idx,
        week_number=week_num,
        group_name=group_name,
        note=note,
        notes=await NoteRepository(session).list_notes_for_group(message.from_user.id, group_name)
        if message.chat.type == "private"
        else None,
        date_label=date_label,
    )
    await message.answer_photo(
        photo=FSInputFile(path=settings.picture_path(5)),
        caption=caption,
        reply_markup=schedule_day_keyboard(
            stage=(user and user.selected_stage) or "ВО",
            course=(user and user.selected_course) or 1,
            group=group_name,
            current_week=week_num,
            current_day=day_idx,
        ),
    )


@router.message(Command("week"))
async def cmd_quick_week(
    message: Message,
    session: AsyncSession,
    settings: Settings,
) -> None:
    if message.from_user is None:
        return

    user = await UserRepository(session).get(message.from_user.id)
    bound = await _quick_group(message, session, None)
    week_num = resolve_day_and_week(tz_name=settings.timezone)[1]
    if not bound and user and user.role == "teacher" and user.teacher_name:
        text = await teacher_schedule_text(session, user.teacher_name, week_num)
        await message.answer(text, reply_markup=utility_keyboard())
        return
    group_name = bound or (user.selected_group if user else None)
    if not group_name:
        await message.answer("Сначала выберите группу через /start.")
        return

    entries = await ScheduleRepository(session).get_week_schedule(
        subgroup=user.selected_subgroup if user and user.selected_group == group_name else 0,
        group_name=group_name,
        week_number=week_num,
    )
    text = format_week_schedule(
        entries,
        week_number=week_num,
        group_name=group_name,
    )
    await message.answer(
        text=text,
        reply_markup=schedule_week_keyboard(
            stage=(user and user.selected_stage) or "ВО",
            course=(user and user.selected_course) or 1,
            group=group_name,
            current_week=week_num,
        ),
    )


@router.message(Command("campus"))
async def cmd_campus(message: Message) -> None:
    await message.answer(format_campuses_guide(), reply_markup=utility_keyboard())


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(
        "<b>Доступные команды:</b>\n"
        "/start — главное меню и выбор группы\n"
        "/bells — звонки и перемены\n"
        "/session [группа] — экзамены, консультации и зачёты\n"
        "/campus — адреса корпусов БГАС\n"
        "/today — расписание на сегодня\n"
        "/tomorrow — расписание на завтра\n"
        "/admin — панель администратора\n"
        "/week — расписание на текущую неделю\n"
        "/teacher_mode Фамилия — режим преподавателя, /teacher_mode off — студент\n"
        "/group_note предмет | текст — общая заметка старосты, без текста — удалить\n"
        "/announce текст — объявление старосты группе\n"
        "/teacher Красюк — расписание преподавателя на текущую неделю\n"
        "/settings — подгруппа, уведомления и вид расписания\n"
        "/bind группа — привязать группу к чату\n"
        "/unbind — снять привязку\n"
        "/note — личные заметки выбранной группы\n"
        "/note предмет | текст — сохранить, без текста после | — удалить\n"
        "/help — справка"
    )


@router.message(Command("sync"))
async def cmd_sync(
    message: Message,
    settings: Settings,
    sync_service: ScheduleSyncService,
) -> None:
    if message.from_user is None or message.from_user.id not in settings.admin_ids:
        await message.reply("У вас недостаточно полномочий!")
        return

    status = await message.reply("Запускаю обновление расписания...")
    groups_count, entries_count = await sync_service.sync_all()
    await status.edit_text(
        f"Синхронизация завершена: групп — <b>{groups_count}</b>, пар — <b>{entries_count}</b>."
    )


@router.message(Command("sendlogs", "sendLogs"))
async def cmd_send_logs(message: Message, settings: Settings) -> None:
    if message.from_user is None or message.from_user.id not in settings.admin_ids:
        await message.reply("У вас недостаточно полномочий!")
        return

    if not settings.log_file.exists():
        await message.reply("Файл логов ещё не создан.")
        return

    await message.reply_document(FSInputFile(settings.log_file))


@router.message(Command("settings"))
async def cmd_settings(message: Message, session: AsyncSession, settings: Settings) -> None:
    if message.from_user is None:
        return
    user = await UserRepository(session).upsert(
        user_id=message.from_user.id,
        username=message.from_user.username,
        first_name=message.from_user.first_name,
        chat_id=message.chat.id,
    )
    await message.answer_photo(
        photo=FSInputFile(path=settings.picture_path(1)),
        caption="⚙️ Настройки расписания",
        reply_markup=settings_keyboard(
            user.selected_subgroup, user.notify_changes, user.digest_mode, user.compact_mode,
            teacher_name=user.teacher_name,
        ),
    )


@router.message(Command("teacher"))
async def cmd_teacher(
    message: Message, command: CommandObject, session: AsyncSession, settings: Settings
) -> None:
    query = (command.args or "").strip()
    if not query:
        await message.answer("Укажите фамилию преподавателя, например /teacher Красюк.")
        return
    week = resolve_day_and_week(tz_name=settings.timezone)[1]
    rows = await ScheduleRepository(session).find_teacher_schedule(query, week_number=week)
    text = format_teacher_schedule(rows, query=query, week_number=week)
    chunk = ""
    for line in text.splitlines(keepends=True):
        if chunk and len(chunk) + len(line) > 4000:
            await message.answer(chunk)
            chunk = ""
        chunk += line
    await message.answer(chunk, reply_markup=utility_keyboard())


@router.message(Command("bind", "unbind"))
async def cmd_binding(message: Message, command: CommandObject, session: AsyncSession) -> None:
    if message.chat.type not in {"group", "supergroup"}:
        await message.answer("Эта команда доступна только в групповом чате.")
        return
    repo = ChatBindingRepository(session)
    if command.command == "unbind":
        removed = await repo.unbind_chat(message.chat.id)
        await message.answer("Привязка снята." if removed else "Чат не привязан к группе.")
        return

    query = (command.args or "").strip()
    if not query:
        await message.answer("Укажите группу, например /bind СИ-391.")
        return
    matches = await ScheduleRepository(session).search_groups(query)
    group = next((name for name in matches if name.casefold() == query.casefold()), None)
    if not group:
        await message.answer("Группа не найдена. Укажите полное название.")
        return
    await repo.bind_chat(message.chat.id, group)
    await message.answer(f"Чат привязан к группе <b>{escape(group)}</b>.")


@router.message(Command("teacher_mode"))
async def cmd_teacher_mode(message: Message, command: CommandObject, session: AsyncSession) -> None:
    if not message.from_user:
        return
    query = (command.args or "").strip()
    if not query or len(query) > 128:
        await message.answer("Введите /teacher_mode Фамилия или /teacher_mode off.")
        return
    repo = UserRepository(session)
    user = await repo.upsert(
        user_id=message.from_user.id,
        username=message.from_user.username,
        first_name=message.from_user.first_name,
        chat_id=message.chat.id,
    )
    name = None if query.casefold() == "off" else query
    await repo.set_teacher_mode(user.id, name)
    label = f"Преподаватель ({escape(name)})" if name else "Студент"
    await message.answer(f"Режим: {label}", reply_markup=utility_keyboard())


@router.message(Command("announce"))
async def cmd_announce(
    message: Message, command: CommandObject, session: AsyncSession, bot: Bot
) -> None:
    if not message.from_user:
        return
    repo = UserRepository(session)
    user = await repo.get(message.from_user.id)
    if not user or not user.head_group:
        await message.answer("Только для старост.")
        return
    body = (command.args or "").strip()
    if not body or len(body) > 4000:
        await message.answer("Введите /announce текст (до 4000 символов).")
        return
    group = user.head_group
    text = f"📢 <b>Объявление старосты ({escape(group)}):</b>\n{escape(body)}"
    sent = 0
    for member in await repo.list_group_members(group):
        try:
            await bot.send_message(member.id, text, parse_mode="HTML")
        except Exception:
            continue
        sent += 1
    await message.answer(f"Отправлено: {sent}.")


@router.message(Command("note", "group_note"))
async def cmd_note(message: Message, command: CommandObject, session: AsyncSession) -> None:
    if message.chat.type != "private" or not message.from_user:
        await message.answer(
            "Откройте личный чат с ботом для работы с заметками.",
            reply_markup=utility_keyboard(),
        )
        return
    user = await UserRepository(session).get(message.from_user.id)
    shared = command.command == "group_note"
    if shared and (not user or not user.head_group):
        await message.answer("Только для старост.")
        return
    group = (user.head_group if shared else user.selected_group) if user else None
    if not user or not group:
        await message.answer(
            "Сначала выберите группу через /start.",
            reply_markup=utility_keyboard(),
        )
        return
    repo = NoteRepository(session)
    args = (command.args or "").strip()
    if not args:
        notes = (
            await repo.list_shared_notes(group)
            if shared
            else await repo.list_notes_for_group(user.id, group)
        )
        if not notes:
            await message.answer(
                f"Заметок нет. Введите /{command.command} предмет | текст.",
                reply_markup=utility_keyboard(),
            )
            return
        text = f"<b>Заметки для {escape(group)}</b>"
        for subject, body in notes.items():
            line = f"\n<b>{escape(subject)}</b> — {escape(body)}"
            if len(text) + len(line) > 4000:
                await message.answer(text)
                text = ""
            text += line
        await message.answer(text, reply_markup=utility_keyboard())
        return
    subject, separator, body = args.partition("|")
    subject, body = subject.strip(), body.strip()
    if not separator or not subject or len(subject) > 256:
        await message.answer(
            f"Формат: /{command.command} предмет | текст. Предмет — до 256 символов.",
            reply_markup=utility_keyboard(),
        )
        return
    if body:
        await repo.upsert_note(user.id, group, subject, body, is_shared=shared)
        await message.answer("Заметка сохранена.", reply_markup=utility_keyboard())
    else:
        removed = await repo.delete_note(user.id, group, subject, is_shared=shared)
        await message.answer(
            "Заметка удалена." if removed else "Заметка не найдена.",
            reply_markup=utility_keyboard(),
        )


@router.message(Command("bells"))
async def cmd_bells(message: Message) -> None:
    lines = ["🔔 <b>Расписание звонков</b>"]
    previous_end = None
    for number, interval in LESSON_TIMES.items():
        start, end = interval.split(" - ")
        if previous_end:
            gap = datetime.strptime(start, "%H:%M") - previous_end
            lines.append(f"Перемена — {gap.seconds // 60} мин")
        lines.append(f"<b>{number} пара</b> · {interval}")
        previous_end = datetime.strptime(end, "%H:%M")
    await message.answer("\n".join(lines), reply_markup=utility_keyboard())


@router.message(Command("session"))
async def cmd_session(message: Message, command: CommandObject, session: AsyncSession) -> None:
    group = (command.args or "").strip().upper()
    if not group and message.from_user:
        user = await UserRepository(session).get(message.from_user.id)
        group = await _quick_group(message, session, user.selected_group if user else None)
    if not group or len(group) > 32:
        await message.answer("Выберите группу через /start или введите /session ИП591.")
        return
    entries = await SessionRepository(session).get_group_session(group)
    await message.answer(
        format_session_schedule(entries, group_name=group),
        reply_markup=utility_keyboard(),
    )
