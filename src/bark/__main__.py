"""Entry point: `python -m bark`."""

import asyncio
import logging

from bark.config import get_settings
from bark.mcp import load_mcp_toolsets_from_settings
from bark.scheduler import load_pending_reminders, start_scheduler
from bark.telegram.bot import create_bot

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


async def main() -> None:
    settings = get_settings()
    bot, dp, _approval_manager = create_bot(settings)
    async def send_message(chat_id: int, text: str) -> None:
        await bot.send_message(chat_id, text)

    scheduler = start_scheduler(send_message, settings)
    load_mcp_toolsets_from_settings(settings)
    await load_pending_reminders()
    logger.info("Bark is polling (model=%s)", settings.primary_model)
    try:
        await dp.start_polling(bot)
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
