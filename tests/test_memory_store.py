from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.agent.prompts import dynamic_instructions
from bark.config import Settings
from bark.db.models import Chat, Message
from bark.memory.compaction import get_relevant_session_summary
from bark.memory.message_search import search_past_messages
from bark.memory.store import (
    load_messages_for_thread,
    maybe_rotate_for_topic_shift,
    maybe_rotate_idle_session,
    save_message,
)
from bark.tools.memory_tools import recall_conversation


def _settings(monkeypatch) -> Settings:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token")
    monkeypatch.setenv("OWNER_TELEGRAM_ID", "1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "key")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://bark:bark@localhost/bark")
    return Settings()


@pytest.mark.asyncio
async def test_save_message_stamps_thread_id(monkeypatch):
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
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(
        "bark.memory.store.set_active_leaf",
        AsyncMock(),
    )

    await save_message(db, chat, "user", "hello")

    assert len(captured) == 1
    assert captured[0].thread_id == "thread-a"
    assert captured[0].chat_id == "chat-1"
    assert captured[0].role == "user"
    assert captured[0].content == "hello"


@pytest.mark.asyncio
async def test_load_messages_filters_by_thread(monkeypatch):
    thread_msg = Message(
        id="msg-1", chat_id="chat-1", thread_id="thread-a", role="user", content="hi"
    )
    db = AsyncMock()

    monkeypatch.setattr(
        "bark.memory.store.get_active_leaf_id",
        AsyncMock(return_value="msg-1"),
    )
    monkeypatch.setattr(
        "bark.memory.store._load_path_to_leaf",
        AsyncMock(return_value=[thread_msg]),
    )

    chat = Chat(id="chat-1", telegram_chat_id=1, thread_id="thread-a")
    messages = await load_messages_for_thread(db, chat)

    assert messages == [thread_msg]


@pytest.mark.asyncio
async def test_idle_rotation_triggers(monkeypatch):
    settings = _settings(monkeypatch)
    settings = settings.model_copy(update={"session_idle_minutes": 30})
    chat = Chat(telegram_chat_id=1, thread_id="old-thread")
    old_msg = Message(
        chat_id=1,
        thread_id="old-thread",
        role="user",
        content="hi",
        created_at=datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=3),
    )

    monkeypatch.setattr(
        "bark.memory.store.get_latest_message_in_thread",
        AsyncMock(return_value=old_msg),
    )
    rotated = Chat(telegram_chat_id=1, thread_id="new-thread")
    rotate_mock = AsyncMock(return_value=rotated)
    monkeypatch.setattr("bark.memory.store.rotate_thread", rotate_mock)

    db = AsyncMock()
    result = await maybe_rotate_idle_session(db, settings, chat)

    rotate_mock.assert_awaited_once_with(db, settings, chat)
    assert result.thread_id == "new-thread"


@pytest.mark.asyncio
async def test_idle_rotation_skips_recent_activity(monkeypatch):
    settings = _settings(monkeypatch)
    chat = Chat(telegram_chat_id=1, thread_id="current-thread")
    recent_msg = Message(
        chat_id=1,
        thread_id="current-thread",
        role="user",
        content="hi",
        created_at=datetime.now(UTC).replace(tzinfo=None),
    )

    monkeypatch.setattr(
        "bark.memory.store.get_latest_message_in_thread",
        AsyncMock(return_value=recent_msg),
    )
    rotate_mock = AsyncMock()
    monkeypatch.setattr("bark.memory.store.rotate_thread", rotate_mock)

    db = AsyncMock()
    result = await maybe_rotate_idle_session(db, settings, chat)

    rotate_mock.assert_not_awaited()
    assert result is chat


