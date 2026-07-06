"""Stream agent responses to Telegram with throttled edits."""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.types import FSInputFile, Message
from pydantic_ai import Agent
from pydantic_ai.usage import UsageLimits

from bark.agent.deps import AgentDeps
from bark.conversation.stream import stream_agent_turn
from bark.telegram.formatting import markdown_to_telegram_html, split_message
from bark.telegram.keyboards import build_inline_keyboard
from bark.tools.types import SendFile

logger = logging.getLogger(__name__)

TELEGRAM_MAX_MESSAGE_LENGTH = 4096
_SAFE_EDIT_RETRY_AFTER_MAX = 2
_FINAL_EDIT_RETRY_AFTER_MAX = 3
_SEND_RETRY_AFTER_MAX = 3


def _is_message_not_modified(exc: TelegramBadRequest) -> bool:
    return "message is not modified" in str(exc).lower()


def _plain_display_text(text: str, display_prefix: str | None) -> str:
    if display_prefix:
        return f"{display_prefix} {text}"
    return text


async def stream_agent_reply(
    bot: Bot,
    chat_id: int,
    agent: Agent[AgentDeps, str],
    deps: AgentDeps,
    user_prompt: str,
    *,
    message_history: list | None = None,
    usage_limits: UsageLimits | None = None,
    display_prefix: str | None = None,
    timer=None,
    token_tracker=None,
    model_name: str = "",
) -> tuple[str, list[SendFile]]:
    await bot.send_chat_action(chat_id, "typing")
    draft: Message = await bot.send_message(chat_id, "…")

    accumulated = ""
    last_edit = 0.0
    edit_interval = 1.0
    last_successful_html: str | None = None

    def _display_chunks(text: str) -> list[str]:
        html_text = markdown_to_telegram_html(text) or "…"
        if display_prefix:
            html_text = f"{display_prefix} {html_text}"
        return split_message(html_text)

    def _plain_chunks(text: str) -> list[str]:
        return split_message(_plain_display_text(text, display_prefix))

    async def _safe_edit(text: str, *, retry_after_attempt: int = 0) -> None:
        nonlocal last_edit, last_successful_html
        now = asyncio.get_running_loop().time()
        if now - last_edit < edit_interval:
            return
        html_text = _display_chunks(text)[0]
        try:
            await bot.edit_message_text(
                html_text,
                chat_id=chat_id,
                message_id=draft.message_id,
                parse_mode="HTML",
            )
            last_edit = now
            last_successful_html = html_text
        except TelegramRetryAfter as exc:
            if retry_after_attempt < _SAFE_EDIT_RETRY_AFTER_MAX:
                await asyncio.sleep(exc.retry_after)
                await _safe_edit(text, retry_after_attempt=retry_after_attempt + 1)
        except TelegramBadRequest as exc:
            if _is_message_not_modified(exc):
                last_edit = now
                last_successful_html = html_text
            else:
                logger.debug("Edit failed", exc_info=True)
        except Exception:
            logger.debug("Edit failed", exc_info=True)

    async def on_status(status: str) -> None:
        await _safe_edit(status)

    async def on_text(text: str) -> None:
        nonlocal accumulated
        accumulated = text
        await _safe_edit(text)

    final_text, pending_files, pending_keyboard = await stream_agent_turn(
        agent,
        deps,
        user_prompt,
        message_history=message_history,
        usage_limits=usage_limits,
        on_status=on_status,
        on_text=on_text,
        timer=timer,
        token_tracker=token_tracker,
        model_name=model_name,
    )

    reply_markup = None
    if pending_keyboard is not None:
        reply_markup = build_inline_keyboard(pending_keyboard)

    chunks = _display_chunks(final_text)
    plain_chunks = _plain_chunks(final_text)
    final_html = chunks[0] or "…"
    plain_final = _plain_display_text(final_text, display_prefix)[:TELEGRAM_MAX_MESSAGE_LENGTH]

    async def _edit_draft_plain() -> None:
        try:
            await bot.edit_message_text(
                plain_final,
                chat_id=chat_id,
                message_id=draft.message_id,
                reply_markup=reply_markup,
            )
        except TelegramBadRequest as exc:
            if not _is_message_not_modified(exc):
                logger.warning("Plain-text final edit failed", exc_info=True)
        except Exception:
            logger.warning("Plain-text final edit failed", exc_info=True)

    if final_html != last_successful_html or reply_markup is not None:
        for attempt in range(_FINAL_EDIT_RETRY_AFTER_MAX):
            try:
                await bot.edit_message_text(
                    final_html,
                    chat_id=chat_id,
                    message_id=draft.message_id,
                    parse_mode="HTML",
                    reply_markup=reply_markup,
                )
                break
            except TelegramRetryAfter as exc:
                if attempt < _FINAL_EDIT_RETRY_AFTER_MAX - 1:
                    await asyncio.sleep(exc.retry_after)
                else:
                    logger.warning("Final edit rate-limited after retries", exc_info=True)
                    await _edit_draft_plain()
            except TelegramBadRequest as exc:
                if _is_message_not_modified(exc):
                    break
                logger.warning("Final HTML edit failed, falling back to plain text", exc_info=True)
                await _edit_draft_plain()
                break
            except Exception:
                logger.warning("Final edit failed", exc_info=True)
                await _edit_draft_plain()
                break

    async def _send_extra_chunk(html_chunk: str, plain_chunk: str) -> None:
        for attempt in range(_SEND_RETRY_AFTER_MAX):
            try:
                await bot.send_message(chat_id, html_chunk, parse_mode="HTML")
                return
            except TelegramRetryAfter as exc:
                if attempt < _SEND_RETRY_AFTER_MAX - 1:
                    await asyncio.sleep(exc.retry_after)
                    continue
                logger.warning("Extra chunk rate-limited after retries", exc_info=True)
                return
            except TelegramBadRequest:
                logger.warning(
                    "Extra chunk HTML send failed, falling back to plain text",
                    exc_info=True,
                )
                try:
                    await bot.send_message(
                        chat_id,
                        plain_chunk[:TELEGRAM_MAX_MESSAGE_LENGTH],
                    )
                except Exception:
                    logger.warning("Extra chunk plain-text send failed", exc_info=True)
                return
            except Exception:
                logger.warning("Extra chunk send failed", exc_info=True)
                return

    for i, extra in enumerate(chunks[1:], start=1):
        plain_extra = plain_chunks[i] if i < len(plain_chunks) else extra
        await _send_extra_chunk(extra, plain_extra)

    return final_text, pending_files


async def send_files(bot: Bot, chat_id: int, files: list[SendFile]) -> None:
    for item in files:
        input_file = FSInputFile(str(item.path))
        if item.as_photo:
            await bot.send_photo(chat_id, input_file, caption=item.caption or None)
        else:
            await bot.send_document(chat_id, input_file, caption=item.caption or None)
