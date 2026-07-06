"""Tests for agent tool registration."""

from __future__ import annotations

from bark.agent.core import create_agent
from bark.config import Settings


def _settings(**overrides) -> Settings:
    base = {
        "TELEGRAM_BOT_TOKEN": "token",
        "OWNER_TELEGRAM_ID": 1,
        "OPENROUTER_API_KEY": "key",
        "DATABASE_URL": "postgresql+asyncpg://bark:bark@localhost/bark",
    }
    base.update(overrides)
    return Settings(**base)


def _tool_names(agent) -> set[str]:
    return set(agent._function_toolset.tools.keys())


def test_trimmed_tools_not_registered():
    agent = create_agent(_settings())
    names = _tool_names(agent)
    assert "get_current_time" not in names
    assert "firecrawl_page_images" not in names
    assert "create_google_doc_with_content" not in names
    assert "send_gmail" not in names
    assert "append_google_doc" not in names


def test_agent_registers_artifact_tools():
    agent = create_agent(_settings())
    names = _tool_names(agent)
    assert "create_artifact" in names
    assert "update_artifact" in names
    assert "read_artifact" in names
    assert "present_content" not in names


def test_consolidated_google_tools_registered():
    agent = create_agent(_settings())
    names = _tool_names(agent)
    assert "gmail_compose" in names
    assert "gmail_manage" in names
    assert "google_calendar" in names
    assert "google_drive" in names
    assert "edit_google_doc" in names
    assert "google_sheet" in names
    assert "read_gmail_messages" in names