@pytest.mark.asyncio
async def test_previous_session_summary_in_prompt(monkeypatch):
    settings = _settings(monkeypatch)
    deps = AgentDeps(
        db=None,
        settings=settings,
        previous_session_summary="User discussed vacation plans.",
        previous_session_ended_at=datetime(2026, 6, 10, 14, 30),
        relevant_memories=["likes coffee"],
    )
    ctx = MagicMock()
    ctx.deps = deps

    text = await dynamic_instructions(ctx)

    assert "Related past conversation (ended 2026-06-10 14:30 UTC)" in text
    assert "vacation plans" in text
    assert "Relevant memories:" in text
    assert text.index("Related past conversation") < text.index("Relevant memories")


@pytest.mark.asyncio
async def test_prepare_agent_turn_includes_session_summary(monkeypatch):
    settings = _settings(monkeypatch)
    chat = Chat(telegram_chat_id=42, thread_id="thread-1")
    ended_at = datetime(2026, 6, 9, 12, 0)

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
        AsyncMock(return_value=("Prior thread covered billing.", ended_at)),
    )
    monkeypatch.setattr(
        "bark.conversation.turn.search_memories",
        AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(
        "bark.conversation.turn.build_message_history",
        AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(
        "bark.conversation.turn.load_mcp_toolsets_from_settings",
        lambda _settings: [],
    )
    monkeypatch.setattr(
        "bark.conversation.turn.create_agent",
        lambda _settings, _model, **kwargs: MagicMock(),
    )

    from bark.conversation.turn import prepare_agent_turn

    approval_manager = MagicMock()
    db = AsyncMock()
    deps, _agent, _history, _model, returned_chat, _suggestion, _edit_parent = (
        await prepare_agent_turn(
            db,
            settings,
            42,
            "private",
            "hello",
            approval_manager,
        )
    )

    assert returned_chat is chat
    assert deps.previous_session_summary == "Prior thread covered billing."
    assert deps.previous_session_ended_at == ended_at


@pytest.mark.asyncio
async def test_search_past_messages_excludes_current_thread():
    old_msg = Message(
        chat_id=1,
        thread_id="old-thread",
        role="user",
        content="decided on postgres",
        created_at=datetime(2026, 5, 14, 18, 2),
    )
    db = AsyncMock()
    db.execute = AsyncMock(
        return_value=MagicMock(scalars=MagicMock(return_value=MagicMock(all=lambda: [old_msg])))
    )
    settings = Settings(
        TELEGRAM_BOT_TOKEN="token",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="key",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
    )

    messages = await search_past_messages(db, settings, "c1", "current-thread", "postgres")

    assert messages == [old_msg]
    query = db.execute.await_args.args[0]
    compiled = str(query.compile())
    assert "thread_id" in compiled
    assert "thread_id !=" in compiled or "thread_id != " in compiled


@pytest.mark.asyncio
async def test_search_past_messages_returns_old_thread_matches():
    user_msg = Message(
        chat_id=42,
        thread_id="session-a",
        role="user",
        content="let's use redis for caching",
        created_at=datetime(2026, 5, 14, 18, 2),
    )
    assistant_msg = Message(
        chat_id=42,
        thread_id="session-a",
        role="assistant",
        content="sounds good, redis it is",
        created_at=datetime(2026, 5, 14, 18, 3),
    )
    db = AsyncMock()
    db.execute = AsyncMock(
        return_value=MagicMock(
            scalars=MagicMock(return_value=MagicMock(all=lambda: [assistant_msg, user_msg]))
        )
    )
    settings = Settings(
        TELEGRAM_BOT_TOKEN="token",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="key",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
    )

    messages = await search_past_messages(db, settings, "c42", "session-b", "redis")

    assert messages == [user_msg, assistant_msg]


@pytest.mark.asyncio
async def test_recall_conversation_formats_output(monkeypatch):
    settings = Settings(
        TELEGRAM_BOT_TOKEN="token",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="key",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
    )
    chat = Chat(telegram_chat_id=7, thread_id="current-thread")
    user_msg = Message(
        chat_id=7,
        thread_id="old-thread",
        role="user",
        content="ship on Friday",
        created_at=datetime(2026, 5, 14, 18, 2),
    )
    assistant_msg = Message(
        chat_id=7,
        thread_id="old-thread",
        role="assistant",
        content="noted, Friday it is",
        created_at=datetime(2026, 5, 14, 18, 3),
    )
    db = AsyncMock()
    monkeypatch.setattr(
        "bark.tools.memory_tools.get_or_create_chat",
        AsyncMock(return_value=chat),
    )
    monkeypatch.setattr(
        "bark.tools.memory_tools.search_past_messages",
        AsyncMock(return_value=[user_msg, assistant_msg]),
    )
    ctx = MagicMock(spec=RunContext)
    ctx.deps = AgentDeps(db=db, settings=settings, chat_id=7)

    result = await recall_conversation(ctx, "Friday")

    assert "[2026-05-14 18:02 UTC, earlier session] user: ship on Friday" in result
    assert "[2026-05-14 18:03 UTC, earlier session] assistant: noted, Friday it is" in result


@pytest.mark.asyncio
async def test_recall_conversation_empty_result(monkeypatch):
    settings = Settings(
        TELEGRAM_BOT_TOKEN="token",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="key",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
    )
    chat = Chat(telegram_chat_id=7, thread_id="current-thread")
    db = AsyncMock()
    monkeypatch.setattr(
        "bark.tools.memory_tools.get_or_create_chat",
        AsyncMock(return_value=chat),
    )
    monkeypatch.setattr(
        "bark.tools.memory_tools.search_past_messages",
        AsyncMock(return_value=[]),
    )
    ctx = MagicMock(spec=RunContext)
    ctx.deps = AgentDeps(db=db, settings=settings, chat_id=7)

    result = await recall_conversation(ctx, "missing topic")

    assert result == "No matching messages from earlier sessions."


@pytest.mark.asyncio
async def test_topic_shift_rotation_triggers(monkeypatch):
    settings = _settings(monkeypatch)
    chat = Chat(telegram_chat_id=1, thread_id="old-thread")

    monkeypatch.setattr(
        "bark.memory.store.count_messages_in_thread",
        AsyncMock(return_value=6),
    )
    recent_msgs = [
        Message(chat_id=1, thread_id="old-thread", role="user", content="discuss python"),
        Message(chat_id=1, thread_id="old-thread", role="user", content="async patterns"),
    ]
    monkeypatch.setattr(
        "bark.memory.store.get_recent_user_messages_in_thread",
        AsyncMock(return_value=recent_msgs),
    )
    monkeypatch.setattr(
        "bark.memory.embeddings.embed_text",
        AsyncMock(return_value=([1.0, 0.0], 5)),
    )
    monkeypatch.setattr(
        "bark.memory.embeddings.embed_texts",
        AsyncMock(return_value=([[0.0, 1.0], [0.0, 1.0]], 10)),
    )
    rotated = Chat(telegram_chat_id=1, thread_id="new-thread")
    rotate_mock = AsyncMock(return_value=rotated)
    monkeypatch.setattr("bark.memory.store.rotate_thread", rotate_mock)

    db = AsyncMock()
    result = await maybe_rotate_for_topic_shift(db, settings, chat, "what's for dinner?")

    rotate_mock.assert_awaited_once_with(db, settings, chat)
    assert result.thread_id == "new-thread"


@pytest.mark.asyncio
async def test_topic_shift_rotation_skips_similar_message(monkeypatch):
    settings = _settings(monkeypatch)
    chat = Chat(telegram_chat_id=1, thread_id="current-thread")

    monkeypatch.setattr(
        "bark.memory.store.count_messages_in_thread",
        AsyncMock(return_value=6),
    )
    recent_msgs = [
        Message(chat_id=1, thread_id="current-thread", role="user", content="python asyncio"),
    ]
    monkeypatch.setattr(
        "bark.memory.store.get_recent_user_messages_in_thread",
        AsyncMock(return_value=recent_msgs),
    )
    monkeypatch.setattr(
        "bark.memory.embeddings.embed_text",
        AsyncMock(return_value=([1.0, 0.0], 5)),
    )
    monkeypatch.setattr(
        "bark.memory.embeddings.embed_texts",
        AsyncMock(return_value=([[1.0, 0.0]], 5)),
    )
    rotate_mock = AsyncMock()
    monkeypatch.setattr("bark.memory.store.rotate_thread", rotate_mock)

    db = AsyncMock()
    result = await maybe_rotate_for_topic_shift(db, settings, chat, "more on asyncio")

    rotate_mock.assert_not_awaited()
    assert result is chat


@pytest.mark.asyncio
async def test_topic_shift_rotation_skips_on_embedding_failure(monkeypatch):
    settings = _settings(monkeypatch)
    chat = Chat(telegram_chat_id=1, thread_id="current-thread")

    monkeypatch.setattr(
        "bark.memory.store.count_messages_in_thread",
        AsyncMock(return_value=6),
    )
    recent = Message(chat_id=1, thread_id="current-thread", role="user", content="hi")
    monkeypatch.setattr(
        "bark.memory.store.get_recent_user_messages_in_thread",
        AsyncMock(return_value=[recent]),
    )
    monkeypatch.setattr(
        "bark.memory.embeddings.embed_text",
        AsyncMock(side_effect=RuntimeError("api down")),
    )
    rotate_mock = AsyncMock()
    monkeypatch.setattr("bark.memory.store.rotate_thread", rotate_mock)

    db = AsyncMock()
    result = await maybe_rotate_for_topic_shift(db, settings, chat, "new topic")

    rotate_mock.assert_not_awaited()
    assert result is chat


@pytest.mark.asyncio
async def test_topic_shift_rotation_skips_short_thread(monkeypatch):
    settings = _settings(monkeypatch)
    chat = Chat(telegram_chat_id=1, thread_id="current-thread")

    monkeypatch.setattr(
        "bark.memory.store.count_messages_in_thread",
        AsyncMock(return_value=2),
    )
    rotate_mock = AsyncMock()
    monkeypatch.setattr("bark.memory.store.rotate_thread", rotate_mock)

    db = AsyncMock()
    result = await maybe_rotate_for_topic_shift(db, settings, chat, "unrelated")

    rotate_mock.assert_not_awaited()
    assert result is chat


@pytest.mark.asyncio
async def test_get_relevant_session_summary_falls_back_to_latest(monkeypatch):
    settings = _settings(monkeypatch)
    ended_at = datetime(2026, 6, 9, 12, 0)
    latest_mock = AsyncMock(return_value=("Latest summary.", ended_at))
    monkeypatch.setattr(
        "bark.memory.compaction.get_latest_session_summary",
        latest_mock,
    )
    monkeypatch.setattr(
        "bark.memory.embeddings.embed_text",
        AsyncMock(side_effect=RuntimeError("api down")),
    )

    db = AsyncMock()
    result = await get_relevant_session_summary(db, settings, "c42", "hello")

    latest_mock.assert_awaited_once_with(db, "c42")
    assert result == ("Latest summary.", ended_at)


@pytest.mark.asyncio
async def test_get_relevant_session_summary_uses_vector_match(monkeypatch):
    from bark.db.models import Summary

    settings = _settings(monkeypatch)
    matched = Summary(
        chat_id="c42",
        summary="Earlier we discussed redis caching.",
        thread_id="thread-old",
        created_at=datetime(2026, 6, 8, 10, 0),
    )
    monkeypatch.setattr(
        "bark.memory.embeddings.embed_text",
        AsyncMock(return_value=([0.1, 0.9], 4)),
    )
    latest_mock = AsyncMock()
    monkeypatch.setattr(
        "bark.memory.compaction.get_latest_session_summary",
        latest_mock,
    )

    db = AsyncMock()
    db.execute = AsyncMock(
        return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=matched))
    )

    result = await get_relevant_session_summary(db, settings, 42, "redis performance")

    assert result == ("Earlier we discussed redis caching.", matched.created_at)
    latest_mock.assert_not_awaited()
