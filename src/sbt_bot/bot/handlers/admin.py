from html import escape

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from sbt_bot.config import Settings
from sbt_bot.db.repositories import UserRepository
from sbt_bot.parser.service import ScheduleSyncService

router = Router(name="admin")


async def _is_admin(event: Message | CallbackQuery, settings: Settings) -> bool:
    return event.from_user is not None and event.from_user.id in settings.admin_ids


router.message.filter(_is_admin)
router.callback_query.filter(_is_admin)


async def _panel(session: AsyncSession) -> str:
    stats = await UserRepository(session).get_admin_stats()
    groups = [f"{escape(name)} — {count}" for name, count in stats["top_groups"]]
    reports = [
        f"#{report.id} · {escape(report.group_name)} · {escape(report.day_name)}"
        for report in stats["recent_reports"]
    ]
    return "\n".join([
        "<b>Панель администратора</b>",
        f"Пользователей: {stats['total_users']}",
        f"Заблокировано: {stats['banned_users']}",
        f"Активных групп: {stats['active_groups']}",
        f"Занятий: {stats['total_entries']}",
        "\n<b>Популярные группы</b>",
        *(groups or ["Нет данных"]),
        "\n<b>Последние сообщения об ошибках</b>",
        *(reports or ["Нет сообщений"]),
        "\n/ban ID — заблокировать",
        "/unban ID — разблокировать",
    ])


def _keyboard():
    builder = InlineKeyboardBuilder()
    builder.button(text="🔄 Синхронизировать сейчас", callback_data="admin:sync")
    builder.button(text="📋 Обновить", callback_data="admin:refresh")
    return builder.adjust(1).as_markup()


@router.message(Command("admin"))
async def cmd_admin(message: Message, session: AsyncSession) -> None:
    await message.answer(await _panel(session), reply_markup=_keyboard())


@router.callback_query(F.data.in_({"admin:refresh", "admin:sync"}))
async def update_panel(
    call: CallbackQuery, session: AsyncSession, sync_service: ScheduleSyncService
) -> None:
    syncing = call.data == "admin:sync"
    await call.answer("Синхронизация запущена" if syncing else "Обновлено")
    if not isinstance(call.message, Message):
        return
    if syncing:
        groups, entries = await sync_service.sync_all()
        await call.message.answer(f"Синхронизация завершена. Групп: {groups}, занятий: {entries}")
    text = await _panel(session)
    if text != call.message.html_text:
        await call.message.edit_text(text, reply_markup=_keyboard())


@router.message(Command("ban", "unban"))
async def cmd_ban(message: Message, command: CommandObject, session: AsyncSession) -> None:
    arg = (command.args or "").strip()
    if not arg.isdecimal() or len(arg) > 19 or not 0 < int(arg) < 2**63:
        await message.answer(f"Использование: /{command.command} &lt;user_id&gt;")
        return
    banned = command.command == "ban"
    if not await UserRepository(session).set_ban(int(arg), banned):
        await message.answer("Пользователь не найден.")
        return
    status = "заблокирован" if banned else "разблокирован"
    await message.answer(f"Пользователь {arg} {status}.")
