import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.types import BotCommand
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from redis.asyncio import Redis

from sbt_bot.bot.digest import send_daily_digest
from sbt_bot.bot.handlers import (
    admin_router,
    inline_router,
    menu_router,
    report_router,
    start_router,
)
from sbt_bot.bot.middlewares import BanCheckMiddleware, DbSessionMiddleware
from sbt_bot.config import Settings, load_settings
from sbt_bot.db import create_engine_and_sessionmaker
from sbt_bot.logging_setup import setup_logging
from sbt_bot.parser import (
    BsacPdfScheduleSource,
    BsacSessionSource,
    BsacXlsScheduleSource,
    BsacXlsxScheduleSource,
    ScheduleSyncService,
)

logger = logging.getLogger(__name__)


async def run_bot(settings: Settings) -> None:
    """Initialize dependencies, start background sync, and run polling."""
    engine, session_factory = create_engine_and_sessionmaker(settings.database_url)
    redis = Redis.from_url(settings.redis_url)
    storage = RedisStorage(redis=redis)

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=storage)

    dp.update.middleware(DbSessionMiddleware(session_factory, settings))
    dp.update.middleware(BanCheckMiddleware())

    pdf_source = BsacPdfScheduleSource(stage_urls={"ВО Дневное": settings.bsac_vo_url})
    xlsx_source = BsacXlsxScheduleSource(stage_urls={"ВО Заочное": settings.bsac_vo_zo_url})
    xls_source = BsacXlsScheduleSource(stage_urls={"ССО Дневное": settings.bsac_sso_url})
    sync_service = ScheduleSyncService(
        bot=bot,
        session_source=BsacSessionSource(),
        sources=[pdf_source, xls_source, xlsx_source],
        session_factory=session_factory,
    )
    dp["sync_service"] = sync_service

    dp.include_routers(admin_router, start_router, menu_router, report_router, inline_router)

    scheduler = AsyncIOScheduler(timezone=settings.timezone)
    scheduler.add_job(
        sync_service.sync_all,
        trigger="interval",
        minutes=settings.parse_interval_minutes,
        id="schedule_sync",
        replace_existing=True,
    )
    for mode, days, hour, minute in (
        ("morning", "mon-sat", 7, 30),
        ("evening", "sun,mon-fri", 20, 0),
    ):
        scheduler.add_job(
            send_daily_digest,
            trigger="cron",
            day_of_week=days,
            hour=hour,
            minute=minute,
            args=(bot, session_factory),
            kwargs={"mode": mode, "tz_name": settings.timezone},
            id=f"digest_{mode}",
        )
    scheduler.start()

    # Initial sync in background so bot starts responding immediately
    asyncio.create_task(sync_service.sync_all())

    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await bot.set_my_commands([
            BotCommand(command="start", description="Выбрать группу"),
            BotCommand(command="today", description="Пары сегодня"),
            BotCommand(command="tomorrow", description="Пары завтра"),
            BotCommand(command="week", description="Расписание на неделю"),
            BotCommand(command="session", description="Экзамены и зачёты"),
            BotCommand(command="teacher", description="Поиск по преподавателю"),
            BotCommand(command="bells", description="Расписание звонков"),
            BotCommand(command="campus", description="Адреса корпусов"),
            BotCommand(command="settings", description="Настройки расписания"),
            BotCommand(command="teacher_mode", description="Режим преподавателя"),
            BotCommand(command="group_note", description="Заметки старосты"),
            BotCommand(command="announce", description="Объявление старосты"),
            BotCommand(command="note", description="Личные заметки"),
            BotCommand(command="bind", description="Привязать группу к чату"),
            BotCommand(command="help", description="Справка"),
        ])
        logger.info("Starting bot polling...")
        await dp.start_polling(bot)
    finally:
        logger.info("Shutting down...")
        scheduler.shutdown(wait=False)
        await bot.session.close()
        await redis.aclose()
        await engine.dispose()


def run() -> None:
    """CLI entrypoint."""
    settings = load_settings()
    setup_logging(level=settings.log_level, log_file=settings.log_file)
    try:
        asyncio.run(run_bot(settings))
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot stopped.")


if __name__ == "__main__":
    run()
