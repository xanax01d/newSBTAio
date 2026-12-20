from aiogram import Router
from aiogram.types import InlineQuery, InlineQueryResultArticle, InputTextMessageContent
from sqlalchemy.ext.asyncio import AsyncSession

from sbt_bot.config import Settings
from sbt_bot.db.repositories import ScheduleRepository, UserRepository
from sbt_bot.utils.formatting import format_day_schedule, format_week_schedule
from sbt_bot.utils.week import get_current_week, resolve_day_and_week

router = Router()


@router.inline_query()
async def inline_schedule(
    inline_query: InlineQuery, session: AsyncSession, settings: Settings
) -> None:
    repo = ScheduleRepository(session)
    query = inline_query.query.strip()
    if query:
        groups = await repo.search_groups(query, limit=5)
    else:
        user = await UserRepository(session).get(inline_query.from_user.id)
        groups = [user.selected_group] if user and user.selected_group else []

    day, day_week, shifted = resolve_day_and_week(tz_name=settings.timezone)
    week = get_current_week(tz_name=settings.timezone) if shifted else day_week
    results = []
    for index, group in enumerate(groups):
        entries = await repo.get_week_schedule(group_name=group, week_number=week)
        today = format_day_schedule(
            [entry for entry in entries if entry.day_of_week == day],
            group_name=group,
            day_of_week=day,
            week_number=week,
        ) if not shifted else "Сегодня воскресенье. Пар нет."
        weekly = format_week_schedule(entries, group_name=group, week_number=week)
        for key, label, text in (("day", "Сегодня", today), ("week", "Вся неделя", weekly)):
            results.append(
                InlineQueryResultArticle(
                    id=f"{index}-{key}",
                    title=f"{group} • {label}",
                    input_message_content=InputTextMessageContent(
                        message_text=text, parse_mode="HTML"
                    ),
                )
            )
    await inline_query.answer(results, is_personal=True, cache_time=30)
