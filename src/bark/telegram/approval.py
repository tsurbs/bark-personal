"""Human-in-the-loop approval for destructive tools."""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, field

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bark.approval.protocol import APPROVAL_TIMEOUT_SECONDS

logger = logging.getLogger(__name__)


@dataclass
class PendingApproval:
    approval_id: str
    description: str
    chat_id: int | str
    message_id: int | None = None
    future: asyncio.Future[bool] = field(default_factory=asyncio.Future)


class ApprovalManager:
    def __init__(self, bot: Bot) -> None:
        self.bot = bot
        self._pending: dict[str, PendingApproval] = {}

    def get(self, approval_id: str) -> PendingApproval | None:
        return self._pending.get(approval_id)

    async def request_approval(self, chat_id: int | str, description: str) -> bool:
        approval_id = str(uuid.uuid4())[:8]
        future: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        pending = PendingApproval(
            approval_id=approval_id,
            description=description,
            chat_id=chat_id,
            future=future,
        )
        self._pending[approval_id] = pending

        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text="✅ Approve", callback_data=f"approve:{approval_id}"),
                    InlineKeyboardButton(text="❌ Deny", callback_data=f"deny:{approval_id}"),
                ]
            ]
        )
        sent = await self.bot.send_message(
            chat_id,
            f"⚠️ <b>Approval required</b>\n\n{description}",
            reply_markup=keyboard,
            parse_mode="HTML",
        )
        pending.message_id = sent.message_id

        try:
            return await asyncio.wait_for(future, timeout=APPROVAL_TIMEOUT_SECONDS)
        except TimeoutError:
            await self.bot.send_message(chat_id, "⏱ Approval timed out. Action cancelled.")
            return False
        finally:
            self._pending.pop(approval_id, None)

    async def resolve(self, approval_id: str, approved: bool) -> bool:
        pending = self._pending.get(approval_id)
        if pending is None or pending.future.done():
            return False
        pending.future.set_result(approved)
        status = "approved" if approved else "denied"
        try:
            await self.bot.edit_message_text(
                f"{'✅' if approved else '❌'} Action {status}.",
                chat_id=pending.chat_id,
                message_id=pending.message_id,
            )
        except Exception:
            logger.debug("Could not edit approval message", exc_info=True)
        return True
