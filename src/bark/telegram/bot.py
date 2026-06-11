"""Telegram bot wiring and middleware."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware, Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import TelegramObject

from bark.config import Settings
from bark.db.session import AsyncSessionLocal
from bark.telegram.approval import ApprovalManager
from bark.telegram.handlers import router

logger = logging.getLogger(__name__)


class AuthMiddleware(BaseMiddleware):
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._logged_blocked: set[int] = set()

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user and not self.settings.is_user_allowed(user.id):
            if user.id not in self._logged_blocked:
                logger.warning("Blocked unauthorized user %s", user.id)
                self._logged_blocked.add(user.id)
            return None
        return await handler(event, data)


class DbSessionMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        async with AsyncSessionLocal() as session:
            data["db"] = session
            return await handler(event, data)


class ContextMiddleware(BaseMiddleware):
    def __init__(self, settings: Settings, approval_manager: ApprovalManager) -> None:
        self.settings = settings
        self.approval_manager = approval_manager

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        data["settings"] = self.settings
        data["approval_manager"] = self.approval_manager
        return await handler(event, data)


def create_bot(settings: Settings) -> tuple[Bot, Dispatcher, ApprovalManager]:
    bot = Bot(
        token=settings.telegram_bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    approval_manager = ApprovalManager(bot)

    dp.update.middleware(AuthMiddleware(settings))
    dp.update.middleware(DbSessionMiddleware())
    dp.update.middleware(ContextMiddleware(settings, approval_manager))

    dp.include_router(router)
    return bot, dp, approval_manager
