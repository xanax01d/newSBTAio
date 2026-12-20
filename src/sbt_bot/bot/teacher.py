from sqlalchemy.ext.asyncio import AsyncSession

from sbt_bot.db.repositories import ScheduleRepository
from sbt_bot.utils.formatting import format_teacher_day_schedule, format_teacher_schedule


async def teacher_schedule_text(
    session: AsyncSession,
    query: str,
    week: int,
    day: int | None = None,
    date_label: str | None = None,
    note: str | None = None,
) -> str:
    repo = ScheduleRepository(session)
    if day is None:
        rows = await repo.find_teacher_schedule(query, week_number=week)
        return format_teacher_schedule(rows, query=query, week_number=week)
    rows = await repo.find_teacher_day_schedule(query, week_number=week, day_of_week=day)
    return format_teacher_day_schedule(
        rows, query=query, week_number=week, day_of_week=day, date_label=date_label, note=note
    )
