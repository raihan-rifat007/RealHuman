import asyncio
import logging
import os

from aiohttp import web
from aiogram import Bot, Dispatcher

from app.config import settings
from app.db.base import engine, async_session_factory
from app.db.models import Base
from app.db.queries import run_migrations
from app.handlers import commands, messages, admin
from app.llm.client import LLMClient
from app.middlewares.db_session import DbSessionMiddleware
from app.services.message_queue import MessageBatcher
from app.services.message_sender import AiogramMessageSender
from app.services.proactive_service import proactive_loop
from app.services.scheduler_service import scheduler_loop, resend_missed_on_startup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


async def health(request: web.Request) -> web.Response:
    return web.json_response({"status": "ok"})


async def start_health_server() -> web.AppRunner:
    port = int(os.getenv("PORT", "8000"))
    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logger.info("health server listening on port %s", port)
    return runner


async def main() -> None:
    llm_client = LLMClient()
    proactive_llm = LLMClient()
    bot = Bot(token=settings.bot_token)
    health_runner = None
    scheduler_task = None
    proactive_task = None

    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        logger.info("database tables created")

        async with async_session_factory() as session:
            await run_migrations(session)

        sender = AiogramMessageSender(bot)
        message_batcher = MessageBatcher(sender, async_session_factory, llm_client)

        dp = Dispatcher()
        dp.message.middleware(DbSessionMiddleware(async_session_factory, llm_client, message_batcher))
        dp.callback_query.middleware(DbSessionMiddleware(async_session_factory, llm_client))
        dp.include_router(commands.router)
        dp.include_router(admin.router)
        dp.include_router(messages.router)

        await resend_missed_on_startup(async_session_factory, sender)
        scheduler_task = asyncio.create_task(scheduler_loop(sender, async_session_factory))
        proactive_task = asyncio.create_task(proactive_loop(sender, async_session_factory, proactive_llm))
        health_runner = await start_health_server()

        me = await bot.get_me()
        logger.info("Bot API client started as @%s (id=%s)", me.username, me.id)
        logger.info("starting Telegram bot polling")
        await dp.start_polling(bot)
    finally:
        for task in (scheduler_task, proactive_task):
            if task:
                task.cancel()
        for task in (scheduler_task, proactive_task):
            if task:
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        if health_runner:
            await health_runner.cleanup()
        await llm_client.close()
        await proactive_llm.close()
        await bot.session.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
