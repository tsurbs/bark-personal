"""Tests for web surface backend."""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketState

from bark.coding.sessions import CodingSessionManager, coding_manager
from bark.config import Settings
from bark.conversation.turn import _apply_rotation_policy
from bark.db.models import Chat
from bark.memory.store import start_new_thread_fast
from bark.web.app import _build_user_text, _handle_coding_attach, _handle_ws_frame, create_app
from bark.web.approval import WebApprovalManager
from bark.web.auth import (
    COOKIE_NAME,
    create_session_token,
    parse_session_token,
    verify_pairing_code,
)
from bark.web.routes.files import lookup_served_file, public_file_url
from bark.web.routes.threads import _sort_dt
from bark.web.streaming import make_ws_callbacks
from bark.web.turns import cancel_turn, release_turn, try_acquire_turn
from bark.web.ws import ConnectionManager, serialize_event


def _settings(**overrides) -> Settings:
    base = {
        "TELEGRAM_BOT_TOKEN": "token",
        "OWNER_TELEGRAM_ID": 1,
        "OPENROUTER_API_KEY": "key",
        "DATABASE_URL": "postgresql+asyncpg://bark:bark@localhost/bark",
        "WEB_SESSION_SECRET": "test-secret",
        "WEB_PAIRING_CODE": "TESTCODE",
    }
    base.update(overrides)
    return Settings(**base)


def test_session_token_roundtrip():
    token = create_session_token("chat-uuid-1", "secret")
    payload = parse_session_token(token, "secret")
    assert payload is not None
    assert payload.chat_id == "chat-uuid-1"


def test_thread_sort_dt_handles_mixed_timezones():
    from datetime import UTC, datetime

    aware = datetime(2026, 1, 2, tzinfo=UTC)
    naive = datetime(2026, 1, 1)
    assert _sort_dt(aware) > _sort_dt(naive)
    sorted(
        [naive, aware.replace(tzinfo=None), aware],
        key=_sort_dt,
        reverse=True,
    )


def test_session_token_rejects_bad_signature():
    token = create_session_token("chat-uuid-1", "secret")
    assert parse_session_token(token, "wrong") is None


def test_verify_pairing_code_with_expected():
    assert verify_pairing_code("ABC123", "ABC123")
    assert not verify_pairing_code("ABC123", "OTHER")


def test_verify_pairing_code_dev_mode():
    assert not verify_pairing_code("anything", "")
    assert not verify_pairing_code("", "")


def test_public_file_url_for_files_dir(tmp_path):
    settings = _settings()
    settings = settings.model_copy(update={"WORKSPACE_DIR": str(tmp_path)})
    files_dir = settings.files_dir
    files_dir.mkdir(parents=True, exist_ok=True)
    image = files_dir / "generated_test.png"
    image.write_bytes(b"\x89PNG\r\n")

    url, mime = public_file_url(image, settings)
    assert url == "/files/generated_test.png"
    assert mime == "image/png"


def test_public_file_url_for_workspace_path(tmp_path):
    settings = _settings(WORKSPACE_DIR=str(tmp_path))
    page = tmp_path / "reports" / "summary.html"
    page.parent.mkdir(parents=True)
    page.write_text("<html><body>ok</body></html>", encoding="utf-8")

    url, mime = public_file_url(page, settings)
    assert url == "/files/reports/summary.html"
    assert mime == "text/html"
    assert lookup_served_file("reports/summary.html", settings) == page.resolve()


def test_content_disposition_type():
    from bark.web.routes.files import content_disposition_type

    assert content_disposition_type("text/html") == "attachment"
    assert content_disposition_type("image/png") == "inline"
    assert content_disposition_type("application/pdf") == "inline"
    assert content_disposition_type("application/octet-stream") == "attachment"


