"""Stream agent responses to Telegram with throttled edits."""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramRetryAfter
from aiogram.types import FSInputFile, Message
from pydantic_ai import Agent
from pydantic_ai.usage import UsageLimits

from bark.agent.deps import AgentDeps
from bark.conversation.stream import stream_agent_turn
from bark.telegram.formatting import markdown_to_telegram_html, split_message
from bark.tools.types import SendFile

logger = logging.getLogger(__name__)


async def stream_agent_reply(
    bot: Bot,
    chat_id: int,
    agent: Agent[AgentDeps, str],
    deps: AgentDeps,
    user_prompt: str,
    *,
    message_history: list | None = None,
    usage_limits: UsageLimits | None = None,
) -> tuple[str, list[SendFile]]:
    await bot.send_chat_action(chat_id, "typing")
    draft: Message = await bot.send_message(chat_id, "…")

    accumulated = ""
    last_edit = 0.0
    edit_interval = 1.0

    async def _safe_edit(text: str) -> None:
        nonlocal last_edit
        now = asyncio.get_running_loop().time()
        if now - last_edit < edit_interval:
            return
        html_text = markdown_to_telegram_html(text) or "…"
        try:
            await bot.edit_message_text(
                html_text,
                chat_id=chat_id,
                message_id=draft.message_id,
                parse_mode="HTML",
            )
            last_edit = now
        except TelegramRetryAfter as exc:
            await asyncio.sleep(exc.retry_after)
            await _safe_edit(text)
        except Exception:
            logger.debug("Edit failed", exc_info=True)

    async def on_status(status: str) -> None:
        await _safe_edit(status)

    async def on_text(text: str) -> None:
        nonlocal accumulated
        accumulated = text
        await _safe_edit(text)

    final_text, pending_files = await stream_agent_turn(
        agent,
        deps,
        user_prompt,
        message_history=message_history,
        usage_limits=usage_limits,
        on_status=on_status,
        on_text=on_text,
    )

    chunks = split_message(markdown_to_telegram_html(final_text))
    try:
        await bot.edit_message_text(
            chunks[0],
            chat_id=chat_id,
            message_id=draft.message_id,
            parse_mode="HTML",
        )
    except Exception:
        await bot.send_message(chat_id, chunks[0], parse_mode="HTML")

    for extra in chunks[1:]:
        await bot.send_message(chat_id, extra, parse_mode="HTML")

    return final_text, pending_files


async def send_files(bot: Bot, chat_id: int, files: list[SendFile]) -> None:
    for item in files:
        input_file = FSInputFile(str(item.path))
        if item.as_photo:
            await bot.send_photo(chat_id, input_file, caption=item.caption or None)
        else:
            await bot.send_document(chat_id, input_file, caption=item.caption or None)
