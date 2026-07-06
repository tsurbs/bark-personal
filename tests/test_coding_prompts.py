"""Tests for coding-mode prompt guidance."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from bark.agent.deps import AgentDeps
from bark.agent.prompts import dynamic_instructions
from bark.config import Settings


def _settings(tmp_path) -> Settings:
    return Settings(
        TELEGRAM_BOT_TOKEN="token",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="key",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
        WEB_ENABLED=True,
        WEB_SESSION_SECRET="secret",
        WEB_PAIRING_CODE="TESTCODE",
        WORKSPACE_DIR=str(tmp_path),
    )


@pytest.mark.asyncio
async def test_web_prompt_includes_coding_failure_guidance(tmp_path):
    deps = AgentDeps(db=None, settings=_settings(tmp_path), surface="web", chat_id="chat-1")
    ctx = MagicMock()
    ctx.deps = deps

    text = await dynamic_instructions(ctx)

    assert "Coding mode (web)" in text
    assert "start_coding_session fails" in text
    assert "Never use run_bash" in text
    assert "read_coding_terminal" in text
    assert "send_coding_terminal" in text


@pytest.mark.asyncio
async def test_web_prompt_includes_live_terminal_context(tmp_path, monkeypatch):
    from unittest.mock import MagicMock as MM

    from bark.coding.sessions import CodingSession, coding_manager

    deps = AgentDeps(db=None, settings=_settings(tmp_path), surface="web", chat_id="chat-1")
    ctx = MM()
    ctx.deps = deps

    fake_session = CodingSession(
        id="sess-live",
        chat_id="chat-1",
        project="demo",
        project_dir=tmp_path / "projects" / "demo",
        master_fd=-1,
        process=MM(poll=MM(return_value=None)),
    )
    fake_session.scrollback.extend(b"opencode ready\n")

    monkeypatch.setattr(
        coding_manager,
        "session_for_chat",
        lambda chat_id: fake_session if chat_id == "chat-1" else None,
    )
    monkeypatch.setattr(
        coding_manager,
        "scrollback",
        lambda session_id: bytes(fake_session.scrollback),
    )

    text = await dynamic_instructions(ctx)

    assert "Active coding terminal" in text
    assert "opencode ready" in text
