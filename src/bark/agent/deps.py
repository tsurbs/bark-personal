"""Agent dependency injection."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession

from bark.config import Settings
from bark.tools.types import InlineKeyboardLayout, SendFile

if TYPE_CHECKING:
    from bark.approval.protocol import ApprovalManagerProtocol


@dataclass
class AgentDeps:
    db: AsyncSession | None
    settings: Settings
    bot: Bot | None = None
    chat_id: int | None = None
    user_message: str = ""
    relevant_memories: list[str] = field(default_factory=list)
    previous_session_summary: str | None = None
    previous_session_ended_at: datetime | None = None
    approval_manager: ApprovalManagerProtocol | None = None
    pending_files: list[SendFile] = field(default_factory=list)
    pending_keyboard: InlineKeyboardLayout | None = None

    def collect_file(self, file: SendFile) -> None:
        self.pending_files.append(file)

    def set_keyboard(self, keyboard: InlineKeyboardLayout) -> None:
        self.pending_keyboard = keyboard
