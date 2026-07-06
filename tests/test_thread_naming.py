"""Tests for automatic thread naming."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from bark.config import Settings
from bark.db.models import ThreadMeta
from bark.memory.thread_meta import set_auto_thread_title
from bark.memory.thread_naming import _clean_title, _generate_title, name_thread_background


def _settings(**overrides) -> Settings:
    base = {
        "TELEGRAM_BOT_TOKEN": "token",
        "OWNER_TELEGRAM_ID": 1,
        "OPENROUTER_API_KEY": "key",
        "DATABASE_URL": "postgresql+asyncpg://bark:bark@localhost/bark",
    }
    base.update(overrides)
    return Settings(**base)


def test_clean_title_strips_quotes_and_whitespace():
    assert _clean_title('  "Weekly meal plan"  ') == "Weekly meal plan"


@pytest.mark.asyncio
async def test_generate_title_uses_naming_model(monkeypatch):
    settings = _settings(THREAD_NAMING_MODEL="google/gemini-2.5-flash-lite")

    class FakeChoice:
        message = MagicMock(content="Trip to Lisbon")

    class FakeResponse:
        choices = [FakeChoice()]

    create = AsyncMock(return_value=FakeResponse())
    monkeypatch.setattr(
        "bark.memory.thread_naming.AsyncOpenAI",
        lambda **kwargs: MagicMock(chat=MagicMock(completions=MagicMock(create=create))),
    )

    title = await _generate_title(settings, "Help me plan a trip to Lisbon")

    assert title == "Trip to Lisbon"
    assert create.await_args.kwargs["model"] == "google/gemini-2.5-flash-lite"


@pytest.mark.asyncio
async def test_set_auto_thread_title_skips_existing():
    db = AsyncMock()
    existing = ThreadMeta(chat_id="c1", thread_id="t1", title="Manual title")
    db.execute = AsyncMock(
        return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=existing))
    )

    saved = await set_auto_thread_title(db, "c1", "t1", "New title")

    assert saved is False
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_name_thread_background_only_on_first_user_message(monkeypatch):
    settings = _settings()
    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            MagicMock(scalar_one_or_none=MagicMock(return_value=None)),
            MagicMock(scalar_one=MagicMock(return_value=2)),
        ]
    )

    session_ctx = MagicMock()
    session_ctx.__aenter__ = AsyncMock(return_value=db)
    session_ctx.__aexit__ = AsyncMock(return_value=None)
    monkeypatch.setattr(
        "bark.db.session.AsyncSessionLocal",
        lambda: session_ctx,
    )

    result = await name_thread_background(settings, "chat-1", "thread-1")

    assert result is None
