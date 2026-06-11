import base64
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from pydantic_ai import RunContext
from pydantic_ai.exceptions import ModelRetry

from bark.agent.deps import AgentDeps
from bark.config import Settings
from bark.tools.images import (
    _build_image_config,
    _build_user_content,
    _extract_output_image_data_url,
    _image_source_to_url,
    generate_image,
)


def test_build_user_content_text_only():
    assert _build_user_content("draw a cat", None) == "draw a cat"


def test_build_user_content_with_local_image(tmp_path: Path):
    image = tmp_path / "ref.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n")
    content = _build_user_content("edit this", [str(image)])
    assert isinstance(content, list)
    assert content[0]["type"] == "image_url"
    assert content[0]["image_url"]["url"].startswith("data:image/png;base64,")
    assert content[1] == {"type": "text", "text": "edit this"}


def test_image_source_to_url_accepts_http():
    url = "https://example.com/photo.jpg"
    assert _image_source_to_url(url) == url


def test_image_source_to_url_missing_file():
    with pytest.raises(FileNotFoundError, match="Input image not found"):
        _image_source_to_url("/tmp/does-not-exist.png")


def test_build_image_config():
    assert _build_image_config(None, None) is None
    assert _build_image_config("16:9", None) == {"aspect_ratio": "16:9"}
    assert _build_image_config("1:1", "2K") == {"aspect_ratio": "1:1", "image_size": "2K"}


def test_extract_output_image_data_url_from_images_field():
    message = {
        "images": [{"image_url": {"url": "data:image/png;base64,abc"}}],
        "content": "",
    }
    assert _extract_output_image_data_url(message) == "data:image/png;base64,abc"


def test_extract_output_image_data_url_from_content():
    message = {
        "images": [],
        "content": "Here you go: data:image/png;base64,abc",
    }
    assert _extract_output_image_data_url(message) == "data:image/png;base64,abc"


@pytest.mark.asyncio
async def test_generate_image_text_only(tmp_path: Path):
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

    png_bytes = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    )
    data_url = f"data:image/png;base64,{base64.b64encode(png_bytes).decode()}"

    mock_response = MagicMock()
    mock_response.is_error = False
    mock_response.json.return_value = {
        "choices": [{"message": {"images": [{"image_url": {"url": data_url}}], "content": ""}}]
    }

    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_response)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)

    with patch("bark.tools.images.httpx.AsyncClient", return_value=mock_client):
        result = await generate_image(ctx, "a red square")

    assert result.path.exists()
    assert result.as_photo is True
    deps.collect_file.assert_called_once()

    payload = mock_client.post.call_args.kwargs["json"]
    assert payload["model"] == settings.image_model
    assert payload["modalities"] == ["text", "image"]
    assert payload["messages"][0]["content"] == "a red square"
    assert "image_config" not in payload


@pytest.mark.asyncio
async def test_generate_image_with_input_and_config(tmp_path: Path):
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

    input_image = tmp_path / "input.jpg"
    input_image.write_bytes(b"\xff\xd8\xff")

    png_bytes = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    )
    data_url = f"data:image/png;base64,{base64.b64encode(png_bytes).decode()}"

    mock_response = MagicMock()
    mock_response.is_error = False
    mock_response.json.return_value = {
        "choices": [{"message": {"images": [{"image_url": {"url": data_url}}], "content": ""}}]
    }

    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_response)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)

    with patch("bark.tools.images.httpx.AsyncClient", return_value=mock_client):
        await generate_image(
            ctx,
            "make it watercolor",
            input_images=[str(input_image), "https://example.com/style.png"],
            aspect_ratio="16:9",
            image_size="2K",
        )

    payload = mock_client.post.call_args.kwargs["json"]
    content = payload["messages"][0]["content"]
    assert isinstance(content, list)
    assert len(content) == 3
    assert content[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert content[1]["image_url"]["url"] == "https://example.com/style.png"
    assert content[2]["text"] == "make it watercolor"
    assert payload["image_config"] == {"aspect_ratio": "16:9", "image_size": "2K"}


@pytest.mark.asyncio
async def test_generate_image_api_error_raises_model_retry():
    settings = Settings(
        TELEGRAM_BOT_TOKEN="t",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="k",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
    )
    deps = AgentDeps(db=None, settings=settings)
    ctx = MagicMock(spec=RunContext)
    ctx.deps = deps

    mock_response = MagicMock()
    mock_response.is_error = True
    mock_response.status_code = 400
    mock_response.json.return_value = {"error": {"message": "Invalid image_config"}}

    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_response)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)

    with (
        patch("bark.tools.images.httpx.AsyncClient", return_value=mock_client),
        pytest.raises(ModelRetry, match="Invalid image_config"),
    ):
        await generate_image(ctx, "a red square", aspect_ratio="99:99")


@pytest.mark.asyncio
async def test_generate_image_missing_input_raises_model_retry():
    settings = Settings(
        TELEGRAM_BOT_TOKEN="t",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="k",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
    )
    deps = AgentDeps(db=None, settings=settings)
    ctx = MagicMock(spec=RunContext)
    ctx.deps = deps

    with pytest.raises(ModelRetry, match="Input image not found"):
        await generate_image(ctx, "edit this", input_images=["/tmp/missing.png"])


@pytest.mark.asyncio
async def test_generate_image_no_output_raises_model_retry():
    settings = Settings(
        TELEGRAM_BOT_TOKEN="t",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="k",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
    )
    deps = AgentDeps(db=None, settings=settings)
    ctx = MagicMock(spec=RunContext)
    ctx.deps = deps

    mock_response = MagicMock()
    mock_response.is_error = False
    mock_response.json.return_value = {
        "choices": [{"message": {"images": [], "content": "I cannot generate that."}}]
    }

    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_response)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)

    with (
        patch("bark.tools.images.httpx.AsyncClient", return_value=mock_client),
        pytest.raises(ModelRetry, match="did not return an image"),
    ):
        await generate_image(ctx, "a red square")


def test_format_api_error_from_json():
    from bark.tools.images import _format_api_error

    resp = httpx.Response(
        400,
        json={"error": {"message": "bad request"}},
        request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
    )
    assert _format_api_error(resp) == "bad request"
