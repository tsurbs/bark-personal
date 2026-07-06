"""Tests for UI tools (attach_buttons)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.config import Settings
from bark.tools.types import InlineButton
from bark.tools.ui import attach_buttons


def _settings(**overrides) -> Settings:
    base = {
        "TELEGRAM_BOT_TOKEN": "token",
        "OWNER_TELEGRAM_ID": 1,
        "OPENROUTER_API_KEY": "key",
        "DATABASE_URL": "postgresql+asyncpg://bark:bark@localhost/bark",
    }
    base.update(overrides)
    return Settings(**base)


def _ctx(tmp_path, **settings_overrides) -> RunContext[AgentDeps]:
    settings = _settings(**settings_overrides)
    settings = settings.model_copy(update={"WORKSPACE_DIR": str(tmp_path)})
    deps = AgentDeps(db=None, settings=settings, surface="telegram")
    return RunContext(deps=deps, model=MagicMock(), usage=MagicMock())


@pytest.mark.asyncio
async def test_attach_buttons_sets_keyboard(tmp_path):
    ctx = _ctx(tmp_path)
    result = await attach_buttons(
        ctx,
        rows=[[InlineButton(text="Yes", data="yes"), InlineButton(text="No", data="no")]],
    )
    assert "Attached 2 button(s)" in result
    assert ctx.deps.pending_keyboard is not None
    assert len(ctx.deps.pending_keyboard.rows) == 1
