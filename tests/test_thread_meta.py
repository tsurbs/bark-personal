"""Tests for thread metadata and deletion."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from bark.config import Settings
from bark.db.models import Chat, Message, Summary, ThreadMeta
from bark.memory.thread_meta import (
    delete_thread,
    derive_thread_title,
    upsert_thread_title,
)


def _settings() -> Settings:
    return Settings(
        TELEGRAM_BOT_TOKEN="token",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="key",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
    )


def test_derive_thread_title_truncates_long_content():
    long_text = "x" * 80
    assert derive_thread_title(long_text, "thread-id").endswith("…")
    assert len(derive_thread_title(long_text, "thread-id")) == 61


def test_derive_thread_title_falls_back_to_thread_id():
    assert derive_thread_title(None, "abcdefgh-1234") == "abcdefgh"


@pytest.mark.asyncio
async def test_upsert_thread_title_creates_meta():
    db = AsyncMock()
    db.execute = AsyncMock(return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=None)))
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()

    meta = await upsert_thread_title(db, "chat-1", "thread-1", "My thread")

    assert meta.title == "My thread"
    db.add.assert_called_once()
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_upsert_thread_title_rejects_empty():
    db = AsyncMock()
    with pytest.raises(ValueError, match="empty"):
        await upsert_thread_title(db, "chat-1", "thread-1", "   ")


@pytest.mark.asyncio
async def test_delete_thread_removes_messages_and_summaries_when_not_keeping_context(monkeypatch):
    chat = Chat(id="chat-1", telegram_chat_id=1, thread_id="other-thread")
    messages = [
        Message(chat_id="chat-1", thread_id="thread-1", role="user", content="hello"),
    ]
    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            MagicMock(scalar_one_or_none=MagicMock(return_value="msg-id")),
            MagicMock(rowcount=1),
            MagicMock(rowcount=1),
            MagicMock(scalar_one_or_none=MagicMock(return_value=None)),
        ]
    )
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()

    monkeypatch.setattr(
        "bark.memory.thread_meta.load_messages_by_thread_id",
        AsyncMock(return_value=messages),
    )
    monkeypatch.setattr(
        "bark.memory.thread_meta.get_thread_meta_map",
        AsyncMock(return_value={}),
    )

    result = await delete_thread(db, _settings(), chat, "thread-1", keep_context=False)

    assert result.thread_id == "thread-1"
    assert result.keep_context is False
    assert result.active_thread_id == "other-thread"
    db.add.assert_called_once()
    added = db.add.call_args.args[0]
    assert isinstance(added, ThreadMeta)
    assert added.deleted_at is not None


@pytest.mark.asyncio
async def test_delete_thread_summarizes_when_keeping_context(monkeypatch):
    chat = Chat(id="chat-1", telegram_chat_id=1, thread_id="thread-1")
    messages = [
        Message(chat_id="chat-1", thread_id="thread-1", role="user", content="hello"),
    ]
    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            MagicMock(scalar_one_or_none=MagicMock(return_value=None)),
            MagicMock(rowcount=1),
            MagicMock(scalar_one_or_none=MagicMock(return_value=None)),
            MagicMock(first=MagicMock(return_value=None)),
        ]
    )
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()

    summarize = AsyncMock(
        return_value=Summary(chat_id="chat-1", summary="saved", thread_id="thread-1")
    )
    monkeypatch.setattr("bark.memory.compaction.summarize_session", summarize)
    monkeypatch.setattr(
        "bark.memory.thread_meta.load_messages_by_thread_id",
        AsyncMock(return_value=messages),
    )
    monkeypatch.setattr(
        "bark.memory.thread_meta.get_thread_meta_map",
        AsyncMock(return_value={}),
    )

    result = await delete_thread(db, _settings(), chat, "thread-1", keep_context=True)

    summarize.assert_awaited_once()
    assert result.keep_context is True
    assert result.created_new_thread is True
    assert chat.thread_id != "thread-1"
