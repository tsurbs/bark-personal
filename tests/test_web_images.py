from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from pydantic_ai import RunContext
from pydantic_ai.exceptions import ModelRetry

from bark.agent.deps import AgentDeps
from bark.config import Settings
from bark.tools.web_images import (
    _collect_firecrawl_image_urls,
    _collect_tavily_image_urls,
    _download_image_bytes,
    _normalize_image_url,
    fetch_image,
    firecrawl_page_images,
    search_images,
)


def test_normalize_image_url_string():
    assert _normalize_image_url("https://example.com/a.jpg") == "https://example.com/a.jpg"
    assert _normalize_image_url("ftp://example.com/a.jpg") is None


def test_normalize_image_url_dict():
    assert _normalize_image_url({"url": "https://example.com/a.jpg"}) == "https://example.com/a.jpg"
    assert _normalize_image_url({"image_url": "https://example.com/b.png"}) == (
        "https://example.com/b.png"
    )


def test_collect_tavily_image_urls():
    response = {
        "images": ["https://example.com/top.jpg", {"url": "https://example.com/meta.png"}],
        "results": [{"images": ["https://example.com/page.webp"]}],
    }
    urls = _collect_tavily_image_urls(response)
    assert urls == [
        "https://example.com/top.jpg",
        "https://example.com/meta.png",
        "https://example.com/page.webp",
    ]


def test_collect_firecrawl_image_urls():
    result = MagicMock()
    result.images = [
        MagicMock(image_url="https://example.com/one.jpg", url=None),
        {"image_url": "https://example.com/two.png"},
    ]
    assert _collect_firecrawl_image_urls(result) == [
        "https://example.com/one.jpg",
        "https://example.com/two.png",
    ]


_RealAsyncClient = httpx.AsyncClient


def _mock_http_client(transport: httpx.MockTransport):
    def factory(**_kwargs):
        return _RealAsyncClient(transport=transport)

    return factory


@pytest.mark.asyncio
async def test_download_image_bytes_success():
    png = b"\x89PNG\r\n\x1a\n" + b"x" * 32

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "image/png"}, content=png)

    transport = httpx.MockTransport(handler)
    with patch("bark.tools.web_images.httpx.AsyncClient", side_effect=_mock_http_client(transport)):
        data, mime = await _download_image_bytes("https://example.com/test.png")

    assert data == png
    assert mime == "image/png"


@pytest.mark.asyncio
async def test_fetch_image_downloads_and_queues(tmp_path: Path):
    settings = Settings(
        TELEGRAM_BOT_TOKEN="t",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="k",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
        WORKSPACE_DIR=str(tmp_path),
    )
    deps = AgentDeps(db=None, settings=settings)
    deps.collect_file = MagicMock()
    ctx = MagicMock(spec=RunContext)
    ctx.deps = deps

    png = b"\x89PNG\r\n\x1a\n" + b"x" * 32

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "image/png"}, content=png)

    transport = httpx.MockTransport(handler)
    with patch("bark.tools.web_images.httpx.AsyncClient", side_effect=_mock_http_client(transport)):
        result = await fetch_image(ctx, "https://example.com/cat.png", caption="A cat")

    assert result.path.exists()
    assert result.as_photo is True
    assert result.caption == "A cat"
    deps.collect_file.assert_called_once()


@pytest.mark.asyncio
async def test_search_images_no_keys():
    settings = Settings(
        TELEGRAM_BOT_TOKEN="t",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="k",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
        TAVILY_API_KEY=None,
        FIRECRAWL_API_KEY=None,
    )
    deps = AgentDeps(db=None, settings=settings)
    ctx = MagicMock(spec=RunContext)
    ctx.deps = deps

    with pytest.raises(ModelRetry, match="not configured"):
        await search_images(ctx, "red panda")


@pytest.mark.asyncio
async def test_search_images_uses_tavily_and_downloads(tmp_path: Path):
    settings = Settings(
        TELEGRAM_BOT_TOKEN="t",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="k",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
        TAVILY_API_KEY="tvly-test",
    )
    deps = AgentDeps(db=None, settings=settings)
    deps.collect_file = MagicMock()
    ctx = MagicMock(spec=RunContext)
    ctx.deps = deps

    mock_client = AsyncMock()
    mock_client.search = AsyncMock(
        return_value={"images": ["https://example.com/panda.jpg"], "results": []}
    )

    png = b"\x89PNG\r\n\x1a\n" + b"x" * 32

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "image/png"}, content=png)

    transport = httpx.MockTransport(handler)
    with (
        patch("bark.tools.web_images.AsyncTavilyClient", return_value=mock_client),
        patch("bark.tools.web_images.httpx.AsyncClient", side_effect=_mock_http_client(transport)),
    ):
        result = await search_images(ctx, "red panda")

    assert result.path.exists()
    mock_client.search.assert_awaited_once()
    assert mock_client.search.await_args.kwargs["include_images"] is True


@pytest.mark.asyncio
async def test_firecrawl_page_images_lists_urls():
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
    mock_result.images = ["https://example.com/a.jpg", "https://example.com/b.png"]
    mock_client = AsyncMock()
    mock_client.scrape = AsyncMock(return_value=mock_result)

    with patch("firecrawl.AsyncFirecrawl", return_value=mock_client):
        result = await firecrawl_page_images(ctx, "https://example.com/gallery")

    assert "https://example.com/a.jpg" in result
    assert "https://example.com/b.png" in result
    mock_client.scrape.assert_awaited_once_with(
        "https://example.com/gallery",
        formats=["images"],
    )