def test_get_file_serves_html_as_attachment(tmp_path, monkeypatch):
    monkeypatch.setenv("WEB_SESSION_SECRET", "secret")
    monkeypatch.setenv("WEB_ENABLED", "true")
    monkeypatch.setenv("WEB_PAIRING_CODE", "TESTCODE")
    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path))
    monkeypatch.setattr(
        "bark.web.app.load_pending_reminders",
        AsyncMock(),
    )
    monkeypatch.setattr(
        "bark.web.app.start_scheduler",
        lambda *_args, **_kwargs: MagicMock(shutdown=lambda **_kw: None),
    )
    from bark.config import get_settings

    get_settings.cache_clear()
    settings = _settings(WORKSPACE_DIR=str(tmp_path))

    files_dir = settings.files_dir
    files_dir.mkdir(parents=True, exist_ok=True)
    page = files_dir / "report.html"
    page.write_text("<html><body><h1>Hi</h1></body></html>", encoding="utf-8")

    app = create_app()
    token = create_session_token("chat-1", "secret")
    client = TestClient(app)
    client.cookies.set(COOKIE_NAME, token)
    response = client.get("/files/report.html")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers.get("content-disposition", "").startswith("attachment")
    assert "<h1>Hi</h1>" in response.text


def test_lookup_served_file_resolves_workspace_paths(tmp_path):
    settings = _settings(WORKSPACE_DIR=str(tmp_path))
    files_dir = settings.files_dir
    files_dir.mkdir(parents=True, exist_ok=True)
    image = files_dir / "sunset_chart_a1b2c3d4.png"
    image.write_bytes(b"\x89PNG\r\n")

    # Exact name, files/ prefix, fuzzy stem, and absolute path (no leading slash in URL)
    assert lookup_served_file("sunset_chart_a1b2c3d4.png", settings) == image.resolve()
    assert lookup_served_file("files/sunset_chart_a1b2c3d4.png", settings) == image.resolve()
    assert lookup_served_file("sunset-chart.png", settings) == image.resolve()
    assert lookup_served_file(str(image).lstrip("/"), settings) == image.resolve()


