from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.config import Settings
from bark.tools.shell import run_bash


@pytest.mark.asyncio
async def test_run_bash_denied_without_approval():
    settings = Settings(
        TELEGRAM_BOT_TOKEN="t",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="k",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
    )
    manager = MagicMock()
    manager.request_approval = AsyncMock(return_value=False)
    deps = AgentDeps(db=None, settings=settings, chat_id=1, approval_manager=manager)
    ctx = MagicMock(spec=RunContext)
    ctx.deps = deps

    result = await run_bash(ctx, "echo hi")
    assert "denied" in result.lower()
    manager.request_approval.assert_awaited_once()
