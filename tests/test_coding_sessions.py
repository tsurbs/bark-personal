"""Tests for PTY-backed coding session manager."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from bark.coding.sessions import CodingSessionManager
from bark.config import Settings


def _settings(tmp_path: Path, script: Path, **overrides) -> Settings:
    base = {
        "TELEGRAM_BOT_TOKEN": "token",
        "OWNER_TELEGRAM_ID": 1,
        "OPENROUTER_API_KEY": "key",
        "DATABASE_URL": "postgresql+asyncpg://bark:bark@localhost/bark",
        "WEB_ENABLED": True,
        "WEB_SESSION_SECRET": "secret",
        "WEB_PAIRING_CODE": "TESTCODE",
        "WORKSPACE_DIR": str(tmp_path),
        "CODING_OPENCODE_COMMAND": str(script),
        "CODING_IDLE_MINUTES": 999,
    }
    base.update(overrides)
    return Settings(**base)


def _shell_script(tmp_path: Path) -> Path:
    script = tmp_path / "fake-pty.sh"
    script.write_text("#!/bin/sh\necho hello\nexec cat\n", encoding="utf-8")
    script.chmod(0o755)
    return script


async def _wait_for_scrollback(
    manager: CodingSessionManager,
    session_id: str,
    needle: bytes,
    *,
    timeout: float = 3.0,
) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if needle in manager.scrollback(session_id):
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"scrollback never contained {needle!r}")


@pytest.fixture
def manager() -> CodingSessionManager:
    return CodingSessionManager()


@pytest.mark.asyncio
async def test_start_captures_output(tmp_path, manager):
    script = _shell_script(tmp_path)
    settings = _settings(tmp_path, script)
    project_dir = tmp_path / "projects" / "demo"
    project_dir.mkdir(parents=True)

    session = await manager.start("chat-1", project_dir, "demo", "", settings=settings)
    try:
        await _wait_for_scrollback(manager, session.id, b"hello")
        assert manager.session_for_chat("chat-1") is session
    finally:
        await manager.kill(session.id)


@pytest.mark.asyncio
async def test_write_echoes_input(tmp_path, manager):
    script = _shell_script(tmp_path)
    settings = _settings(tmp_path, script)
    project_dir = tmp_path / "projects" / "demo"
    project_dir.mkdir(parents=True)

    session = await manager.start("chat-1", project_dir, "demo", "", settings=settings)
    try:
        await _wait_for_scrollback(manager, session.id, b"hello")
        await manager.write(session.id, b"world\n")
        await _wait_for_scrollback(manager, session.id, b"world")
    finally:
        await manager.kill(session.id)


@pytest.mark.asyncio
async def test_scrollback_returns_bytes(tmp_path, manager):
    script = _shell_script(tmp_path)
    settings = _settings(tmp_path, script)
    project_dir = tmp_path / "projects" / "demo"
    project_dir.mkdir(parents=True)

    session = await manager.start("chat-1", project_dir, "demo", "", settings=settings)
    try:
        await _wait_for_scrollback(manager, session.id, b"hello")
        data = manager.scrollback(session.id)
        assert isinstance(data, bytes)
        assert b"hello" in data
    finally:
        await manager.kill(session.id)


@pytest.mark.asyncio
async def test_resize_updates_dimensions(tmp_path, manager):
    script = _shell_script(tmp_path)
    settings = _settings(tmp_path, script)
    project_dir = tmp_path / "projects" / "demo"
    project_dir.mkdir(parents=True)

    session = await manager.start("chat-1", project_dir, "demo", "", settings=settings)
    try:
        await manager.resize(session.id, 120, 40)
        live = manager.get(session.id)
        assert live is not None
        assert live.cols == 120
        assert live.rows == 40
    finally:
        await manager.kill(session.id)


@pytest.mark.asyncio
async def test_kill_terminates_session(tmp_path, manager):
    script = _shell_script(tmp_path)
    settings = _settings(tmp_path, script)
    project_dir = tmp_path / "projects" / "demo"
    project_dir.mkdir(parents=True)

    session = await manager.start("chat-1", project_dir, "demo", "", settings=settings)
    await _wait_for_scrollback(manager, session.id, b"hello")
    await manager.kill(session.id)
    assert manager.get(session.id) is None
    assert manager.session_for_chat("chat-1") is None


@pytest.mark.asyncio
async def test_replace_on_start_kills_previous(tmp_path, manager):
    script = _shell_script(tmp_path)
    settings = _settings(tmp_path, script)
    project_dir = tmp_path / "projects" / "demo"
    project_dir.mkdir(parents=True)

    first = await manager.start("chat-1", project_dir, "demo", "", settings=settings)
    first_id = first.id
    second = await manager.start("chat-1", project_dir, "demo", "", settings=settings)
    try:
        assert manager.get(first_id) is None
        assert manager.session_for_chat("chat-1") is second
    finally:
        await manager.kill(second.id)


@pytest.mark.asyncio
async def test_on_started_callback(tmp_path, manager):
    script = _shell_script(tmp_path)
    settings = _settings(tmp_path, script)
    project_dir = tmp_path / "projects" / "demo"
    project_dir.mkdir(parents=True)
    started: list[tuple[str, str, str, str]] = []

    async def on_started(chat_id: str, session_id: str, project: str, path: str) -> None:
        started.append((chat_id, session_id, project, path))

    manager.set_callbacks(on_started=on_started)
    session = await manager.start("chat-1", project_dir, "demo", "", settings=settings)
    try:
        assert started == [("chat-1", session.id, "demo", "projects/demo")]
    finally:
        await manager.kill(session.id)


@pytest.mark.asyncio
async def test_send_text_returns_new_output(tmp_path, manager):
    script = _shell_script(tmp_path)
    settings = _settings(tmp_path, script)
    project_dir = tmp_path / "projects" / "demo"
    project_dir.mkdir(parents=True)

    session = await manager.start("chat-1", project_dir, "demo", "", settings=settings)
    try:
        await _wait_for_scrollback(manager, session.id, b"hello")
        offset_before = len(manager.scrollback(session.id))
        new_output = await manager.send_text(
            session.id,
            "ping",
            submit=True,
            wait_seconds=2.0,
            settings=settings,
        )
        assert b"ping" in new_output or len(manager.scrollback(session.id)) > offset_before
    finally:
        await manager.kill(session.id)
