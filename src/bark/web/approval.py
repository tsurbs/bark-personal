"""WebApprovalManager — approval prompts over WebSocket."""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, field

from bark.approval.protocol import APPROVAL_TIMEOUT_SECONDS
from bark.web.ws import ConnectionManager, manager

logger = logging.getLogger(__name__)


@dataclass
class PendingApproval:
    approval_id: str
    description: str
    chat_id: str
    future: asyncio.Future[bool] = field(default_factory=asyncio.Future)


class WebApprovalManager:
    def __init__(self, ws_manager: ConnectionManager | None = None) -> None:
        self._ws = ws_manager or manager
        self._pending: dict[str, PendingApproval] = {}

    def get(self, approval_id: str) -> PendingApproval | None:
        return self._pending.get(approval_id)

    async def request_approval(self, chat_id: int | str, description: str) -> bool:
        chat_key = str(chat_id)
        approval_id = str(uuid.uuid4())[:8]
        future: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        pending = PendingApproval(
            approval_id=approval_id,
            description=description,
            chat_id=chat_key,
            future=future,
        )
        self._pending[approval_id] = pending

        await self._ws.emit(
            chat_key,
            "approval.request",
            id=approval_id,
            description=description,
        )

        try:
            from bark.web.push import send_web_push

            await send_web_push(
                chat_key,
                {"type": "approval", "id": approval_id, "description": description},
            )
        except Exception:
            logger.debug("Web push for approval failed", exc_info=True)

        try:
            return await asyncio.wait_for(future, timeout=APPROVAL_TIMEOUT_SECONDS)
        except TimeoutError:
            return False
        finally:
            self._pending.pop(approval_id, None)

    async def resolve(self, approval_id: str, approved: bool, chat_id: str | None = None) -> bool:
        pending = self._pending.get(approval_id)
        if pending is None or pending.future.done():
            return False
        if chat_id is not None and pending.chat_id != chat_id:
            return False
        pending.future.set_result(approved)
        return True
