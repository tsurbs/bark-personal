"""Tests for opencode binary resolution."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from bark.coding.opencode import resolve_opencode_command
from bark.config import Settings


def _settings(tmp_path: Path, **overrides) -> Settings:
    base = {
        "TELEGRAM_BOT_TOKEN": "token",
        "OWNER_TELEGRAM_ID": 1,
        "OPENROUTER_API_KEY": "key",
        "DATABASE_URL": "postgresql+asyncpg://bark:bark@localhost/bark",
        "WEB_ENABLED": True,
        "WEB_SESSION_SECRET": "secret",
        "WEB_PAIRING_CODE": "TESTCODE",
        "WORKSPACE_DIR": str(tmp_path),
    }
    base.update(overrides)
    return Settings(**base)


def test_resolve_opencode_command_uses_explicit_path(tmp_path):
    script = tmp_path / "fake-opencode"
    script.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    os.chmod(script, 0o755)
    settings = _settings(tmp_path, CODING_OPENCODE_COMMAND=str(script))
    assert resolve_opencode_command(settings) == str(script.resolve())


def test_resolve_opencode_command_falls_back_to_home_install(tmp_path, monkeypatch):
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    binary = fake_home / ".opencode" / "bin" / "opencode"
    binary.parent.mkdir(parents=True)
    binary.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    os.chmod(binary, 0o755)
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setattr("bark.coding.opencode.shutil.which", lambda _name: None)
    settings = _settings(tmp_path, CODING_OPENCODE_COMMAND="opencode")
    assert resolve_opencode_command(settings) == str(binary.resolve())


def test_resolve_opencode_command_missing_raises(tmp_path, monkeypatch):
    fake_home = tmp_path / "empty-home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setattr("bark.coding.opencode.shutil.which", lambda _name: None)
    settings = _settings(tmp_path, CODING_OPENCODE_COMMAND="opencode")
    with pytest.raises(RuntimeError, match="opencode not found"):
        resolve_opencode_command(settings)
