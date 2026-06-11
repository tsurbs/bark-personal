from pathlib import Path

import bark.mcp as mcp_module
from bark.config import Settings
from bark.mcp import load_mcp_toolsets_from_settings


def _reset_mcp() -> None:
    mcp_module._mcp_toolsets = None


def test_empty_mcp_config_path_is_none(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token")
    monkeypatch.setenv("OWNER_TELEGRAM_ID", "1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "key")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://bark:bark@localhost/bark")
    monkeypatch.setenv("MCP_CONFIG_PATH", "")
    settings = Settings()
    assert settings.mcp_config_path is None


def test_missing_mcp_file_loads_silently(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token")
    monkeypatch.setenv("OWNER_TELEGRAM_ID", "1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "key")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://bark:bark@localhost/bark")
    monkeypatch.setenv("MCP_CONFIG_PATH", "does-not-exist-mcp.json")
    _reset_mcp()
    settings = Settings()
    assert load_mcp_toolsets_from_settings(settings) == []
    assert load_mcp_toolsets_from_settings(settings) == []


def test_empty_mcp_example_json(monkeypatch, tmp_path: Path):
    config = tmp_path / "mcp.json"
    config.write_text('{"mcpServers": {}}', encoding="utf-8")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token")
    monkeypatch.setenv("OWNER_TELEGRAM_ID", "1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "key")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://bark:bark@localhost/bark")
    monkeypatch.setenv("MCP_CONFIG_PATH", str(config))
    _reset_mcp()
    settings = Settings()
    assert load_mcp_toolsets_from_settings(settings) == []
