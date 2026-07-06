"""Agent dependency injection."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from aiogram import Bot
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from bark.config import Settings
from bark.tools.types import InlineKeyboardLayout, SendFile

Surface = Literal["telegram", "web", "cli"]

if TYPE_CHECKING:
    from bark.approval.protocol import ApprovalManagerProtocol


class StageArtifact(BaseModel):
    """Reference to a persisted artifact, queued for delivery to the web surface."""

    id: str
    kind: str
    title: str
    body: str = ""
    url: str | None = None
    mime: str | None = None
    version: int = 1
    status: str = "static"
    author: str = "agent"
    updated: bool = False
    session_id: str | None = None


@dataclass
class AgentDeps:
    db: AsyncSession | None
    settings: Settings
    bot: Bot | None = None
    chat_id: int | str | None = None
    surface: Surface = "telegram"
    user_message: str = ""
    relevant_memories: list[str] = field(default_factory=list)
    previous_session_summary: str | None = None
    previous_session_ended_at: datetime | None = None
    thread_artifacts: list[dict] = field(default_factory=list)
    approval_manager: ApprovalManagerProtocol | None = None
    pending_files: list[SendFile] = field(default_factory=list)
    pending_keyboard: InlineKeyboardLayout | None = None
    pending_artifacts: list[StageArtifact] = field(default_factory=list)

    def collect_file(self, file: SendFile) -> None:
        self.pending_files.append(file)

    def set_keyboard(self, keyboard: InlineKeyboardLayout) -> None:
        self.pending_keyboard = keyboard

    def publish_artifact(self, artifact: StageArtifact) -> None:
        self.pending_artifacts.append(artifact)
