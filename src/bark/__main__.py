"""Entry point: `python -m bark`."""

import asyncio
import logging

from bark.config import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


async def _run_telegram(settings) -> None:
    from bark.mcp import load_mcp_toolsets_from_settings
    from bark.scheduler import load_pending_reminders, start_scheduler
    from bark.telegram.bot import create_bot
    from bark.web.push import multi_surface_notify

    bot, dp, _approval_manager = create_bot(settings)

    async def send_message(chat_db_id: str, text: str) -> None:
        await multi_surface_notify(chat_db_id, text, settings)

    scheduler = start_scheduler(send_message, settings)
    load_mcp_toolsets_from_settings(settings)
    await load_pending_reminders()
    logger.info("Bark Telegram polling (model=%s)", settings.primary_model)
    try:
        await dp.start_polling(bot)
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()


async def _run_web(settings) -> None:
    import uvicorn

    from bark.web.app import app

    config = uvicorn.Config(app, host=settings.web_host, port=settings.web_port, log_level="info")
    server = uvicorn.Server(config)
    await server.serve()


async def main() -> None:
    settings = get_settings()

    if settings.web_enabled and settings.telegram_enabled:
        import asyncio

        from bark.mcp import load_mcp_toolsets_from_settings
        from bark.scheduler import load_pending_reminders, start_scheduler
        from bark.telegram.bot import create_bot
        from bark.web.push import multi_surface_notify

        bot, dp, _approval_manager = create_bot(settings)

        async def send_message(chat_db_id: str, text: str) -> None:
            await multi_surface_notify(chat_db_id, text, settings)

        scheduler = start_scheduler(send_message, settings)
        load_mcp_toolsets_from_settings(settings)
        await load_pending_reminders()

        import uvicorn

        from bark.web.app import app

        config = uvicorn.Config(
            app,
            host=settings.web_host,
            port=settings.web_port,
            log_level="info",
        )
        server = uvicorn.Server(config)

        async def poll_telegram() -> None:
            logger.info("Bark running web + Telegram (model=%s)", settings.primary_model)
            try:
                await dp.start_polling(bot)
            finally:
                await bot.session.close()

        web_task = asyncio.create_task(server.serve())
        try:
            await poll_telegram()
        finally:
            web_task.cancel()
            scheduler.shutdown(wait=False)
        return

    if settings.web_enabled:
        logger.info("Bark web-only mode on %s:%s", settings.web_host, settings.web_port)
        await _run_web(settings)
        return

    if settings.telegram_enabled:
        await _run_telegram(settings)
        return

    raise RuntimeError("No surface enabled — set WEB_ENABLED or TELEGRAM_ENABLED")


if __name__ == "__main__":
    asyncio.run(main())
