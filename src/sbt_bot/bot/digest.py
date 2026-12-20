import logging

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from sbt_bot.bot.teacher import teacher_schedule_text
from sbt_bot.db.repositories import ScheduleRepository, UserRepository
from sbt_bot.utils.formatting import format_day_schedule
from sbt_bot.utils.week import resolve_day_and_week

logger = logging.getLogger(__name__)


async def send_daily_digest(
    bot: Bot, session_factory: async_sessionmaker[AsyncSession], *, mode: str, tz_name: str
) -> None:
    offset = {"morning": 0, "evening": 1}[mode]
    day, week, shifted = resolve_day_and_week(offset_days=offset, tz_name=tz_name)
    if shifted:
        return

    async with session_factory() as session:
        users = await UserRepository(session).list_digest_subscribers([mode, "both"])

    for user in users:
        try:
            async with session_factory() as session:
                if user.role == "teacher" and user.teacher_name:
                    text = await teacher_schedule_text(session, user.teacher_name, week, day)
                else:
                    entries = await ScheduleRepository(session).get_day_schedule(
                        group_name=user.selected_group,
                        subgroup=user.selected_subgroup,
                        week_number=week,
                        day_of_week=day,
                    )
                    text = format_day_schedule(
                        entries,
                        group_name=user.selected_group,
                        day_of_week=day,
                        week_number=week,
                        compact=user.compact_mode,
                    )
            await bot.send_message(chat_id=user.id, text=text, parse_mode="HTML")
        except Exception:
            logger.exception("Digest failed for %s", user.id)