def test_lookup_served_file_rejects_outside_workspace(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    settings = _settings(WORKSPACE_DIR=str(workspace))
    settings.files_dir.mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "secret.txt"
    outside.write_text("secret")

    assert lookup_served_file(str(outside).lstrip("/"), settings) is None
    assert lookup_served_file("../secret.txt", settings) is None


def test_ws_serialize_event():
    raw = serialize_event("text.delta", text="hello")
    data = json.loads(raw)
    assert data == {"type": "text.delta", "text": "hello"}


def test_ws_serialize_event_html_artifact_body():
    body = "<!DOCTYPE html><html><body><h1>Hi</h1></body></html>"
    raw = serialize_event(
        "artifact",
        id="msg-1",
        kind="html",
        title="Page",
        body=body,
        mime="text/html",
    )
    data = json.loads(raw)
    assert data["type"] == "artifact"
    assert data["kind"] == "html"
    assert data["body"] == body
    assert data["mime"] == "text/html"


@pytest.mark.asyncio
async def test_web_approval_manager_resolve():
    ws = ConnectionManager()
    manager = WebApprovalManager(ws_manager=ws)
    mock_ws = AsyncMock()
    mock_ws.application_state = WebSocketState.CONNECTED
    await ws.connect("chat-1", mock_ws)

    async def run_request():
        return await manager.request_approval("chat-1", "Send email?")

    request_task = asyncio.create_task(run_request())
    await asyncio.sleep(0.01)
    sent = json.loads(mock_ws.send_text.await_args.args[0])
    assert sent["type"] == "approval.request"
    ok = await manager.resolve(sent["id"], True)
    assert ok is True
    assert await request_task is True


@pytest.mark.asyncio
async def test_rotation_policy_manual_skips(monkeypatch):
    settings = _settings()
    chat = Chat(id="c1", telegram_chat_id=1, thread_id="t1")
    idle_mock = AsyncMock(return_value=chat)
    topic_mock = AsyncMock(return_value=chat)
    detect_mock = AsyncMock(return_value="shift")
    monkeypatch.setattr("bark.conversation.turn.maybe_rotate_idle_session", idle_mock)
    monkeypatch.setattr("bark.conversation.turn.maybe_rotate_for_topic_shift", topic_mock)
    monkeypatch.setattr("bark.conversation.turn.detect_topic_shift", detect_mock)

    db = AsyncMock()
    updated, suggestion = await _apply_rotation_policy(
        db, settings, chat, "new topic", "manual"
    )
    idle_mock.assert_not_awaited()
    topic_mock.assert_not_awaited()
    detect_mock.assert_not_awaited()
    assert suggestion is None
    assert updated is chat


@pytest.mark.asyncio
async def test_rotation_policy_suggest_returns_hint(monkeypatch):
    settings = _settings()
    chat = Chat(id="c1", telegram_chat_id=1, thread_id="t1")
    monkeypatch.setattr(
        "bark.conversation.turn.maybe_rotate_idle_session",
        AsyncMock(return_value=chat),
    )
    monkeypatch.setattr(
        "bark.conversation.turn.detect_topic_shift",
        AsyncMock(return_value="Looks like a new topic."),
    )
    topic_mock = AsyncMock()
    monkeypatch.setattr("bark.conversation.turn.maybe_rotate_for_topic_shift", topic_mock)

    db = AsyncMock()
    updated, suggestion = await _apply_rotation_policy(
        db, settings, chat, "unrelated", "suggest"
    )
    topic_mock.assert_not_awaited()
    assert suggestion == "Looks like a new topic."
    assert updated.thread_id == "t1"


@pytest.mark.asyncio
async def test_rotation_policy_auto_rotates_topic(monkeypatch):
    settings = _settings()
    chat = Chat(id="c1", telegram_chat_id=1, thread_id="t1")
    rotated = Chat(id="c1", telegram_chat_id=1, thread_id="t2")
    monkeypatch.setattr(
        "bark.conversation.turn.maybe_rotate_idle_session",
        AsyncMock(return_value=chat),
    )
    topic_mock = AsyncMock(return_value=rotated)
    monkeypatch.setattr("bark.conversation.turn.maybe_rotate_for_topic_shift", topic_mock)

    db = AsyncMock()
    updated, suggestion = await _apply_rotation_policy(
        db, settings, chat, "hello", "auto"
    )
    topic_mock.assert_awaited_once()
    assert updated.thread_id == "t2"
    assert suggestion is None


@pytest.mark.asyncio
async def test_start_new_thread_fast_assigns_uuid_without_summarize(monkeypatch):
    summarize_mock = AsyncMock()
    monkeypatch.setattr("bark.memory.compaction.summarize_session", summarize_mock)

    db = AsyncMock()
    chat = Chat(id="c1", surface="web", owner_id="owner", thread_id="old-thread")

    updated, old_thread_id = await start_new_thread_fast(db, chat)

    summarize_mock.assert_not_awaited()
    assert old_thread_id == "old-thread"
    assert updated.thread_id != "old-thread"
    db.commit.assert_awaited_once()
    db.refresh.assert_awaited_once_with(chat)


@pytest.mark.asyncio
async def test_summarize_thread_background_loads_old_thread(monkeypatch):
    settings = _settings()
    messages = [MagicMock()]
    load_mock = AsyncMock(return_value=messages)
    summarize_mock = AsyncMock(return_value=MagicMock())
    commit_mock = AsyncMock()

    db = AsyncMock()
    db.commit = commit_mock
    result = MagicMock()
    result.scalar_one_or_none.return_value = Chat(
        id="c1", surface="web", owner_id="owner", thread_id="new-thread"
    )
    db.execute = AsyncMock(return_value=result)

    class FakeSession:
        async def __aenter__(self):
            return db

        async def __aexit__(self, *_args):
            return None

    monkeypatch.setattr("bark.db.session.AsyncSessionLocal", FakeSession)
    monkeypatch.setattr("bark.memory.store.load_messages_by_thread_id", load_mock)
    monkeypatch.setattr("bark.memory.compaction.summarize_session", summarize_mock)

    from bark.memory.store import summarize_thread_background

    await summarize_thread_background(settings, "c1", "old-thread")

    load_mock.assert_awaited_once()
    summarize_mock.assert_awaited_once()
    commit_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_ws_callbacks_include_turn_and_thread_tags():
    ws = ConnectionManager()
    mock_ws = AsyncMock()
    mock_ws.application_state = WebSocketState.CONNECTED
    await ws.connect("chat-1", mock_ws)

    on_status, on_text, _on_suggest = make_ws_callbacks(
        "chat-1",
        ws,
        turn_id="turn-1",
        thread_id="thread-1",
    )
    await on_status("Working…")
    await on_text("Hello")

    status_frame = json.loads(mock_ws.send_text.await_args_list[0].args[0])
    delta_frame = json.loads(mock_ws.send_text.await_args_list[1].args[0])
    assert status_frame == {
        "type": "status",
        "text": "Working…",
        "turn_id": "turn-1",
        "thread_id": "thread-1",
    }
    assert delta_frame["type"] == "text.delta"
    assert delta_frame["turn_id"] == "turn-1"
    assert delta_frame["thread_id"] == "thread-1"


def test_build_user_text_with_attachments_only(tmp_path):
    settings = _settings(WORKSPACE_DIR=str(tmp_path))
    files_dir = settings.files_dir
    files_dir.mkdir(parents=True)
    uploaded = files_dir / "a_abc12345.png"
    uploaded.write_bytes(b"png")

    text = _build_user_text("", [str(uploaded)], settings)
    assert "Process these attachments" in text
    assert "[File saved at: files/a_abc12345.png]" in text
    assert "use this exact path with send_file" in text


def test_build_user_text_with_text_and_attachments(tmp_path):
    settings = _settings(WORKSPACE_DIR=str(tmp_path))
    files_dir = settings.files_dir
    files_dir.mkdir(parents=True)
    doc = files_dir / "doc_xyz78901.pdf"
    doc.write_bytes(b"pdf")

    text = _build_user_text("Summarize this", [str(doc)], settings)
    assert text.startswith("Summarize this")
    assert "[File saved at: files/doc_xyz78901.pdf]" in text
    assert "use this exact path with send_file" in text


@pytest.mark.asyncio
async def test_turn_lock_rejects_concurrent_turn():
    acquired = try_acquire_turn("chat-1", "turn-a", "thread-1")
    assert acquired is not None
    blocked = try_acquire_turn("chat-1", "turn-b", "thread-1")
    assert blocked is None
    release_turn("chat-1", "turn-a")


@pytest.mark.asyncio
async def test_cancel_turn_sets_event():
    turn = try_acquire_turn("chat-1", "turn-a", "thread-1")
    assert turn is not None
    assert cancel_turn("chat-1", "turn-a") is True
    assert turn.cancel_event.is_set()
    release_turn("chat-1", "turn-a")


@pytest.mark.asyncio
async def test_handle_ws_frame_turn_cancel():
    turn = try_acquire_turn("chat-1", "turn-a", "thread-1")
    assert turn is not None
    settings = _settings()
    ws = AsyncMock()
    await _handle_ws_frame(
        ws,
        "chat-1",
        json.dumps({"type": "turn.cancel", "turn_id": "turn-a"}),
        settings,
    )
    assert turn.cancel_event.is_set()
    release_turn("chat-1", "turn-a")


@pytest.mark.asyncio
async def test_handle_ws_frame_thread_new_uses_fast_path(monkeypatch):
    settings = _settings()
    ws = AsyncMock()
    fast_mock = AsyncMock(
        return_value=(Chat(id="c1", thread_id="new-id"), "old-id")
    )
    emit_mock = AsyncMock()
    create_task_mock = MagicMock()

    monkeypatch.setattr("bark.memory.store.start_new_thread_fast", fast_mock)
    monkeypatch.setattr("bark.web.app.get_or_create_chat", AsyncMock(return_value=Chat(id="c1")))
    monkeypatch.setattr("bark.web.app.manager.emit", emit_mock)
    monkeypatch.setattr("bark.web.app.asyncio.create_task", create_task_mock)

    class FakeSession:
        async def __aenter__(self):
            return AsyncMock()

        async def __aexit__(self, *_args):
            return None

    monkeypatch.setattr("bark.db.session.AsyncSessionLocal", FakeSession)

    await _handle_ws_frame(ws, "c1", json.dumps({"type": "thread.new"}), settings)

    fast_mock.assert_awaited_once()
    emit_mock.assert_awaited_once_with("c1", "thread.switched", thread_id="new-id")
    create_task_mock.assert_called_once()


def test_websocket_endpoint_accepts_valid_token():
    from starlette.testclient import TestClient

    from bark.web.app import create_app

    settings = _settings()
    token = create_session_token("chat-ws-1", settings.web_session_secret)
    app = create_app()

    with TestClient(app) as client, client.websocket_connect(f"/ws?token={token}") as ws:
        ws.send_text(json.dumps({"type": "turn.cancel", "turn_id": "missing"}))
        ws.close()


@pytest.mark.asyncio
async def test_stream_agent_turn_honors_cancel_event():
    from pydantic_ai.messages import PartDeltaEvent, TextPartDelta

    cancel_event = asyncio.Event()

    class FakeStream:
        def __init__(self):
            self._events = [
                PartDeltaEvent(index=0, delta=TextPartDelta(content_delta="Hello")),
                PartDeltaEvent(index=0, delta=TextPartDelta(content_delta=" world")),
            ]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def __aiter__(self):
            return self

        async def __anext__(self):
            if not self._events:
                raise StopAsyncIteration
            return self._events.pop(0)

    agent = MagicMock()
    agent.run_stream_events.return_value = FakeStream()
    deps = MagicMock()
    deps.settings = _settings()
    deps.pending_files = []
    deps.pending_keyboard = None

    async def on_text(text: str) -> None:
        if text == "Hello":
            cancel_event.set()

    from bark.conversation.stream import stream_agent_turn

    text, files, _keyboard = await stream_agent_turn(
        agent,
        deps,
        "hi",
        on_text=on_text,
        cancel_event=cancel_event,
    )

    assert text == "Hello"
    assert files == []


def test_ws_serialize_user_saved_event():
    raw = serialize_event("user.saved", turn_id="turn-1", thread_id="thread-1", message_id="msg-1")
    data = json.loads(raw)
    assert data == {
        "type": "user.saved",
        "turn_id": "turn-1",
        "thread_id": "thread-1",
        "message_id": "msg-1",
    }


@pytest.mark.asyncio
async def test_list_messages_returns_active_path_with_siblings(monkeypatch):
    from datetime import UTC, datetime

    from bark.db.models import Message
    from bark.web.routes.messages import list_messages

    u1 = Message(
        id="u1",
        chat_id="chat-1",
        thread_id="thread-1",
        parent_id=None,
        role="user",
        content="hello",
        created_at=datetime(2026, 1, 1, tzinfo=UTC).replace(tzinfo=None),
    )
    a1 = Message(
        id="a1",
        chat_id="chat-1",
        thread_id="thread-1",
        parent_id="u1",
        role="assistant",
        content="hi",
        created_at=datetime(2026, 1, 2, tzinfo=UTC).replace(tzinfo=None),
    )
    Message(
        id="u2",
        chat_id="chat-1",
        thread_id="thread-1",
        parent_id="a1",
        role="user",
        content="first",
        created_at=datetime(2026, 1, 3, tzinfo=UTC).replace(tzinfo=None),
    )
    u2b = Message(
        id="u2b",
        chat_id="chat-1",
        thread_id="thread-1",
        parent_id="a1",
        role="user",
        content="edited",
        created_at=datetime(2026, 1, 4, tzinfo=UTC).replace(tzinfo=None),
    )
    a2b = Message(
        id="a2b",
        chat_id="chat-1",
        thread_id="thread-1",
        parent_id="u2b",
        role="assistant",
        content="reply",
        created_at=datetime(2026, 1, 5, tzinfo=UTC).replace(tzinfo=None),
    )

    chat = Chat(id="chat-1", surface="web", owner_id="owner", thread_id="thread-1")
    db = AsyncMock()
    monkeypatch.setattr(
        "bark.web.routes.messages.get_or_create_chat",
        AsyncMock(return_value=chat),
    )
    monkeypatch.setattr(
        "bark.web.routes.messages.load_messages_for_thread",
        AsyncMock(return_value=[u1, a1, u2b, a2b]),
    )
    monkeypatch.setattr(
        "bark.web.routes.messages.get_sibling_ids",
        AsyncMock(side_effect=[None, None, ["u2", "u2b"], None]),
    )
    monkeypatch.setattr(
        "bark.web.routes.messages.web_meta_for_api",
        lambda _meta: (None, None, None, None),
    )

    response = await list_messages(
        "thread-1",
        since=None,
        db=db,
        session=MagicMock(chat_id="chat-1"),
    )

    assert [item.id for item in response.messages] == ["u1", "a1", "u2b", "a2b"]
    assert response.messages[2].sibling_ids == ["u2", "u2b"]


@pytest.mark.asyncio
async def test_switch_branch_sets_leaf_and_returns_path(monkeypatch):
    from datetime import UTC, datetime

    from bark.db.models import Message
    from bark.web.routes.messages import switch_branch

    u1 = Message(
        id="u1",
        chat_id="chat-1",
        thread_id="thread-1",
        parent_id=None,
        role="user",
        content="hello",
        created_at=datetime(2026, 1, 1, tzinfo=UTC).replace(tzinfo=None),
    )
    a1 = Message(
        id="a1",
        chat_id="chat-1",
        thread_id="thread-1",
        parent_id="u1",
        role="assistant",
        content="hi",
        created_at=datetime(2026, 1, 2, tzinfo=UTC).replace(tzinfo=None),
    )
    u2 = Message(
        id="u2",
        chat_id="chat-1",
        thread_id="thread-1",
        parent_id="a1",
        role="user",
        content="first",
        created_at=datetime(2026, 1, 3, tzinfo=UTC).replace(tzinfo=None),
    )
    a2 = Message(
        id="a2",
        chat_id="chat-1",
        thread_id="thread-1",
        parent_id="u2",
        role="assistant",
        content="orig",
        created_at=datetime(2026, 1, 4, tzinfo=UTC).replace(tzinfo=None),
    )

    chat = Chat(id="chat-1", surface="web", owner_id="owner", thread_id="thread-1")
    db = AsyncMock()
    db.execute = AsyncMock(
        return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=u2))
    )
    set_leaf = AsyncMock()
    monkeypatch.setattr(
        "bark.web.routes.messages.get_or_create_chat",
        AsyncMock(return_value=chat),
    )
    monkeypatch.setattr(
        "bark.web.routes.messages.find_newest_leaf_descendant",
        AsyncMock(return_value="a2"),
    )
    monkeypatch.setattr("bark.web.routes.messages.set_active_leaf", set_leaf)
    monkeypatch.setattr(
        "bark.web.routes.messages.load_messages_for_thread",
        AsyncMock(return_value=[u1, a1, u2, a2]),
    )
    monkeypatch.setattr(
        "bark.web.routes.messages.get_sibling_ids",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(
        "bark.web.routes.messages.web_meta_for_api",
        lambda _meta: (None, None, None, None),
    )

    response = await switch_branch(
        "thread-1",
        MagicMock(message_id="u2"),
        db=db,
        session=MagicMock(chat_id="chat-1"),
    )

    set_leaf.assert_awaited_once_with(db, "chat-1", "thread-1", "a2")
    assert [item.id for item in response.messages] == ["u1", "a1", "u2", "a2"]


def _coding_settings(tmp_path: Path, script: Path) -> Settings:
    return _settings(
        WORKSPACE_DIR=str(tmp_path),
        CODING_OPENCODE_COMMAND=str(script),
        CODING_IDLE_MINUTES=999,
    )


def _coding_shell_script(tmp_path: Path) -> Path:
    script = tmp_path / "fake-pty.sh"
    script.write_text("#!/bin/sh\necho hello\nexec cat\n", encoding="utf-8")
    script.chmod(0o755)
    return script


async def _start_coding_session(
    tmp_path: Path,
    chat_id: str = "chat-1",
    *,
    manager: CodingSessionManager | None = None,
) -> tuple[CodingSessionManager, object]:
    mgr = manager or coding_manager
    script = _coding_shell_script(tmp_path)
    settings = _coding_settings(tmp_path, script)
    project_dir = tmp_path / "projects" / "demo"
    project_dir.mkdir(parents=True)
    session = await mgr.start(chat_id, project_dir, "demo", "", settings=settings)
    deadline = asyncio.get_running_loop().time() + 3.0
    while asyncio.get_running_loop().time() < deadline:
        if b"hello" in mgr.scrollback(session.id):
            break
        await asyncio.sleep(0.05)
    return mgr, session


@pytest.fixture(autouse=True)
async def _cleanup_coding_sessions():
    yield
    coding_manager.set_callbacks(on_output=None, on_exit=None, on_started=None)
    for session_id in list(coding_manager._sessions):
        await coding_manager.kill(session_id)


@pytest.mark.asyncio
async def test_handle_ws_frame_coding_attach_replays_scrollback(tmp_path):
    _, session = await _start_coding_session(tmp_path)
    ws = AsyncMock()
    settings = _coding_settings(tmp_path, _coding_shell_script(tmp_path))
    await _handle_ws_frame(
        ws,
        "chat-1",
        json.dumps({"type": "coding.attach", "session_id": session.id}),
        settings,
    )
    sent = json.loads(ws.send_text.await_args.args[0])
    assert sent["type"] == "coding.output"
    assert sent["session_id"] == session.id
    assert b"hello" in base64.b64decode(sent["data"])


@pytest.mark.asyncio
async def test_handle_ws_frame_coding_input_writes_to_session(tmp_path):
    _, session = await _start_coding_session(tmp_path)
    ws = AsyncMock()
    settings = _coding_settings(tmp_path, _coding_shell_script(tmp_path))
    await _handle_ws_frame(
        ws,
        "chat-1",
        json.dumps(
            {
                "type": "coding.input",
                "session_id": session.id,
                "data": base64.b64encode(b"ping\n").decode("ascii"),
            }
        ),
        settings,
    )
    deadline = asyncio.get_running_loop().time() + 3.0
    while asyncio.get_running_loop().time() < deadline:
        if b"ping" in coding_manager.scrollback(session.id):
            break
        await asyncio.sleep(0.05)
    assert b"ping" in coding_manager.scrollback(session.id)


@pytest.mark.asyncio
async def test_handle_ws_frame_coding_resize_updates_session(tmp_path):
    _, session = await _start_coding_session(tmp_path)
    ws = AsyncMock()
    settings = _coding_settings(tmp_path, _coding_shell_script(tmp_path))
    await _handle_ws_frame(
        ws,
        "chat-1",
        json.dumps(
            {
                "type": "coding.resize",
                "session_id": session.id,
                "cols": 100,
                "rows": 30,
            }
        ),
        settings,
    )
    live = coding_manager.get(session.id)
    assert live is not None
    assert live.cols == 100
    assert live.rows == 30


@pytest.mark.asyncio
async def test_handle_ws_frame_coding_stop_kills_session(tmp_path):
    _, session = await _start_coding_session(tmp_path)
    ws = AsyncMock()
    settings = _coding_settings(tmp_path, _coding_shell_script(tmp_path))
    await _handle_ws_frame(
        ws,
        "chat-1",
        json.dumps({"type": "coding.stop", "session_id": session.id}),
        settings,
    )
    assert coding_manager.get(session.id) is None


@pytest.mark.asyncio
async def test_handle_ws_frame_coding_rejects_foreign_session(tmp_path):
    _, session = await _start_coding_session(tmp_path, chat_id="chat-1")
    ws = AsyncMock()
    settings = _coding_settings(tmp_path, _coding_shell_script(tmp_path))
    await _handle_ws_frame(
        ws,
        "chat-2",
        json.dumps(
            {
                "type": "coding.input",
                "session_id": session.id,
                "data": base64.b64encode(b"nope\n").decode("ascii"),
            }
        ),
        settings,
    )
    ws.send_text.assert_not_awaited()
    assert b"nope" not in coding_manager.scrollback(session.id)


@pytest.mark.asyncio
async def test_handle_coding_attach_marks_orphan_live_ended(monkeypatch):
    from test_artifact_routes import _fake_session_factory
    from test_artifact_store import _InMemorySession

    from bark.artifacts.store import create_artifact, get_artifact
    from bark.web.app import manager

    mem_db = _InMemorySession()
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="terminal",
        title="opencode · demo",
        body="saved",
        status="live",
        session_id="dead-sess",
        meta={"project": "demo"},
        author="agent",
    )
    monkeypatch.setattr("bark.db.session.AsyncSessionLocal", _fake_session_factory(mem_db))
    emit_mock = AsyncMock()
    monkeypatch.setattr(manager, "emit", emit_mock)

    ws = AsyncMock()
    await _handle_coding_attach(ws, "chat-1", {"session_id": "dead-sess"})

    refreshed = await get_artifact(mem_db, artifact.id)  # type: ignore[arg-type]
    assert refreshed is not None
    assert refreshed.status == "ended"
    emit_mock.assert_awaited_once()
    sent = json.loads(ws.send_text.await_args.args[0])
    assert sent == {"type": "coding.exit", "session_id": "dead-sess", "code": -1}


