"""Agent dependency injection."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession

from bark.config import Settings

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
    pending_files: list = field(default_factory=list)

    def collect_file(self, file) -> None:
        self.pending_files.append(file)
