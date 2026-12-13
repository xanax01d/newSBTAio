import logging
from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from sbt_bot.db.repositories import ParsedLessonDTO, ScheduleRepository
from sbt_bot.parser.base import ScheduleSource

logger = logging.getLogger(__name__)


class ScheduleSyncService:
    """Coordinates schedule sources and persists parsed lessons to PostgreSQL."""

    def __init__(
        self,
        *,
        sources: Sequence[ScheduleSource],
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self.sources = sources
        self.session_factory = session_factory

    async def sync_all(self) -> tuple[int, int]:
        """Fetch lessons from all sources and atomically update the database."""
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

            groups_count, entries_count = await repo.replace_schedule_entries(collected)
            logger.info(
                "Schedule sync complete: %d groups, %d entries saved",
                groups_count,
                entries_count,
            )
            return groups_count, entries_count
