import logging
from collections.abc import Sequence
from html import escape

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from sbt_bot.db.repositories import (
    ParsedLessonDTO,
    ScheduleRepository,
    SessionRepository,
    UserRepository,
)
from sbt_bot.parser.base import ScheduleSource
from sbt_bot.parser.bsac_session import BsacSessionSource

logger = logging.getLogger(__name__)


class ScheduleSyncService:
    """Coordinates schedule sources and persists parsed lessons to PostgreSQL."""

    def __init__(
        self,
        *,
        sources: Sequence[ScheduleSource],
        session_factory: async_sessionmaker[AsyncSession],
        session_source: BsacSessionSource | None = None,
        bot: Bot | None = None,
    ) -> None:
        self.session_source = session_source
        self.bot = bot
        self.sources = sources
        self.session_factory = session_factory

    async def sync_all(self) -> tuple[int, int]:
        """Fetch lessons from all sources and atomically update the database."""
        if self.session_source is not None:
            try:
                events = await self.session_source.fetch_entries()
                if events:
                    async with self.session_factory() as session:
                        await SessionRepository(session).replace_session_entries(events)
            except Exception:
                logger.exception("Session schedule sync failed")

        collected: list[ParsedLessonDTO] = []
        for source in self.sources:
            try:
                lessons = await source.fetch_lessons()
                logger.info("Source %s yielded %d lessons", source.name, len(lessons))
                collected.extend(lessons)
            except Exception:
                logger.exception("Schedule source %s failed", source.name)

        async with self.session_factory() as session:
            repo = ScheduleRepository(session)
            existing_groups, existing_entries = await repo.count_schedule_stats()
            new_groups = len({item.group_name for item in collected})
            if existing_entries > 0 and (
                len(collected) < existing_entries * 0.5 or new_groups < existing_groups * 0.5
            ):
                logger.error(
                    "Skipping schedule replacement: groups %d -> %d, entries %d -> %d",
                    existing_groups,
                    new_groups,
                    existing_entries,
                    len(collected),
                )
                return 0, 0
            if not collected:
                logger.warning("No lessons collected from any source")
                return 0, 0

            names = sorted({item.group_name for item in collected})
            before = None
            if self.bot is not None and existing_entries:
                before = await repo.get_entries_snapshot(names)
            groups_count, entries_count = await repo.replace_schedule_entries(collected)
            recipients = []
            if before is not None:
                after = await repo.get_entries_snapshot(names)
                changed = [name for name in names if before.get(name) != after.get(name)]
                if changed:
                    users = await UserRepository(session).list_change_subscribers(changed)
                    recipients = [(user.id, user.selected_group) for user in users]

        if self.bot is not None:
            for user_id, group in recipients:
                try:
                    await self.bot.send_message(
                        chat_id=user_id,
                        text=f"🔔 Расписание группы <b>{escape(group)}</b> изменилось. /week",
                        parse_mode="HTML",
                    )
                except Exception:
                    logger.exception("Change notification failed for %s", user_id)

        logger.info(
            "Schedule sync complete: %d groups, %d entries saved",
            groups_count,
            entries_count,
        )
        return groups_count, entries_count
