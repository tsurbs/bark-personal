import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from bark.telegram.approval import ApprovalManager


@pytest.mark.asyncio
async def test_approval_resolve():
    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=MagicMock(message_id=1))
    bot.edit_message_text = AsyncMock()

    manager = ApprovalManager(bot)

    async def request():
        return await manager.request_approval(123, "Delete everything?")

    task = asyncio.create_task(request())
    await asyncio.sleep(0.05)
    pending = next(iter(manager._pending.values()))
    await manager.resolve(pending.approval_id, approved=True)
    assert await task is True