@pytest.mark.asyncio
async def test_handle_ws_frame_coding_restart_reactivates_artifact(tmp_path, monkeypatch):
    from test_artifact_routes import _fake_session_factory
    from test_artifact_store import _InMemorySession

    from bark.artifacts.store import create_artifact, get_artifact
    from bark.web.app import manager

    mem_db = _InMemorySession()
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="terminal",
        title="opencode · demo",
        body="old output",
        status="ended",
        session_id="old-sess",
        meta={"project": "demo"},
        author="agent",
    )
    monkeypatch.setattr("bark.db.session.AsyncSessionLocal", _fake_session_factory(mem_db))
    emit_mock = AsyncMock()
    monkeypatch.setattr(manager, "emit", emit_mock)

    ws = AsyncMock()
    settings = _coding_settings(tmp_path, _coding_shell_script(tmp_path))
    await _handle_ws_frame(
        ws,
        "chat-1",
        json.dumps({"type": "coding.restart", "artifact_id": artifact.id}),
        settings,
    )

    refreshed = await get_artifact(mem_db, artifact.id)  # type: ignore[arg-type]
    assert refreshed is not None
    assert refreshed.status == "live"
    assert refreshed.body == ""
    assert refreshed.session_id != "old-sess"
    assert emit_mock.await_args.kwargs["artifact"]["status"] == "live"
    assert emit_mock.await_args.kwargs["artifact"]["session_id"] == refreshed.session_id


