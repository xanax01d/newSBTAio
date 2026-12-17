from sbt_bot.bot.handlers.admin import router as admin_router
from sbt_bot.bot.handlers.inline import router as inline_router
from sbt_bot.bot.handlers.menu import router as menu_router
from sbt_bot.bot.handlers.report import router as report_router
from sbt_bot.bot.handlers.start import router as start_router

__all__ = ["admin_router", "inline_router", "menu_router", "report_router", "start_router"]
