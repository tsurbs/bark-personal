from unittest.mock import MagicMock

import pytest
from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.config import Settings
from bark.tools import browser as browser_tools
from bark.tools.browser import (
    browser_click,
    browser_navigate,
    browser_screenshot,
    browser_snapshot,
    browser_type,
    close_browser,
    has_browser_session,
    open_browser,
)

_NO_SESSION = "no active browser session"


def _settings(**overrides) -> Settings:
    defaults = {
        "TELEGRAM_BOT_TOKEN": "t",
        "OWNER_TELEGRAM_ID": 1,
        "OPENROUTER_API_KEY": "k",
        "DATABASE_URL": "postgresql+asyncpg://bark:bark@localhost/bark",
        "BROWSER_CDP_URL": None,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _ctx(settings: Settings, chat_id: int | None = 42) -> MagicMock:
    deps = AgentDeps(db=None, settings=settings, chat_id=chat_id)
    ctx = MagicMock(spec=RunContext)
    ctx.deps = deps
    return ctx


@pytest.fixture(autouse=True)
def clear_browser_sessions():
    browser_tools._sessions.clear()
    yield
    browser_tools._sessions.clear()


def test_has_browser_session_false_initially():
    assert has_browser_session(42) is False
    assert has_browser_session(None) is False


@pytest.mark.asyncio
async def test_browser_tools_require_session():
    settings = _settings(BROWSER_CDP_URL="ws://localhost:3000")
    ctx = _ctx(settings)

    assert _NO_SESSION in await browser_navigate(ctx, "https://example.com")
    assert _NO_SESSION in await browser_snapshot(ctx)
    assert _NO_SESSION in await browser_click(ctx, "button", "submit")
    assert _NO_SESSION in await browser_type(ctx, "input", "hello")
    assert _NO_SESSION in await browser_screenshot(ctx)
    assert _NO_SESSION in await close_browser(ctx)


@pytest.mark.asyncio
async def test_open_browser_unconfigured():
    settings = _settings(BROWSER_CDP_URL=None)
    ctx = _ctx(settings)
    result = await open_browser(ctx)
    assert "not configured" in result.lower()
    assert has_browser_session(ctx.deps.chat_id) is False
