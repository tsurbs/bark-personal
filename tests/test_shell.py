from unittest.mock import MagicMock

import pytest
from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.config import Settings
from bark.tools.shell import run_bash, run_python


def _deps(tmp_path) -> AgentDeps:
    settings = Settings(
        TELEGRAM_BOT_TOKEN="t",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="k",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
        WORKSPACE_DIR=tmp_path,
    )
    return AgentDeps(db=None, settings=settings, chat_id=1, approval_manager=None)


@pytest.mark.asyncio
async def test_run_bash_executes_without_approval(tmp_path):
    ctx = MagicMock(spec=RunContext)
    ctx.deps = _deps(tmp_path)

    result = await run_bash(ctx, "echo hi")
    assert "hi" in result


@pytest.mark.asyncio
async def test_run_python_executes_without_approval(tmp_path):
    ctx = MagicMock(spec=RunContext)
    ctx.deps = _deps(tmp_path)

    result = await run_python(ctx, "print('ok')")
    assert "ok" in result
