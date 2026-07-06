"""Telegram message and command handlers."""

from __future__ import annotations

import logging
import re
import uuid
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message
from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import AsyncSession

from bark.config import Settings
from bark.conversation.constants import MODEL_PRESETS
from bark.conversation.timing import TurnTimer
from bark.conversation.tokens import TurnTokenTracker, should_track_turn_tokens
from bark.conversation.turn import handle_agent_turn
from bark.memory.store import get_or_create_chat, start_new_thread
from bark.telegram.approval import ApprovalManager
from bark.telegram.formatting import thread_badge
from bark.telegram.keyboards import button_label_for_callback, decode_ui_callback_data
from bark.telegram.streaming import send_files, stream_agent_reply
from bark.telegram.voice import transcribe_voice

logger = logging.getLogger(__name__)

router = Router()


def _incoming_file_path(settings: Settings, original_name: str | None, suffix: str) -> Path:
    """Build a persistent, collision-free path for a file the user sent."""
    settings.files_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(original_name).stem if original_name else "upload"
    stem = re.sub(r"[^\w.-]+", "_", stem) or "upload"
    return settings.files_dir / f"{stem}_{uuid.uuid4().hex[:8]}{suffix}"


def _chat_kind(message: Message) -> str:
    if message.chat.type in {"group", "supergroup"}:
        return "group"
    return "private"


async def _is_addressed_to_bot(message: Message, bot: Bot, settings: Settings) -> bool:
    if message.chat.type == "private":
        return True
    if message.reply_to_message and message.reply_to_message.from_user:
        me = await bot.get_me()
        if message.reply_to_message.from_user.id == me.id:
            return True
    text = message.text or message.caption or ""
    me = await bot.get_me()
    if me.username and f"@{me.username}" in text:
        return True
    if not text.strip():
        return False

    client = AsyncOpenAI(
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
    )
    response = await client.chat.completions.create(
        model=settings.fast_model,
        messages=[
            {
                "role": "system",
                "content": (
                    "Reply with only YES or NO. Is this group chat message directed at "
                    f"the bot @{me.username or 'assistant'}?"
                ),
            },
            {"role": "user", "content": text},
        ],
        max_tokens=3,
    )
    answer = (response.choices[0].message.content or "").strip().upper()
    return answer.startswith("YES")


async def _telegram_stream(**kwargs) -> tuple[str, list]:
    bot = kwargs["bot"]
    chat_id = kwargs["chat_id"]
    return await stream_agent_reply(
        bot,
        chat_id,
        kwargs["agent"],
        kwargs["deps"],
        kwargs["user_text"],
        message_history=kwargs["history"],
        usage_limits=kwargs["usage_limits"],
        display_prefix=kwargs.get("display_prefix"),
        on_status=kwargs.get("on_status"),
        on_text=kwargs.get("on_text"),
        timer=kwargs.get("timer"),
        token_tracker=kwargs.get("token_tracker"),
        model_name=kwargs.get("model_name", ""),
    )


async def _handle_agent_turn(
    message: Message,
    bot: Bot,
    db: AsyncSession,
    settings: Settings,
    approval_manager: ApprovalManager,
    user_text: str,
) -> None:
    chat_id = message.chat.id
    track = should_track_turn_tokens(settings)
    token_tracker = TurnTokenTracker() if track else None
    timer = TurnTimer() if settings.debug_timing else None

    def _stream_kwargs(chat) -> dict:
        display_prefix = thread_badge(chat.thread_id) if settings.thread_badge_enabled else None
        return {"bot": bot, "chat_id": chat_id, "display_prefix": display_prefix}

    async def _deliver_files(files: list) -> None:
        try:
            await send_files(bot, chat_id, files)
        except Exception:
            logger.exception("Failed to send assistant files")

    await handle_agent_turn(
        db,
        settings,
        chat_id,
        _chat_kind(message),
        user_text,
        approval_manager,
        bot=bot,
        deliver_files=_deliver_files,
        timer=timer,
        token_tracker=token_tracker,
        stream_fn=_telegram_stream,
        after_prepare=_stream_kwargs,
        surface="telegram",
    )


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    await message.answer(
        "🐕 <b>Bark</b> is online.\n\n"
        "I'm your personal assistant. Ask me anything, send photos or voice notes, "
        "or use /help for commands.",
        parse_mode="HTML",
    )


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(
        "<b>Commands</b>\n"
        "/new — start a fresh conversation\n"
        "/model — change the AI model\n"
        "/remind — quick reminder syntax\n\n"
        "You can also ask me to remember facts, search the web, manage calendar, "
        "GitHub, Notion, and more.",
        parse_mode="HTML",
    )


@router.message(Command("new"))
async def cmd_new(message: Message, db: AsyncSession, settings: Settings) -> None:
    chat = await get_or_create_chat(db, message.chat.id, _chat_kind(message))
    await start_new_thread(db, settings, chat)
    await message.answer("Started a new conversation thread.")


