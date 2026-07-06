"""Tests for artifact REST routes and WebSocket transport."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from test_artifact_store import _InMemorySession

from bark.agent.deps import StageArtifact
from bark.artifacts.store import create_artifact, get_artifact, list_versions
from bark.db.models import Chat, Message
from bark.web.app import (
    _emit_stage_artifact,
    _handle_artifact_delete,
    _handle_artifact_edit,
    _handle_artifact_pin,
    _handle_artifact_rename,
    _persist_terminal_artifact_on_exit,
)
from bark.web.routes.artifacts import (
    get_artifact_route,
    get_artifact_version_route,
    list_thread_artifacts_route,
    restart_terminal_artifact_route,
)
from bark.web.ws import serialize_event


@pytest.fixture
def mem_db() -> _InMemorySession:
    return _InMemorySession()


@pytest.fixture
def chat() -> Chat:
    return Chat(id="chat-1", surface="web", owner_id="owner", thread_id="thread-1")


@pytest.mark.asyncio
async def test_list_thread_artifacts_route(monkeypatch, mem_db: _InMemorySession, chat: Chat):
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="markdown",
        title="Notes",
        body="# Hi",
        author="agent",
    )
    monkeypatch.setattr(
        "bark.web.routes.artifacts.get_or_create_chat",
        AsyncMock(return_value=chat),
    )

    response = await list_thread_artifacts_route(
        "thread-1",
        db=mem_db,  # type: ignore[arg-type]
        session=MagicMock(chat_id="chat-1"),
    )

    assert len(response.items) == 1
    assert response.items[0]["id"] == artifact.id
    assert response.items[0]["title"] == "Notes"


@pytest.mark.asyncio
async def test_get_artifact_route_returns_versions(mem_db: _InMemorySession):
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="text",
        title="Doc",
        body="v1",
        author="agent",
    )

    response = await get_artifact_route(
        artifact.id,
        db=mem_db,  # type: ignore[arg-type]
        session=MagicMock(chat_id="chat-1"),
    )

    assert response.artifact["id"] == artifact.id
    assert len(response.versions) == 1
    assert response.versions[0].version == 1
    assert response.versions[0].author == "agent"


@pytest.mark.asyncio
async def test_get_artifact_route_404_when_missing(mem_db: _InMemorySession):
    with pytest.raises(HTTPException) as exc:
        await get_artifact_route(
            "missing",
            db=mem_db,  # type: ignore[arg-type]
            session=MagicMock(chat_id="chat-1"),
        )
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_get_artifact_route_404_wrong_chat(mem_db: _InMemorySession):
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="text",
        title="Doc",
        author="agent",
    )

    with pytest.raises(HTTPException) as exc:
        await get_artifact_route(
            artifact.id,
            db=mem_db,  # type: ignore[arg-type]
            session=MagicMock(chat_id="chat-other"),
        )
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_get_artifact_version_route(mem_db: _InMemorySession):
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="text",
        title="Doc",
        body="hello",
        author="agent",
    )

    response = await get_artifact_version_route(
        artifact.id,
        1,
        db=mem_db,  # type: ignore[arg-type]
        session=MagicMock(chat_id="chat-1"),
    )

    assert response.version == 1
    assert response.body == "hello"
    assert response.author == "agent"


@pytest.mark.asyncio
async def test_restart_terminal_artifact_route(tmp_path, monkeypatch, mem_db: _InMemorySession):
    from unittest.mock import AsyncMock

    from bark.coding.sessions import CodingSession, CodingSessionManager
    from bark.config import Settings
    from bark.web.routes.artifacts import RestartTerminalBody

    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="terminal",
        title="opencode · demo",
        body="ended",
        status="ended",
        session_id="old-sess",
        meta={"project": "demo"},
        author="agent",
    )
    fake_session = CodingSession(
        id="sess-new",
        chat_id="chat-1",
        project="demo",
        project_dir=tmp_path / "projects" / "demo",
        master_fd=-1,
        process=MagicMock(poll=MagicMock(return_value=None)),
    )
    mock_mgr = MagicMock(spec=CodingSessionManager)
    mock_mgr.start = AsyncMock(return_value=fake_session)
    mock_mgr.get.return_value = None
    monkeypatch.setattr(
        "bark.coding.restart.spawn_coding_session",
        AsyncMock(return_value=fake_session),
    )
    emit_mock = AsyncMock()
    monkeypatch.setattr("bark.web.ws.manager.emit", emit_mock)
    settings = Settings(
        TELEGRAM_BOT_TOKEN="token",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="key",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
        WEB_SESSION_SECRET="secret",
        WORKSPACE_DIR=str(tmp_path),
        CODING_OPENCODE_COMMAND=str(tmp_path / "noop"),
    )

    response = await restart_terminal_artifact_route(
        artifact.id,
        body=RestartTerminalBody(),
        db=mem_db,  # type: ignore[arg-type]
        session=MagicMock(chat_id="chat-1"),
        settings=settings,
    )

    assert response.artifact["status"] == "live"
    assert response.artifact["session_id"] == "sess-new"
    assert response.artifact["body"] == ""
    emit_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_artifact_version_route_404(mem_db: _InMemorySession):
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="text",
        title="Doc",
        author="agent",
    )

    with pytest.raises(HTTPException) as exc:
        await get_artifact_version_route(
            artifact.id,
            99,
            db=mem_db,  # type: ignore[arg-type]
            session=MagicMock(chat_id="chat-1"),
        )
    assert exc.value.status_code == 404


def _fake_session_factory(mem_db: _InMemorySession):
    class FakeSession:
        async def __aenter__(self):
            return mem_db

        async def __aexit__(self, *_args):
            return None

    return FakeSession


@pytest.mark.asyncio
async def test_handle_artifact_edit_broadcasts_user_update(
    monkeypatch, mem_db: _InMemorySession
):
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="markdown",
        title="Notes",
        body="old",
        author="agent",
    )
    emit_mock = AsyncMock()
    monkeypatch.setattr("bark.web.app.manager.emit", emit_mock)
    monkeypatch.setattr(
        "bark.db.session.AsyncSessionLocal",
        _fake_session_factory(mem_db),
    )

    await _handle_artifact_edit(
        "chat-1",
        {"type": "artifact.edit", "artifact_id": artifact.id, "body": "new body"},
    )

    emit_mock.assert_awaited_once()
    args, kwargs = emit_mock.await_args
    assert args == ("chat-1", "artifact.updated")
    assert kwargs["author"] == "user"
    assert kwargs["message_id"] is None
    assert kwargs["turn_id"] is None
    assert kwargs["thread_id"] == "thread-1"
    assert kwargs["artifact"]["body"] == "new body"
    assert kwargs["artifact"]["version"] == 2

    versions = await list_versions(mem_db, artifact.id)  # type: ignore[arg-type]
    assert versions[-1].author == "user"


@pytest.mark.asyncio
async def test_handle_artifact_edit_ignores_foreign_chat(
    monkeypatch, mem_db: _InMemorySession
):
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="text",
        title="Doc",
        author="agent",
    )
    emit_mock = AsyncMock()
    monkeypatch.setattr("bark.web.app.manager.emit", emit_mock)
    monkeypatch.setattr(
        "bark.db.session.AsyncSessionLocal",
        _fake_session_factory(mem_db),
    )

    await _handle_artifact_edit(
        "chat-other",
        {"type": "artifact.edit", "artifact_id": artifact.id, "body": "nope"},
    )

    emit_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_handle_artifact_rename_broadcasts(monkeypatch, mem_db: _InMemorySession):
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="text",
        title="Old",
        author="agent",
    )
    emit_mock = AsyncMock()
    monkeypatch.setattr("bark.web.app.manager.emit", emit_mock)
    monkeypatch.setattr(
        "bark.db.session.AsyncSessionLocal",
        _fake_session_factory(mem_db),
    )

    await _handle_artifact_rename(
        "chat-1",
        {"type": "artifact.rename", "artifact_id": artifact.id, "title": "New title"},
    )

    emit_mock.assert_awaited_once()
    assert emit_mock.await_args.kwargs["artifact"]["title"] == "New title"


@pytest.mark.asyncio
async def test_handle_artifact_pin_broadcasts(monkeypatch, mem_db: _InMemorySession):
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="text",
        title="Doc",
        author="agent",
    )
    emit_mock = AsyncMock()
    monkeypatch.setattr("bark.web.app.manager.emit", emit_mock)
    monkeypatch.setattr(
        "bark.db.session.AsyncSessionLocal",
        _fake_session_factory(mem_db),
    )

    await _handle_artifact_pin(
        "chat-1",
        {"type": "artifact.pin", "artifact_id": artifact.id, "pinned": True},
    )

    emit_mock.assert_awaited_once()
    assert emit_mock.await_args.kwargs["artifact"]["pinned"] is True


@pytest.mark.asyncio
async def test_handle_artifact_delete_broadcasts(monkeypatch, mem_db: _InMemorySession):
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="text",
        title="Doc",
        author="agent",
    )
    emit_mock = AsyncMock()
    monkeypatch.setattr("bark.web.app.manager.emit", emit_mock)
    monkeypatch.setattr(
        "bark.db.session.AsyncSessionLocal",
        _fake_session_factory(mem_db),
    )

    await _handle_artifact_delete(
        "chat-1",
        {"type": "artifact.delete", "artifact_id": artifact.id},
    )

    emit_mock.assert_awaited_once_with(
        "chat-1",
        "artifact.deleted",
        artifact_id=artifact.id,
        thread_id="thread-1",
    )
    assert await get_artifact(mem_db, artifact.id) is None  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_emit_stage_artifact_created(monkeypatch, mem_db: _InMemorySession, chat: Chat):
    now = datetime(2026, 1, 1, tzinfo=UTC).replace(tzinfo=None)
    row = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="html",
        title="Page",
        body="<p>Hi</p>",
        author="agent",
    )
    row.created_at = now
    row.updated_at = now

    saved_msg = Message(
        id="msg-art-1",
        chat_id="chat-1",
        thread_id="thread-1",
        role="assistant",
        content="Page",
        web_meta={
            "artifact_ref": {
                "artifact_id": row.id,
                "version": 1,
                "kind": "html",
                "title": "Page",
            }
        },
        created_at=now,
    )
    save_mock = AsyncMock(return_value=saved_msg)
    emit_mock = AsyncMock()
    monkeypatch.setattr("bark.web.app.save_artifact_message", save_mock)
    monkeypatch.setattr("bark.web.app.manager.emit", emit_mock)

    stage = StageArtifact(
        id=row.id,
        kind="html",
        title="Page",
        body="<p>Hi</p>",
        version=1,
        updated=False,
    )

    await _emit_stage_artifact(
        mem_db,  # type: ignore[arg-type]
        chat,
        "chat-1",
        stage,
        turn_id="turn-1",
        thread_id="thread-1",
    )

    save_mock.assert_awaited_once()
    emit_mock.assert_awaited_once()
    args, kwargs = emit_mock.await_args
    assert args == ("chat-1", "artifact.created")
    assert kwargs["message_id"] == "msg-art-1"
    assert kwargs["turn_id"] == "turn-1"
    assert kwargs["thread_id"] == "thread-1"
    assert kwargs["artifact"]["id"] == row.id
    assert "author" not in kwargs
    ref = save_mock.await_args.args[2]
    assert ref.id == row.id


@pytest.mark.asyncio
async def test_emit_stage_artifact_updated(monkeypatch, mem_db: _InMemorySession, chat: Chat):
    row = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="markdown",
        title="Notes",
        body="v2",
        author="agent",
    )
    row.version = 2

    saved_msg = Message(
        id="msg-art-2",
        chat_id="chat-1",
        thread_id="thread-1",
        role="assistant",
        content="Notes",
        created_at=datetime(2026, 1, 2, tzinfo=UTC).replace(tzinfo=None),
    )
    monkeypatch.setattr(
        "bark.web.app.save_artifact_message",
        AsyncMock(return_value=saved_msg),
    )
    emit_mock = AsyncMock()
    monkeypatch.setattr("bark.web.app.manager.emit", emit_mock)

    stage = StageArtifact(
        id=row.id,
        kind="markdown",
        title="Notes",
        body="v2",
        version=2,
        updated=True,
    )

    await _emit_stage_artifact(
        mem_db,  # type: ignore[arg-type]
        chat,
        "chat-1",
        stage,
        turn_id="turn-2",
        thread_id="thread-1",
    )

    args, kwargs = emit_mock.await_args
    assert args == ("chat-1", "artifact.updated")
    assert kwargs["author"] == "agent"
    assert kwargs["artifact"]["version"] == 2


def test_ws_serialize_artifact_created():
    raw = serialize_event(
        "artifact.created",
        artifact={"id": "a1", "title": "T"},
        message_id="m1",
        turn_id="t1",
        thread_id="th1",
    )
    data = json.loads(raw)
    assert data == {
        "type": "artifact.created",
        "artifact": {"id": "a1", "title": "T"},
        "message_id": "m1",
        "turn_id": "t1",
        "thread_id": "th1",
    }


def test_ws_serialize_artifact_status():
    raw = serialize_event(
        "artifact.status",
        artifact_id="a1",
        status="ended",
        body="output",
        thread_id="th1",
    )
    data = json.loads(raw)
    assert data["type"] == "artifact.status"
    assert data["status"] == "ended"
    assert data["body"] == "output"


@pytest.mark.asyncio
async def test_persist_terminal_artifact_on_exit(monkeypatch, mem_db: _InMemorySession):
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="terminal",
        title="Shell",
        status="live",
        session_id="sess-1",
        author="agent",
    )
    scrollback = b"\x1b[31mred\x1b[0m\nplain output\n"
    monkeypatch.setattr(
        "bark.web.app.coding_manager.scrollback",
        MagicMock(return_value=scrollback),
    )
    emit_mock = AsyncMock()
    monkeypatch.setattr("bark.web.app.manager.emit", emit_mock)
    monkeypatch.setattr(
        "bark.db.session.AsyncSessionLocal",
        _fake_session_factory(mem_db),
    )

    await _persist_terminal_artifact_on_exit("chat-1", "sess-1")

    refreshed = await get_artifact(mem_db, artifact.id)  # type: ignore[arg-type]
    assert refreshed is not None
    assert refreshed.status == "ended"
    assert refreshed.body == "red\nplain output\n"

    emit_mock.assert_awaited_once_with(
        "chat-1",
        "artifact.status",
        artifact_id=artifact.id,
        status="ended",
        body="red\nplain output\n",
        thread_id="thread-1",
    )


@pytest.mark.asyncio
async def test_persist_terminal_artifact_on_exit_no_artifact(
    monkeypatch, mem_db: _InMemorySession
):
    monkeypatch.setattr(
        "bark.web.app.coding_manager.scrollback",
        MagicMock(return_value=b"ignored"),
    )
    emit_mock = AsyncMock()
    monkeypatch.setattr("bark.web.app.manager.emit", emit_mock)
    monkeypatch.setattr(
        "bark.db.session.AsyncSessionLocal",
        _fake_session_factory(mem_db),
    )

    await _persist_terminal_artifact_on_exit("chat-1", "missing-session")

    emit_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_persist_terminal_artifact_caps_scrollback(monkeypatch, mem_db: _InMemorySession):
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="terminal",
        title="Shell",
        status="live",
        session_id="sess-big",
        author="agent",
    )
    long_body = "x" * 25_000
    monkeypatch.setattr(
        "bark.web.app.coding_manager.scrollback",
        MagicMock(return_value=long_body.encode()),
    )
    monkeypatch.setattr("bark.web.app.manager.emit", AsyncMock())
    monkeypatch.setattr(
        "bark.db.session.AsyncSessionLocal",
        _fake_session_factory(mem_db),
    )

    await _persist_terminal_artifact_on_exit("chat-1", "sess-big")

    refreshed = await get_artifact(mem_db, artifact.id)  # type: ignore[arg-type]
    assert refreshed is not None
    assert len(refreshed.body) == 20_000
    assert refreshed.body == "x" * 20_000
