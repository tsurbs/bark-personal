"""Tests for structured tool error handling."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest

from bark.agent.core import create_agent
from bark.config import Settings
from bark.tools.errors import (
    ErrorCategory,
    ToolError,
    ToolErrorCapability,
    classify_exception,
    format_tool_error_for_agent,
    safe_error_message,
    tool_error,
)
from bark.tools.files import send_file, upload_to_s3
from bark.tools.web import web_search


def test_format_tool_error_for_agent_with_hint():
    err = ToolError(
        ErrorCategory.USER_FIXABLE,
        "File not found: poster.png.",
        "Use exact path from list_files.",
    )
    assert format_tool_error_for_agent(err) == (
        "ERROR [user_fixable]: File not found: poster.png. Use exact path from list_files."
    )


def test_tool_error_shortcut():
    assert tool_error(ErrorCategory.BACKEND, "S3 is not configured.") == (
        "ERROR [backend]: S3 is not configured."
    )


def test_classify_timeout_as_retryable():
    err = classify_exception(TimeoutError(), tool_name="run_bash")
    assert err.category == ErrorCategory.RETRYABLE
    assert "run_bash" in err.message


def test_classify_file_not_found_as_user_fixable():
    err = classify_exception(FileNotFoundError("missing.png"))
    assert err.category == ErrorCategory.USER_FIXABLE


def test_classify_httpx_timeout_as_retryable():
    request = httpx.Request("GET", "https://example.com")
    err = classify_exception(httpx.ReadTimeout("slow", request=request))
    assert err.category == ErrorCategory.RETRYABLE


def test_classify_auth_error_as_backend():
    err = classify_exception(RuntimeError("invalid_grant: token expired"))
    assert err.category == ErrorCategory.BACKEND


def test_safe_error_message_redacts_secrets():
    msg = safe_error_message(ValueError("api_key=supersecret12345 failed"))
    assert "supersecret" not in msg
    assert "<redacted>" in msg


@pytest.mark.asyncio
async def test_send_file_not_found_raises_tool_error(tmp_path: Path):
    settings = Settings(
        TELEGRAM_BOT_TOKEN="token",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="key",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
        WORKSPACE_DIR=str(tmp_path),
    )
    settings.files_dir.mkdir(parents=True)
    (settings.files_dir / "other_poster_abc123.png").write_bytes(b"png")

    ctx = MagicMock()
    ctx.deps.settings = settings
    ctx.deps.collect_file = MagicMock()

    with pytest.raises(ToolError) as exc_info:
        await send_file(ctx, "sf_trip_poster.png")

    err = exc_info.value
    assert err.category == ErrorCategory.USER_FIXABLE
    formatted = format_tool_error_for_agent(err)
    assert "ERROR [user_fixable]" in formatted
    assert "sf_trip_poster.png" in formatted
    assert "other_poster_abc123.png" in formatted


@pytest.mark.asyncio
async def test_upload_to_s3_not_configured_is_backend(tmp_path: Path):
    settings = Settings(
        TELEGRAM_BOT_TOKEN="token",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="key",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
        WORKSPACE_DIR=str(tmp_path),
    )
    ctx = MagicMock()
    ctx.deps.settings = settings

    result = await upload_to_s3(ctx, "missing.png")
    assert result.startswith("ERROR [backend]:")
    assert "S3 is not configured" in result


@pytest.mark.asyncio
async def test_web_search_missing_api_key_is_backend():
    settings = Settings(
        TELEGRAM_BOT_TOKEN="token",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="key",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
        FIRECRAWL_API_KEY="",
    )
    ctx = MagicMock()
    ctx.deps.settings = settings

    result = await web_search(ctx, "test query")
    assert result.startswith("ERROR [backend]:")
    assert "FIRECRAWL_API_KEY" in result


def test_run_bash_timeout_message_format():
    result = tool_error(
        ErrorCategory.RETRYABLE,
        "Command timed out after 60 seconds.",
        "Retry with a simpler command or longer-running approach.",
    )
    assert result.startswith("ERROR [retryable]:")
    assert "timed out" in result


@pytest.mark.asyncio
async def test_tool_error_capability_converts_exception():
    cap = ToolErrorCapability()
    call = MagicMock()
    call.tool_name = "send_file"
    result = await cap.on_tool_execute_error(
        MagicMock(),
        call=call,
        tool_def=MagicMock(),
        args={},
        error=ToolError(
            ErrorCategory.USER_FIXABLE,
            "File not found: x.png.",
            "Use list_files.",
        ),
    )
    assert result == "ERROR [user_fixable]: File not found: x.png. Use list_files."


def test_agent_registers_tool_error_capability():
    agent = create_agent(
        Settings(
            TELEGRAM_BOT_TOKEN="token",
            OWNER_TELEGRAM_ID=1,
            OPENROUTER_API_KEY="key",
            DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
        )
    )
    caps = agent.root_capability.capabilities
    assert any(isinstance(cap, ToolErrorCapability) for cap in caps)
