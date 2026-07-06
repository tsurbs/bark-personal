"""Tests for chat message branching."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from bark.config import Settings
from bark.db.models import Chat, Message, ThreadMeta
from bark.memory.store import (
    _load_path_to_leaf,
    find_newest_leaf_descendant,
    get_active_leaf_id,
    get_sibling_ids,
    load_messages_for_thread,
    save_message,
    set_active_leaf,
)


def _settings() -> Settings:
    return Settings(
        TELEGRAM_BOT_TOKEN="token",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="key",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
    )


def _msg(
    id: str,
    *,
    parent_id: str | None = None,
    role: str = "user",
    content: str = "",
    created_at: datetime | None = None,
) -> Message:
    return Message(
        id=id,
        chat_id="chat-1",
        thread_id="thread-1",
        parent_id=parent_id,
        role=role,
        content=content,
        created_at=created_at or datetime.now(UTC).replace(tzinfo=None),
    )


@pytest.mark.asyncio
async def test_get_active_leaf_id_reads_thread_meta():
    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            MagicMock(scalar_one_or_none=MagicMock(return_value="leaf-abc")),
            MagicMock(scalar_one_or_none=MagicMock(return_value="leaf-abc")),
        ]
    )

    leaf = await get_active_leaf_id(db, "chat-1", "thread-1")

    assert leaf == "leaf-abc"


@pytest.mark.asyncio
async def test_get_active_leaf_id_falls_back_when_stored_leaf_missing():
    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            MagicMock(scalar_one_or_none=MagicMock(return_value="stale-leaf")),
            MagicMock(scalar_one_or_none=MagicMock(return_value=None)),
            MagicMock(scalar_one_or_none=MagicMock(return_value="latest-id")),
        ]
    )

    leaf = await get_active_leaf_id(db, "chat-1", "thread-1")

    assert leaf == "latest-id"


@pytest.mark.asyncio
async def test_get_active_leaf_id_falls_back_to_latest_message():
    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            MagicMock(scalar_one_or_none=MagicMock(return_value=None)),
            MagicMock(scalar_one_or_none=MagicMock(return_value="latest-id")),
        ]
    )

    leaf = await get_active_leaf_id(db, "chat-1", "thread-1")

    assert leaf == "latest-id"


@pytest.mark.asyncio
async def test_save_message_honors_explicit_none_parent(monkeypatch):
    chat = Chat(id="chat-1", telegram_chat_id=1, thread_id="thread-a")
    captured: list[Message] = []
    db = AsyncMock()

    def capture_add(obj: Message) -> None:
        captured.append(obj)

    db.add = capture_add
    db.commit = AsyncMock()
    db.refresh = AsyncMock()

    active_leaf = AsyncMock()
    monkeypatch.setattr("bark.memory.store.get_active_leaf_id", active_leaf)
    monkeypatch.setattr("bark.memory.store.set_active_leaf", AsyncMock())

    await save_message(db, chat, "user", "root branch", parent_id=None)

    assert len(captured) == 1
    assert captured[0].parent_id is None
    active_leaf.assert_not_awaited()


@pytest.mark.asyncio
async def test_handle_agent_turn_edit_uses_branch_parent_not_active_leaf(monkeypatch):
    settings = _settings()
    chat = Chat(id="chat-1", telegram_chat_id=42, thread_id="thread-1")
    user_msg = _msg("new-u", parent_id="a1", content="edited")

    save_mock = AsyncMock(return_value=user_msg)
    monkeypatch.setattr("bark.memory.store.save_message", save_mock)
    monkeypatch.setattr("bark.conversation.turn.save_message", save_mock)
    monkeypatch.setattr(
        "bark.conversation.turn.prepare_agent_turn",
        AsyncMock(
            return_value=(MagicMock(), MagicMock(), [], "model", chat, None, "a1")
        ),
    )
    monkeypatch.setattr(
        "bark.conversation.turn.stream_agent_turn",
        AsyncMock(return_value=("reply", [], None)),
    )
    monkeypatch.setattr(
        "bark.memory.thread_naming.schedule_thread_naming",
        MagicMock(),
    )

    db = AsyncMock()
    from bark.conversation.turn import handle_agent_turn

    await handle_agent_turn(
        db,
        settings,
        42,
        "private",
        "edited",
        MagicMock(),
        edit_of_message_id="u2",
    )

    assert save_mock.await_args_list[0].kwargs == {"parent_id": "a1"}


@pytest.mark.asyncio
async def test_load_messages_for_thread_returns_active_path_only(monkeypatch):
    u1 = _msg("u1", content="first")
    a1 = _msg("a1", parent_id="u1", role="assistant", content="reply")
    _msg("u2", parent_id="a1", content="second")
    u2b = _msg("u2b", parent_id="a1", content="edited")
    a2b = _msg("a2b", parent_id="u2b", role="assistant", content="reply2")

    monkeypatch.setattr(
        "bark.memory.store.get_active_leaf_id",
        AsyncMock(return_value="a2b"),
    )
    monkeypatch.setattr(
        "bark.memory.store._load_path_to_leaf",
        AsyncMock(return_value=[u1, a1, u2b, a2b]),
    )

    db = AsyncMock()
    chat = Chat(id="chat-1", telegram_chat_id=1, thread_id="thread-1")
    messages = await load_messages_for_thread(db, chat)

    assert [m.id for m in messages] == ["u1", "a1", "u2b", "a2b"]
    assert "u2" not in {m.id for m in messages}


@pytest.mark.asyncio
async def test_set_active_leaf_creates_thread_meta():
    db = AsyncMock()
    db.execute = AsyncMock(return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=None)))
    db.add = MagicMock()
    db.commit = AsyncMock()

    await set_active_leaf(db, "chat-1", "thread-1", "leaf-1")

    db.add.assert_called_once()
    added = db.add.call_args.args[0]
    assert isinstance(added, ThreadMeta)
    assert added.active_leaf_id == "leaf-1"
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_save_message_chains_parent_and_updates_leaf(monkeypatch):
    chat = Chat(id="chat-1", telegram_chat_id=1, thread_id="thread-a")
    captured: list[Message] = []
    db = AsyncMock()

    def capture_add(obj: Message) -> None:
        captured.append(obj)

    db.add = capture_add
    db.commit = AsyncMock()
    db.refresh = AsyncMock()

    monkeypatch.setattr(
        "bark.memory.store.get_active_leaf_id",
        AsyncMock(return_value="prev-leaf"),
    )
    set_leaf = AsyncMock()
    monkeypatch.setattr("bark.memory.store.set_active_leaf", set_leaf)

    msg = await save_message(db, chat, "user", "hello")

    assert len(captured) == 1
    assert captured[0].parent_id == "prev-leaf"
    assert captured[0].thread_id == "thread-a"
    set_leaf.assert_awaited_once_with(db, "chat-1", "thread-a", msg.id)


@pytest.mark.asyncio
async def test_load_path_to_leaf_returns_chronological_chain():
    u1 = _msg("u1", content="first")
    a1 = _msg("a1", parent_id="u1", role="assistant", content="reply")
    u2 = _msg("u2", parent_id="a1", content="second")

    async def fake_execute(stmt):
        compiled = str(stmt.compile(compile_kwargs={"literal_binds": True}))
        if "'u2'" in compiled or "u2" in compiled:
            return MagicMock(scalar_one_or_none=MagicMock(return_value=u2))
        if "'a1'" in compiled or "a1" in compiled:
            return MagicMock(scalar_one_or_none=MagicMock(return_value=a1))
        if "'u1'" in compiled or "u1" in compiled:
            return MagicMock(scalar_one_or_none=MagicMock(return_value=u1))
        return MagicMock(scalar_one_or_none=MagicMock(return_value=None))

    db = AsyncMock()
    db.execute = AsyncMock(side_effect=fake_execute)

    path = await _load_path_to_leaf(db, "chat-1", "thread-1", "u2")

    assert [m.id for m in path] == ["u1", "a1", "u2"]


@pytest.mark.asyncio
async def test_find_newest_leaf_descendant():
    messages = [
        _msg("u1"),
        _msg("a1", parent_id="u1", role="assistant"),
        _msg("u2", parent_id="a1"),
        _msg("u2b", parent_id="a1"),
        _msg("a2b", parent_id="u2b", role="assistant"),
    ]
    db = AsyncMock()
    db.execute = AsyncMock(
        return_value=MagicMock(scalars=MagicMock(return_value=MagicMock(all=lambda: messages)))
    )

    leaf = await find_newest_leaf_descendant(db, "chat-1", "thread-1", "u2b")

    assert leaf == "a2b"


@pytest.mark.asyncio
async def test_get_sibling_ids_returns_none_for_single():
    db = AsyncMock()
    db.execute = AsyncMock(
        return_value=MagicMock(scalars=MagicMock(return_value=MagicMock(all=lambda: ["only-id"])))
    )

    siblings = await get_sibling_ids(db, "chat-1", "thread-1", "parent-1", "only-id")

    assert siblings is None


@pytest.mark.asyncio
async def test_get_sibling_ids_returns_ordered_list():
    db = AsyncMock()
    db.execute = AsyncMock(
        return_value=MagicMock(
            scalars=MagicMock(return_value=MagicMock(all=lambda: ["sib-1", "sib-2", "sib-3"]))
        )
    )

    siblings = await get_sibling_ids(db, "chat-1", "thread-1", "parent-1", "sib-2")

    assert siblings == ["sib-1", "sib-2", "sib-3"]


@pytest.mark.asyncio
async def test_prepare_agent_turn_edit_builds_parent_history(monkeypatch):
    settings = _settings()
    chat = Chat(id="chat-1", telegram_chat_id=42, thread_id="thread-1")
    edited = _msg("u2", parent_id="a1", content="original")

    monkeypatch.setattr(
        "bark.conversation.turn.get_or_create_chat",
        AsyncMock(return_value=chat),
    )
    monkeypatch.setattr(
        "bark.conversation.turn.maybe_rotate_idle_session",
        AsyncMock(return_value=chat),
    )
    monkeypatch.setattr(
        "bark.conversation.turn.maybe_rotate_for_topic_shift",
        AsyncMock(return_value=chat),
    )
    monkeypatch.setattr(
        "bark.conversation.turn.get_relevant_session_summary",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(
        "bark.conversation.turn.search_memories",
        AsyncMock(return_value=[]),
    )
    build_history = AsyncMock(return_value=[])
    monkeypatch.setattr("bark.conversation.turn.build_message_history", build_history)
    monkeypatch.setattr(
        "bark.conversation.turn.load_mcp_toolsets_from_settings",
        lambda _settings: [],
    )
    monkeypatch.setattr(
        "bark.conversation.turn.create_agent",
        lambda _settings, _model, **kwargs: MagicMock(),
    )

    db = AsyncMock()
    db.execute = AsyncMock(
        return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=edited))
    )

    from bark.conversation.turn import prepare_agent_turn

    approval_manager = MagicMock()
    _deps, _agent, _history, _model, returned_chat, _suggestion, edit_parent = (
        await prepare_agent_turn(
            db,
            settings,
            42,
            "private",
            "edited text",
            approval_manager,
            edit_of_message_id="u2",
        )
    )

    assert returned_chat is chat
    assert edit_parent == "a1"
    build_history.assert_awaited_once_with(
        db,
        settings,
        chat,
        leaf_message_id="a1",
    )


@pytest.mark.asyncio
async def test_prepare_agent_turn_edit_rejects_non_user_message(monkeypatch):
    settings = _settings()
    chat = Chat(id="chat-1", telegram_chat_id=42, thread_id="thread-1")
    edited = _msg("a1", role="assistant", content="not user")

    monkeypatch.setattr(
        "bark.conversation.turn.get_or_create_chat",
        AsyncMock(return_value=chat),
    )

    db = AsyncMock()
    db.execute = AsyncMock(
        return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=edited))
    )

    from bark.conversation.turn import prepare_agent_turn

    with pytest.raises(ValueError, match="user message"):
        await prepare_agent_turn(
            db,
            settings,
            42,
            "private",
            "edited",
            MagicMock(),
            edit_of_message_id="a1",
        )


@pytest.mark.asyncio
async def test_handle_agent_turn_edit_calls_on_user_message_saved(monkeypatch):
    settings = _settings()
    chat = Chat(id="chat-1", telegram_chat_id=42, thread_id="thread-1")
    user_msg = _msg("new-u", parent_id="a1", content="edited")

    monkeypatch.setattr(
        "bark.conversation.turn.prepare_agent_turn",
        AsyncMock(
            return_value=(MagicMock(), MagicMock(), [], "model", chat, None, "a1")
        ),
    )
    monkeypatch.setattr(
        "bark.conversation.turn.save_message",
        AsyncMock(return_value=user_msg),
    )
    monkeypatch.setattr(
        "bark.conversation.turn.stream_agent_turn",
        AsyncMock(return_value=("reply", [], None)),
    )
    monkeypatch.setattr(
        "bark.memory.thread_naming.schedule_thread_naming",
        MagicMock(),
    )

    saved_ids: list[str] = []

    async def on_saved(message_id: str) -> None:
        saved_ids.append(message_id)

    db = AsyncMock()
    from bark.conversation.turn import handle_agent_turn

    await handle_agent_turn(
        db,
        settings,
        42,
        "private",
        "edited",
        MagicMock(),
        edit_of_message_id="u2",
        on_user_message_saved=on_saved,
    )

    assert saved_ids == ["new-u"]
