from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.config import Settings
from bark.tools.web import web_search


@pytest.mark.asyncio
async def test_web_search_no_key():
    settings = Settings(
        TELEGRAM_BOT_TOKEN="t",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="k",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
        TAVILY_API_KEY=None,
    )
    deps = AgentDeps(db=None, settings=settings)
    ctx = MagicMock(spec=RunContext)
    ctx.deps = deps
    result = await web_search(ctx, "test query")
    assert "not configured" in result.lower()


@pytest.mark.asyncio
async def test_web_search_success():
    settings = Settings(
        TELEGRAM_BOT_TOKEN="t",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="k",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
        TAVILY_API_KEY="tvly-test",
    )
    deps = AgentDeps(db=None, settings=settings)
    ctx = MagicMock(spec=RunContext)
    ctx.deps = deps

    mock_client = AsyncMock()
    mock_client.search = AsyncMock(
        return_value={"results": [{"title": "A", "url": "http://a", "content": "body"}]}
    )

    with patch("bark.tools.web.AsyncTavilyClient", return_value=mock_client):
        result = await web_search(ctx, "hello")
    assert "A" in result
    assert "http://a" in result