@router.message(Command("model"))
async def cmd_model(message: Message, db: AsyncSession) -> None:
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    chat = await get_or_create_chat(db, message.chat.id, _chat_kind(message))
    current = chat.model_override or "default"
    buttons = [
        [InlineKeyboardButton(text=label, callback_data=f"model:{value}")]
        for label, value in MODEL_PRESETS
    ]
    await message.answer(
        f"Current model: <code>{current}</code>\nChoose a model:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("model:"))
async def on_model_select(callback: CallbackQuery, db: AsyncSession) -> None:
    if callback.message is None or callback.data is None:
        return
    model = callback.data.split(":", 1)[1]
    chat = await get_or_create_chat(db, callback.message.chat.id, _chat_kind(callback.message))
    chat.model_override = model
    await db.commit()
    await callback.message.edit_text(f"Model set to <code>{model}</code>", parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data.startswith("approve:"))
async def on_approve(callback: CallbackQuery, approval_manager: ApprovalManager) -> None:
    approval_id = callback.data.split(":", 1)[1] if callback.data else ""
    await approval_manager.resolve(approval_id, approved=True)
    await callback.answer("Approved")


@router.callback_query(F.data.startswith("deny:"))
async def on_deny(callback: CallbackQuery, approval_manager: ApprovalManager) -> None:
    approval_id = callback.data.split(":", 1)[1] if callback.data else ""
    await approval_manager.resolve(approval_id, approved=False)
    await callback.answer("Denied")


@router.callback_query(F.data.startswith("ui:"))
async def on_ui_button(
    callback: CallbackQuery,
    bot: Bot,
    db: AsyncSession,
    settings: Settings,
    approval_manager: ApprovalManager,
) -> None:
    if callback.message is None or callback.data is None:
        return
    from aiogram.exceptions import TelegramBadRequest

    payload = decode_ui_callback_data(callback.data)
    label = button_label_for_callback(callback.message.reply_markup, callback.data)
    await callback.answer(label or payload)
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except TelegramBadRequest:
        pass

    if label:
        prompt = f"[Button pressed: {label} ({payload})]"
    else:
        prompt = f"[Button pressed: {payload}]"
    await _handle_agent_turn(callback.message, bot, db, settings, approval_manager, prompt)


@router.message(Command("remind"))
async def cmd_remind(message: Message) -> None:
    await message.answer(
        "Usage: /remind 2026-06-11T15:30:00 Stretch\n"
        "Or just ask: “remind me in 10 minutes to …”",
    )


@router.message(F.voice)
async def on_voice(
    message: Message,
    bot: Bot,
    db: AsyncSession,
    settings: Settings,
    approval_manager: ApprovalManager,
) -> None:
    if not await _is_addressed_to_bot(message, bot, settings):
        return
    try:
        transcript = await transcribe_voice(bot, message, settings)
    except Exception as exc:
        await message.answer(f"Could not transcribe voice: {exc}")
        return
    quoted = f"[Voice note transcript]\n{transcript}"
    await _handle_agent_turn(message, bot, db, settings, approval_manager, quoted)


@router.message(F.photo)
async def on_photo(
    message: Message,
    bot: Bot,
    db: AsyncSession,
    settings: Settings,
    approval_manager: ApprovalManager,
) -> None:
    if not await _is_addressed_to_bot(message, bot, settings):
        return
    photo = message.photo[-1]
    file = await bot.get_file(photo.file_id)
    path = _incoming_file_path(settings, "photo", ".jpg")
    await bot.download_file(file.file_path, destination=path)
    caption = message.caption or "What's in this image?"
    prompt = f"{caption}\n[Image saved at: {path}]"
    await _handle_agent_turn(message, bot, db, settings, approval_manager, prompt)


@router.message(F.document)
async def on_document(
    message: Message,
    bot: Bot,
    db: AsyncSession,
    settings: Settings,
    approval_manager: ApprovalManager,
) -> None:
    if not message.document or not await _is_addressed_to_bot(message, bot, settings):
        return
    file = await bot.get_file(message.document.file_id)
    suffix = Path(message.document.file_name or "file").suffix
    path = _incoming_file_path(settings, message.document.file_name, suffix)
    await bot.download_file(file.file_path, destination=path)
    caption = message.caption or f"Process this file: {message.document.file_name}"
    prompt = f"{caption}\n[File saved at: {path}]"
    await _handle_agent_turn(message, bot, db, settings, approval_manager, prompt)


@router.message(F.text)
async def on_text(
    message: Message,
    bot: Bot,
    db: AsyncSession,
    settings: Settings,
    approval_manager: ApprovalManager,
) -> None:
    if not message.text or message.text.startswith("/"):
        return
    if not await _is_addressed_to_bot(message, bot, settings):
        return
    await _handle_agent_turn(message, bot, db, settings, approval_manager, message.text)
