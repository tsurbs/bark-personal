from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.config import Settings
from bark.db.models import Chat, Summary
from bark.memory.thread_merge import find_past_thread_for_merge, merge_threads
from bark.tools.threads import merge_threads as merge_threads_tool


def _settings() -> Settings:
    return Settings(
        TELEGRAM_BOT_TOKEN="token",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="key",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
    )


@pytest.mark.asyncio
async def test_merge_threads_reassigns_messages_and_deletes_summaries(monkeypatch):
    chat = Chat(telegram_chat_id=1, thread_id="target-thread")
    db = AsyncMock()
    count_result = MagicMock()
    count_result.scalar_one.return_value = 3
    delete_result = MagicMock()
    delete_result.rowcount = 2
    db.execute = AsyncMock(side_effect=[count_result, MagicMock(), delete_result])
    db.commit = AsyncMock()

    monkeypatch.setattr(
        "bark.memory.thread_merge.load_messages_by_thread_id",
        AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(
        "bark.memory.thread_merge.get_active_leaf_id",
        AsyncMock(return_value=None),
    )

    result = await merge_threads(
        db,
        _settings(),
        chat,
        source_thread_id="source-thread",
        target_thread_id="target-thread",
    )

    assert result.messages_merged == 3
    assert result.summaries_deleted == 2
    assert result.active_thread_updated is False
    update_stmt = db.execute.await_args_list[1].args[0]
    delete_stmt = db.execute.await_args_list[2].args[0]
    update_compiled = str(update_stmt.compile(compile_kwargs={"literal_binds": True}))
    delete_compiled = str(delete_stmt.compile(compile_kwargs={"literal_binds": True}))
    assert "UPDATE messages" in update_compiled
    assert "source-thread" in update_compiled
    assert "target-thread" in update_compiled
    assert "DELETE FROM summaries" in delete_compiled
    assert "source-thread" in delete_compiled
    assert "target-thread" in delete_compiled
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_merge_threads_repoints_active_thread_when_source_was_active(monkeypatch):
    chat = Chat(telegram_chat_id=1, thread_id="source-thread")
    db = AsyncMock()
    count_result = MagicMock()
    count_result.scalar_one.return_value = 1
    delete_result = MagicMock()
    delete_result.rowcount = 1
    db.execute = AsyncMock(side_effect=[count_result, MagicMock(), delete_result])
    db.commit = AsyncMock()

    monkeypatch.setattr(
        "bark.memory.thread_merge.load_messages_by_thread_id",
        AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(
        "bark.memory.thread_merge.get_active_leaf_id",
        AsyncMock(return_value=None),
    )

    result = await merge_threads(
        db,
        _settings(),
        chat,
        source_thread_id="source-thread",
        target_thread_id="target-thread",
    )

    assert result.active_thread_updated is True
    assert chat.thread_id == "target-thread"


@pytest.mark.asyncio
async def test_merge_threads_noop_for_same_thread():
    chat = Chat(telegram_chat_id=1, thread_id="same-thread")
    db = AsyncMock()

    result = await merge_threads(
        db,
        _settings(),
        chat,
        source_thread_id="same-thread",
        target_thread_id="same-thread",
    )

    assert result.messages_merged == 0
    assert result.summaries_deleted == 0
    assert result.active_thread_updated is False
    db.execute.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_find_past_thread_matches_summary(monkeypatch):
    summary = Summary(
        chat_id=1,
        thread_id="pi-thread",
        summary="Discussed Raspberry Pi setup and SSH keys.",
    )
    db = AsyncMock()
    db.execute = AsyncMock(
        return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=summary))
    )

    match = await find_past_thread_for_merge(db, _settings(), 1, "current-thread", "Pi")

    assert match == ("pi-thread", "Discussed Raspberry Pi setup and SSH keys.")


@pytest.mark.asyncio
async def test_find_past_thread_falls_back_to_recent_thread(monkeypatch):
    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            MagicMock(scalar_one_or_none=MagicMock(return_value=None)),
            MagicMock(scalar_one_or_none=MagicMock(return_value=None)),
            MagicMock(scalar_one_or_none=MagicMock(return_value="recent-thread")),
        ]
    )
    monkeypatch.setattr(
        "bark.memory.thread_merge.search_past_messages",
        AsyncMock(return_value=[]),
    )

    match = await find_past_thread_for_merge(
        db, _settings(), 1, "current-thread", "missing topic"
    )

    assert match == ("recent-thread", None)


@pytest.mark.asyncio
async def test_merge_threads_tool_reports_merge(monkeypatch):
    settings = _settings()
    chat = Chat(telegram_chat_id=7, thread_id="current-thread")
    db = AsyncMock()
    monkeypatch.setattr(
        "bark.tools.threads.get_or_create_chat",
        AsyncMock(return_value=chat),
    )
    monkeypatch.setattr(
        "bark.tools.threads.find_past_thread_for_merge",
        AsyncMock(return_value=("old-thread", "Earlier Pi setup notes.")),
    )
    from bark.memory.thread_merge import ThreadMergeResult

    monkeypatch.setattr(
        "bark.tools.threads.merge_thread_records",
        AsyncMock(
            return_value=ThreadMergeResult(
                source_thread_id="old-thread",
                target_thread_id="current-thread",
                messages_merged=4,
                summaries_deleted=2,
                active_thread_updated=False,
            )
        ),
    )
    ctx = MagicMock(spec=RunContext)
    ctx.deps = AgentDeps(db=db, settings=settings, chat_id=7)

    result = await merge_threads_tool(ctx, "Pi")

    assert "Merged 4 message(s)" in result
    assert "old-thre" in result
    assert "Earlier Pi setup notes." in result
    assert "2 stale summary record(s)" in result


@pytest.mark.asyncio
async def test_merge_threads_tool_no_match(monkeypatch):
    settings = _settings()
    chat = Chat(telegram_chat_id=7, thread_id="current-thread")
    db = AsyncMock()
    monkeypatch.setattr(
        "bark.tools.threads.get_or_create_chat",
        AsyncMock(return_value=chat),
    )
    monkeypatch.setattr(
        "bark.tools.threads.find_past_thread_for_merge",
        AsyncMock(return_value=None),
    )
    ctx = MagicMock(spec=RunContext)
    ctx.deps = AgentDeps(db=db, settings=settings, chat_id=7)

    result = await merge_threads_tool(ctx, "nonexistent topic")

    assert result == "No matching past thread found for: 'nonexistent topic'."
