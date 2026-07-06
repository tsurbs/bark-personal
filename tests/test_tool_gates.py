"""Tests for surface-specific tool gates."""

from __future__ import annotations

from unittest.mock import MagicMock

from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.config import Settings
from bark.tools import gates


def _settings() -> Settings:
    return Settings(
        TELEGRAM_BOT_TOKEN="token",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="key",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
    )


def _ctx(surface: str) -> tuple[MagicMock, MagicMock]:
    ctx = MagicMock(spec=RunContext)
    ctx.deps = AgentDeps(db=None, settings=_settings(), surface=surface)  # type: ignore[arg-type]
    tool_def = MagicMock()
    return ctx, tool_def


def test_surface_gates():
    ctx, tool_def = _ctx("web")
    assert gates.when_telegram(ctx, tool_def) is None
    assert gates.when_web(ctx, tool_def) is tool_def
    ctx, tool_def = _ctx("telegram")
    assert gates.when_web(ctx, tool_def) is None
    assert gates.when_telegram(ctx, tool_def) is tool_def
