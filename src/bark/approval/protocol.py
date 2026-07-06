"""Approval manager interface for Telegram and CLI surfaces."""

from __future__ import annotations

from typing import Protocol

APPROVAL_TIMEOUT_SECONDS = 600


class ApprovalManagerProtocol(Protocol):
    async def request_approval(self, chat_id: int | str, description: str) -> bool: ...