@pytest.mark.asyncio
async def test_ws_serialize_coding_started():
    raw = serialize_event(
        "coding.started",
        session_id="sess-1",
        project="demo",
        path="projects/demo",
    )
    data = json.loads(raw)
    assert data == {
        "type": "coding.started",
        "session_id": "sess-1",
        "project": "demo",
        "path": "projects/demo",
    }


@pytest.mark.asyncio
async def test_ws_serialize_coding_output_base64():
    payload = b"terminal bytes"
    raw = serialize_event(
        "coding.output",
        session_id="sess-1",
        data=base64.b64encode(payload).decode("ascii"),
    )
    data = json.loads(raw)
    assert data["type"] == "coding.output"
    assert base64.b64decode(data["data"]) == payload


def test_mount_web_ui_serves_index(tmp_path, monkeypatch):
    static_dir = tmp_path / "dist"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html><body>Bark</body></html>", encoding="utf-8")

    monkeypatch.setenv("WEB_SESSION_SECRET", "secret")
    monkeypatch.setenv("WEB_ENABLED", "true")
    monkeypatch.setenv("WEB_PAIRING_CODE", "TESTCODE")
    monkeypatch.setenv("WEB_STATIC_DIR", str(static_dir))
    monkeypatch.setattr(
        "bark.web.app.load_pending_reminders",
        AsyncMock(),
    )
    monkeypatch.setattr(
        "bark.web.app.start_scheduler",
        lambda *_args, **_kwargs: MagicMock(shutdown=lambda **_kw: None),
    )
    from bark.config import get_settings

    get_settings.cache_clear()

    app = create_app()
    client = TestClient(app)
    response = client.get("/")
    assert response.status_code == 200
    assert "Bark" in response.text
    assert client.get("/health").json() == {"status": "ok"}


def test_pair_sets_secure_cookie_when_configured(monkeypatch):
    monkeypatch.setenv("WEB_SESSION_SECRET", "secret")
    monkeypatch.setenv("WEB_ENABLED", "true")
    monkeypatch.setenv("WEB_SECURE_COOKIES", "true")
    monkeypatch.setenv("WEB_PAIRING_CODE", "ABCD")
    monkeypatch.setattr(
        "bark.web.app.load_pending_reminders",
        AsyncMock(),
    )
    monkeypatch.setattr(
        "bark.web.app.start_scheduler",
        lambda *_args, **_kwargs: MagicMock(shutdown=lambda **_kw: None),
    )
    monkeypatch.setattr(
        "bark.web.app.get_or_create_web_chat",
        AsyncMock(return_value=Chat(id="chat-1", surface="web", owner_id="owner", kind="private")),
    )
    from bark.config import get_settings

    get_settings.cache_clear()

    app = create_app()
    client = TestClient(app)
    response = client.post("/auth/pair", json={"code": "ABCD"})
    assert response.status_code == 200
    cookie = response.cookies.get(COOKIE_NAME)
    assert cookie is not None
    set_cookie = response.headers.get("set-cookie", "")
    assert "secure" in set_cookie.lower()
