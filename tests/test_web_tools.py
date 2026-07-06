from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.config import Settings
from bark.tools.web import _format_firecrawl_search_results, firecrawl_fetch, web_search


def test_format_firecrawl_search_results():
    result = MagicMock()
    result.web = [
        MagicMock(title="A", url="http://a", description="body", snippet=None, markdown=None),
    ]
    result.news = [
        MagicMock(title="B", url="http://b", description=None, snippet="news body", markdown=None),
    ]
    lines = _format_firecrawl_search_results(result)
    assert len(lines) == 2
    assert "A" in lines[0]
    assert "http://a" in lines[0]
    assert "B" in lines[1]
    assert "news body" in lines[1]


@pytest.mark.asyncio
async def test_web_search_no_key():
    settings = Settings(
        TELEGRAM_BOT_TOKEN="t",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="k",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
        FIRECRAWL_API_KEY=None,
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
        FIRECRAWL_API_KEY="fc-test",
    )
    deps = AgentDeps(db=None, settings=settings)
    ctx = MagicMock(spec=RunContext)
    ctx.deps = deps

    mock_result = MagicMock()
    mock_result.web = [
        MagicMock(title="A", url="http://a", description="body", snippet=None, markdown=None),
    ]
    mock_result.news = []
    mock_client = AsyncMock()
    mock_client.search = AsyncMock(return_value=mock_result)

    with patch("firecrawl.AsyncFirecrawl", return_value=mock_client):
        result = await web_search(ctx, "hello")
    assert "A" in result
    assert "http://a" in result
    mock_client.search.assert_awaited_once_with("hello")


@pytest.mark.asyncio
async def test_firecrawl_fetch_include_images():
    settings = Settings(
        TELEGRAM_BOT_TOKEN="t",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="k",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
        FIRECRAWL_API_KEY="fc-test",
    )
    deps = AgentDeps(db=None, settings=settings)
    ctx = MagicMock(spec=RunContext)
    ctx.deps = deps

    mock_result = MagicMock()
    mock_result.markdown = "Page text"
    mock_result.images = ["https://example.com/a.jpg"]
    mock_client = AsyncMock()
    mock_client.scrape = AsyncMock(return_value=mock_result)

    with patch("firecrawl.AsyncFirecrawl", return_value=mock_client):
        result = await firecrawl_fetch(ctx, "https://example.com/gallery", include_images=True)

    assert "Page text" in result
    assert "https://example.com/a.jpg" in result
    mock_client.scrape.assert_awaited_once_with(
        "https://example.com/gallery",
        formats=["markdown", "images"],
    )
